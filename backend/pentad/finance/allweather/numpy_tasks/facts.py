"""全天候 NumPy 任务的批量事实仓库。

从 `FactsRepository` 继承宏观/暴露/主题乘数/名称等一次性事实初始化逻辑，改为在
区间开始前一次加载排名与行情：
- 排名 run/daily/防御明细不再逐日发 SQL；
- 行情用每只 ETF 的日期/收盘 NumPy 数组做二分查找，覆盖当日缺失时的最近收盘兜底；
- 校验规则（status/data_through/qfq_revision/rule_version/rows_total/universe/
  shares_through）与 `FactsRepository` 保持逐条一致。
"""

from __future__ import annotations

import json
import sqlite3
import zlib
from bisect import bisect_right
from typing import Any

import numpy as np

from pentad.finance.allweather.data.facts import AllWeatherDataError, FactsRepository
from pentad.finance.allweather.engine.models import (
    AttackDay,
    AttackRank,
    DefenseCandidate,
    DefenseDay,
    MacroDay,
    Quote,
)
from pentad.finance.rankings.constants import TREASURY_CODE


def _key_date(key: int) -> str:
    return f"{key // 10000:04d}-{key // 100 % 100:02d}-{key % 100:02d}"


class BatchFactsRepository(FactsRepository):
    """区间内排名/行情批量预加载的全天候事实仓库。"""

    def __init__(
        self,
        conn: sqlite3.Connection,
        start_day: str,
        end_day: str,
        *,
        base: FactsRepository | None = None,
        extra_codes: set[str] | None = None,
    ) -> None:
        if base is not None:
            self.__dict__.update(base.__dict__)
        else:
            super().__init__(conn)
        self._runs: dict[tuple[str, str], dict[str, Any]] = {}
        self._attack_rows: dict[str, list[tuple[str, Any, Any]]] = {}
        self._defense_rows: dict[str, list[tuple[str, Any, Any, str | None]]] = {}
        self._defense_payloads: dict[str, bytes] = {}
        self._quote_keys: dict[str, np.ndarray] = {}
        self._quote_closes: dict[str, np.ndarray] = {}
        self._load_rankings(start_day, end_day)
        needed: set[str] = {TREASURY_CODE} | set(extra_codes or ())
        for rows in self._attack_rows.values():
            needed.update(code for code, _score, _rank in rows)
        for rows in self._defense_rows.values():
            needed.update(
                code for code, _score, _rank, status in rows if str(status) == "selected"
            )
        self._load_quotes(start_day, end_day, needed)
        self._macro_dates = sorted(self.macro_rows)
        from pentad.finance.rankings.split_consensus_data import load_split_consensus_series
        from pentad.finance.rankings.split_risk import split_clean_trigger_days
        from pentad.finance.rankings.split_risk_data import load_split_risk_series

        self._split_series = load_split_risk_series(self.conn, start_day, end_day)
        self._split_trigger_days = split_clean_trigger_days(
            self._split_series.events, self.calendar, self._split_series.by_day
        )
        self._split_consensus_series = load_split_consensus_series(
            self.conn, start_day, end_day
        )

    def _load_rankings(self, start_day: str, end_day: str) -> None:
        for row in self.conn.execute(
            "SELECT strategy, signal_date, status, rows_total, universe, shares_through, "
            "qfq_revision, rule_version, data_through FROM ranking_run "
            "WHERE signal_date BETWEEN ? AND ?",
            (start_day, end_day),
        ):
            key = (str(row[0]), str(row[1])[:10])
            self._runs[key] = {
                "strategy": str(row[0]),
                "signal_date": str(row[1])[:10],
                "status": row[2],
                "rows_total": row[3],
                "universe": row[4],
                "shares_through": row[5],
                "qfq_revision": row[6],
                "rule_version": row[7],
                "data_through": row[8],
            }
        current_day: str | None = None
        for row in self.conn.execute(
            "SELECT signal_date, code, score, rank FROM ranking_daily "
            "WHERE strategy='attack' AND in_pool=1 AND signal_date BETWEEN ? AND ? "
            "ORDER BY signal_date, rank",
            (start_day, end_day),
        ):
            day = str(row[0])[:10]
            if day != current_day:
                self._attack_rows.setdefault(day, [])
                current_day = day
            self._attack_rows[day].append((str(row[1]), row[2], row[3]))
        current_day = None
        for row in self.conn.execute(
            "SELECT signal_date, code, score, rank, status FROM ranking_daily "
            "WHERE strategy='defense' AND signal_date BETWEEN ? AND ? "
            "ORDER BY signal_date, rank",
            (start_day, end_day),
        ):
            day = str(row[0])[:10]
            if day != current_day:
                self._defense_rows.setdefault(day, [])
                current_day = day
            self._defense_rows[day].append((str(row[1]), row[2], row[3], row[4]))
        for row in self.conn.execute(
            "SELECT signal_date, payload FROM ranking_detail_daily "
            "WHERE strategy='defense' AND signal_date BETWEEN ? AND ?",
            (start_day, end_day),
        ):
            self._defense_payloads[str(row[0])[:10]] = bytes(row[1])

    def _load_quotes(self, start_day: str, end_day: str, codes: set[str]) -> None:
        """只加载区间及起点前最近一根收盘：覆盖区间内所有报价与 stale 兜底。"""
        ordered = sorted(codes)
        raw_keys: dict[str, list[int]] = {}
        raw_closes: dict[str, list[float]] = {}
        chunk_size = 400
        for offset in range(0, len(ordered), chunk_size):
            chunk = ordered[offset : offset + chunk_size]
            placeholders = ",".join("?" for _ in chunk)
            # 区间开始前每只标的最新一笔收盘（用于停牌/退市 stale 价格）
            for row in self.conn.execute(
                "SELECT code, date, close FROM ("
                " SELECT code, date, close, ROW_NUMBER() OVER ("
                "  PARTITION BY code ORDER BY date DESC) AS rn"
                " FROM etf_daily WHERE close IS NOT NULL AND code IN (" + placeholders + ")"
                " AND date < ?"
                ") WHERE rn = 1",
                (*chunk, start_day),
            ):
                code = str(row[0])
                raw_keys.setdefault(code, []).append(
                    int(str(row[1])[:10].replace("-", ""))
                )
                raw_closes.setdefault(code, []).append(float(row[2]))
            for row in self.conn.execute(
                "SELECT code, date, close FROM etf_daily WHERE close IS NOT NULL "
                "AND code IN (" + placeholders + ") AND date BETWEEN ? AND ? "
                "ORDER BY code, date",
                (*chunk, start_day, end_day),
            ):
                code = str(row[0])
                raw_keys.setdefault(code, []).append(
                    int(str(row[1])[:10].replace("-", ""))
                )
                raw_closes.setdefault(code, []).append(float(row[2]))
        for code, keys_list in raw_keys.items():
            self._quote_keys[code] = np.asarray(keys_list, dtype=np.int64)
            self._quote_closes[code] = np.asarray(raw_closes[code], dtype=np.float64)

    # ------------------------------------------------------------------ ranks
    def _run(self, strategy: str, day: str) -> dict[str, Any] | None:
        return self._runs.get((strategy, day))

    def _attack(self, day: str) -> AttackDay:
        run = self._run("attack", day)
        reason = self._run_usable("attack", day, run)
        if reason is not None:
            return AttackDay(
                day,
                reason,
                (),
                str(run["data_through"])[:10] if run else None,
            )
        status = str(run["status"])
        if status == "empty":
            return AttackDay(day, "empty", (), day)
        rows = self._attack_rows.get(day, [])
        if int(run["rows_total"] or 0) != len(rows):
            return AttackDay(day, "failed", (), day)
        if int(run["universe"] or 0) <= 0:
            return AttackDay(day, "failed", (), day)
        shares_through = str(run["shares_through"] or "")[:10]
        if not shares_through or shares_through >= day:
            return AttackDay(day, "failed", (), day)
        return AttackDay(
            day,
            "ok",
            tuple(
                AttackRank(str(code), int(rank), score)
                for code, score, rank in rows
            ),
            day,
        )

    def _defense(self, day: str) -> DefenseDay:
        run = self._run("defense", day)
        reason = self._run_usable("defense", day, run)
        if reason is not None:
            return DefenseDay(
                day,
                reason,
                (),
                str(run["data_through"])[:10] if run else None,
            )
        status = str(run["status"])
        rows = self._defense_rows.get(day, [])
        if int(run["rows_total"] or 0) != len(rows):
            return DefenseDay(day, "failed", (), day)
        if status == "empty" and rows:
            return DefenseDay(day, "failed", (), day)
        selected = [row for row in rows if str(row[3]) == "selected"]
        if not selected:
            return DefenseDay(day, "empty", (), day)
        payload = self._defense_payloads.get(day)
        if payload is None:
            return DefenseDay(day, "failed", (), day)
        try:
            detail = json.loads(zlib.decompress(payload))["details"]
        except (KeyError, ValueError, zlib.error, TypeError):
            return DefenseDay(day, "failed", (), day)
        candidates: list[DefenseCandidate] = []
        for code, score, rank, _status in selected:
            item = detail.get(code)
            if not isinstance(item, dict) or not item.get("selected"):
                return DefenseDay(day, "failed", (), day)
            vol = item.get("vol")
            if not isinstance(vol, (int, float)) or vol <= 0:
                return DefenseDay(day, "failed", (), day)
            candidates.append(
                DefenseCandidate(
                    code=code,
                    rank=int(rank) if rank is not None else None,
                    name=item.get("name") or self.names.get(code),
                    score=score,
                    selected=True,
                    vol=float(vol),
                    theme=item.get("theme"),
                )
            )
        return DefenseDay(day, "ok", tuple(candidates), day)

    # ------------------------------------------------------------------ macro
    def _macro(self, day: str) -> MacroDay | None:
        row = self.macro_rows.get(day)
        carried = False
        if row is None:
            index = bisect_right(self._macro_dates, day) - 1
            if index < 0:
                return None
            row = self.macro_rows[self._macro_dates[index]]
            carried = True
        return MacroDay(
            date=str(row["signal_date"])[:10],
            risk_condition=bool(row["risk_condition"]),
            breadth60=row.get("breadth60"),
            breadth_threshold=row.get("breadth_threshold"),
            up_ratio_ma10=row.get("up_ratio_ma10"),
            hs300_close=row.get("hs300_close"),
            hs300_ma250=row.get("hs300_ma250"),
            hs300_below_ma250=(
                None if row.get("hs300_below_ma250") is None else bool(row.get("hs300_below_ma250"))
            ),
            carried=carried,
        )

    # ----------------------------------------------------------------- quotes
    def _quotes(self, day: str, codes: set[str]) -> dict[str, Quote]:
        result: dict[str, Quote] = {}
        if not codes:
            return result
        day_key = int(str(day)[:10].replace("-", ""))
        for code in sorted(codes):
            keys = self._quote_keys.get(code)
            if keys is None or len(keys) == 0:
                result[code] = Quote(code=code, close=None, price_date=None, stale=True)
                continue
            index = int(np.searchsorted(keys, day_key, side="right")) - 1
            if index < 0:
                result[code] = Quote(code=code, close=None, price_date=None, stale=True)
                continue
            closes = self._quote_closes[code]
            price_date_key = int(keys[index])
            close = float(closes[index])
            if price_date_key == day_key:
                prev_close = (
                    float(closes[index - 1])
                    if index > 0 and float(closes[index - 1]) > 0
                    else None
                )
                result[code] = Quote(
                    code=code,
                    close=close,
                    price_date=str(day)[:10],
                    stale=False,
                    prev_close=prev_close,
                )
            else:
                result[code] = Quote(
                    code=code,
                    close=close,
                    price_date=_key_date(price_date_key),
                    stale=True,
                )
        return result


__all__ = ["BatchFactsRepository", "AllWeatherDataError", "TREASURY_CODE"]
