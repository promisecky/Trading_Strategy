"""全天候引擎的事实读取：只读 L1/L2/L4 事实，装配成纯引擎的 DayFacts。"""

from __future__ import annotations

import json
import sqlite3
import zlib
from bisect import bisect_right
from collections.abc import Mapping
from typing import Any

from pentad.finance.allweather.data.store import latest_fact_date
from pentad.finance.allweather.data.theme_flow import build_theme_risk_multipliers
from pentad.finance.allweather.engine.factors.volatility import (
    compute_vol20_series,
    vol20_asof,
)
from pentad.finance.allweather.engine.models import (
    AttackDay,
    AttackRank,
    DayFacts,
    DefenseCandidate,
    DefenseDay,
    EngineState,
    MacroDay,
    Quote,
)
from pentad.finance.allweather.engine.sizing import (
    build_exposure_series,
    theme_risk_multipliers_from_growth,
)
from pentad.finance.marketdata.repositories import adjustments as adjust_repo
from pentad.finance.rankings.constants import ATTACK_RULE_VERSION, DEFENSE_RULE_VERSION, TREASURY_CODE
from pentad.finance.rankings.split_consensus import SplitConsensusFlags


class AllWeatherDataError(RuntimeError):
    """事实层不自洽（版本/日期/行数）时直接失败，不用错误数据继续回测。"""


def _bool(value: Any) -> bool | None:
    if value is None:
        return None
    return bool(value)


class FactsRepository:
    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.calendar = tuple(
            str(row[0])[:10]
            for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")
        )
        self.names = {
            str(row[0]): row[1]
            for row in conn.execute("SELECT code, name FROM etfs")
        }
        self.qfq_revision = adjust_repo.qfq_revision(conn) or ""
        self._split_series = None
        self._split_trigger_days: frozenset[str] = frozenset()
        self._split_consensus_series = None
        self.macro_rows = {
            str(row["signal_date"])[:10]: dict(row)
            for row in conn.execute("SELECT * FROM fact_macro_daily ORDER BY signal_date")
        }
        # 两个 overlay 因子优先从 fact_macro_daily 字段读取；旧库/旧种子字段为空时再按历史口径兜底。
        self._macro_vol_points = sorted(
            (day, float(row["hs300_vol20"]))
            for day, row in self.macro_rows.items()
            if row.get("hs300_vol20") is not None
        )
        self._macro_vol_dates = [day for day, _ in self._macro_vol_points]
        self._macro_vols = [value for _, value in self._macro_vol_points]
        self._legacy_vol_dates: list[str] | None = None
        self._legacy_vols: list[float] | None = None
        overlay_dates = sorted(
            set(self.calendar) | set(self._macro_vol_dates) | set(self.macro_rows)
        )
        if self._macro_vol_points:
            # 宏观事实从 2015 开始，冷启动断点前用指数历史补足暴露路径的预热段；
            # 宏观事实覆盖到的交易日一律使用 fact_macro_daily.hs300_vol20。
            closes = self._load_hs300_closes()
            legacy_dates, legacy_vols = compute_vol20_series(closes)
            self._legacy_vol_dates, self._legacy_vols = legacy_dates, legacy_vols
            first_macro_day = self._macro_vol_dates[0]
            warmup = [
                (day, value)
                for day, value in zip(legacy_dates, legacy_vols)
                if day < first_macro_day
            ]
            exposure_vol_dates = [day for day, _ in warmup] + self._macro_vol_dates
            exposure_vols = [value for _, value in warmup] + self._macro_vols
            overlay_dates = sorted(set(overlay_dates) | set(closes))
            self.overlay_exposure_by_date: dict[str, float] | None = build_exposure_series(
                overlay_dates, exposure_vol_dates, exposure_vols
            )
        else:
            self.overlay_exposure_by_date = None
        # 严格事实/策略分离：宏观事实只存原始 theme_share_growth20；
        # 分位、阈值映射、平滑与乘数属于策略层，在这里按策略参数计算。
        theme_growth_values = [
            None
            if day not in self.macro_rows
            else self.macro_rows[day].get("theme_share_growth20")
            for day in self.calendar
        ]
        self._has_theme_growth_fact = any(value is not None for value in theme_growth_values)
        if self._has_theme_growth_fact:
            theme_multipliers = theme_risk_multipliers_from_growth(theme_growth_values)
            self.theme_risk_multiplier_by_date = dict(
                zip(self.calendar, theme_multipliers)
            )
        else:
            self.theme_risk_multiplier_by_date = {}
        self._theme_risk_fallback: dict[str, float] | None = None

    def up_ratio_ma10(self, day: str) -> float | None:
        """读取 fact_macro_daily.up_ratio_ma10（宏观事实字段，不在引擎内动态滚动）。"""
        row = self.macro_rows.get(str(day)[:10])
        if row is None:
            return None
        value = row.get("up_ratio_ma10")
        return None if value is None else float(value)

    def _load_hs300_closes(self) -> dict[str, float]:
        """读取沪深300收盘价；index_daily 为主，fact_macro_daily 补缺口。"""
        closes: dict[str, float] = {}
        try:
            for row in self.conn.execute(
                "SELECT signal_date, hs300_close FROM fact_macro_daily "
                "WHERE hs300_close IS NOT NULL AND hs300_close > 0 ORDER BY signal_date"
            ):
                day = str(row[0])[:10]
                closes[day] = float(row[1])
        except sqlite3.Error:
            pass
        try:
            for row in self.conn.execute(
                "SELECT date, close FROM index_daily "
                "WHERE (code='000300' OR CAST(code AS TEXT)='300') "
                "AND close IS NOT NULL AND close > 0 ORDER BY date"
            ):
                day = str(row[0])[:10]
                closes[day] = float(row[1])
        except sqlite3.Error:
            pass
        return closes

    def _legacy_vol_series(self) -> tuple[list[str], list[float]]:
        """兼容旧库/旧种子：宏观字段尚未回填时按 index_daily 重算 vol20。"""
        if self._legacy_vol_dates is None or self._legacy_vols is None:
            self._legacy_vol_dates, self._legacy_vols = compute_vol20_series(
                self._load_hs300_closes()
            )
        return self._legacy_vol_dates, self._legacy_vols

    def _ensure_overlay_exposure(self) -> dict[str, float]:
        if self.overlay_exposure_by_date is None:
            closes = self._load_hs300_closes()
            vol_dates, vols = self._legacy_vol_series()
            overlay_dates = sorted(
                set(self.calendar) | set(closes) | set(self.macro_rows)
            )
            self.overlay_exposure_by_date = build_exposure_series(
                overlay_dates, vol_dates, vols
            )
        return self.overlay_exposure_by_date

    def overlay_vol20(self, day: str) -> float | None:
        """读取 fact_macro_daily.hs300_vol20；缺失时回退旧口径重算。"""
        day_text = str(day)[:10]
        row = self.macro_rows.get(day_text)
        if row is not None:
            value = row.get("hs300_vol20")
            if value is not None:
                return float(value)
            vol_dates, vols = self._legacy_vol_series()
            return vol20_asof(day_text, vol_dates, vols)
        if self._macro_vol_dates:
            idx = bisect_right(self._macro_vol_dates, day_text) - 1
            if idx >= 0:
                return self._macro_vols[idx]
        return None

    def overlay_exposure_for_day(self, day: str) -> float:
        """按连续历史预热得到的 day 日开盘适用暴露，用于冷启动初始状态。"""
        return self._ensure_overlay_exposure().get(str(day)[:10], 1.0)

    def theme_share_growth20(self, day: str) -> float | None:
        """读取 fact_macro_daily.theme_share_growth20 原始事实（20日规模加权份额增长）。"""
        row = self.macro_rows.get(str(day)[:10])
        if row is None:
            return None
        value = row.get("theme_share_growth20")
        return None if value is None else float(value)

    def theme_risk_multiplier(self, day: str) -> float:
        """策略层由原始 theme_share_growth20 计算过热乘数；当日未结算时按实时口径兜底。"""
        day_text = str(day)[:10]
        if self._has_theme_growth_fact and day_text in self.macro_rows:
            return self.theme_risk_multiplier_by_date.get(day_text, 1.0)
        if self._theme_risk_fallback is None:
            self._theme_risk_fallback = build_theme_risk_multipliers(
                self.conn, self.calendar
            )
        return self._theme_risk_fallback.get(day_text, 1.0)

    # ------------------------------------------------------------------ range
    def trading_days(self, start: str, end: str) -> list[str]:
        return [day for day in self.calendar if start <= day <= end]

    def first_trading_day(self, start: str) -> str | None:
        for day in self.calendar:
            if day >= start:
                return day
        return None

    def latest_complete_date(self) -> str | None:
        return latest_fact_date(self.conn)

    # ------------------------------------------------------------------ macro
    def _macro(self, day: str) -> MacroDay | None:
        row = self.macro_rows.get(day)
        carried = False
        if row is None:
            previous = [date for date in self.macro_rows if date < day]
            if not previous:
                return None
            row = self.macro_rows[max(previous)]
            carried = True
        return MacroDay(
            date=str(row["signal_date"])[:10],
            risk_condition=bool(row["risk_condition"]),
            breadth60=row.get("breadth60"),
            breadth_threshold=row.get("breadth_threshold"),
            up_ratio_ma10=row.get("up_ratio_ma10"),
            hs300_close=row.get("hs300_close"),
            hs300_ma250=row.get("hs300_ma250"),
            hs300_below_ma250=_bool(row.get("hs300_below_ma250")),
            carried=carried,
        )

    # ------------------------------------------------------------------ ranks
    def _run(self, strategy: str, day: str) -> sqlite3.Row | None:
        return self.conn.execute(
            "SELECT * FROM ranking_run WHERE strategy=? AND signal_date=?",
            (strategy, day),
        ).fetchone()

    def _run_usable(self, strategy: str, day: str, run: sqlite3.Row | None) -> str | None:
        """返回不可用原因；None 表示日期/版本/行数校验通过。"""
        if run is None:
            return "missing"
        status = str(run["status"])
        if status == "failed":
            return "failed"
        if status not in {"ok", "empty"}:
            return "failed"
        if str(run["data_through"] or "")[:10] != day:
            return "missing"
        if self.qfq_revision and str(run["qfq_revision"] or "") != self.qfq_revision:
            return "failed"
        expected = ATTACK_RULE_VERSION if strategy == "attack" else DEFENSE_RULE_VERSION
        if run["rule_version"] != expected:
            return "failed"
        return None

    def _attack(self, day: str) -> AttackDay:
        run = self._run("attack", day)
        reason = self._run_usable("attack", day, run)
        if reason is not None:
            return AttackDay(day, reason, (), str(run["data_through"])[:10] if run else None)
        status = str(run["status"])
        if status == "empty":
            return AttackDay(day, "empty", (), day)
        rows = self.conn.execute(
            "SELECT code, score, rank FROM ranking_daily "
            "WHERE strategy='attack' AND signal_date=? AND in_pool=1 ORDER BY rank",
            (day,),
        ).fetchall()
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
            tuple(AttackRank(str(row["code"]), int(row["rank"]), row["score"]) for row in rows),
            day,
        )

    def _defense(self, day: str) -> DefenseDay:
        run = self._run("defense", day)
        reason = self._run_usable("defense", day, run)
        if reason is not None:
            return DefenseDay(day, reason, (), str(run["data_through"])[:10] if run else None)
        status = str(run["status"])
        rows = self.conn.execute(
            "SELECT code, score, rank, status FROM ranking_daily "
            "WHERE strategy='defense' AND signal_date=? ORDER BY rank",
            (day,),
        ).fetchall()
        if int(run["rows_total"] or 0) != len(rows):
            return DefenseDay(day, "failed", (), day)
        if status == "empty" and rows:
            return DefenseDay(day, "failed", (), day)
        selected = [row for row in rows if str(row["status"]) == "selected"]
        if not selected:
            return DefenseDay(day, "empty", (), day)
        detail_row = self.conn.execute(
            "SELECT payload FROM ranking_detail_daily WHERE strategy='defense' AND signal_date=?",
            (day,),
        ).fetchone()
        if detail_row is None:
            return DefenseDay(day, "failed", (), day)
        try:
            detail = json.loads(zlib.decompress(detail_row["payload"]))["details"]
        except (KeyError, ValueError, zlib.error, TypeError):
            return DefenseDay(day, "failed", (), day)
        candidates: list[DefenseCandidate] = []
        for row in selected:
            code = str(row["code"])
            item = detail.get(code)
            if not isinstance(item, dict) or not item.get("selected"):
                return DefenseDay(day, "failed", (), day)
            vol = item.get("vol")
            if not isinstance(vol, (int, float)) or vol <= 0:
                return DefenseDay(day, "failed", (), day)
            candidates.append(
                DefenseCandidate(
                    code=code,
                    rank=int(row["rank"]) if row["rank"] is not None else None,
                    name=item.get("name") or self.names.get(code),
                    score=row["score"],
                    selected=True,
                    vol=float(vol),
                    theme=item.get("theme"),
                )
            )
        return DefenseDay(day, "ok", tuple(candidates), day)

    # ----------------------------------------------------------------- quotes
    def _quotes(self, day: str, codes: set[str]) -> dict[str, Quote]:
        result: dict[str, Quote] = {}
        if not codes:
            return result
        ordered = sorted(codes)
        placeholders = ",".join("?" for _ in ordered)
        rows = self.conn.execute(
            f"SELECT code, date, close FROM etf_daily WHERE date=? AND code IN ({placeholders})",
            (day, *ordered),
        ).fetchall()
        exact = {
            str(row["code"]): (str(row["date"])[:10], row["close"])
            for row in rows
            if row["close"] is not None
        }
        prev_rows = self.conn.execute(
            "SELECT code, close FROM ("
            " SELECT code, close, ROW_NUMBER() OVER ("
            "  PARTITION BY code ORDER BY date DESC) AS rn"
            " FROM etf_daily WHERE close IS NOT NULL AND code IN (" + placeholders + ")"
            " AND date < ?"
            ") WHERE rn = 1",
            (*ordered, day),
        ).fetchall()
        previous_closes = {
            str(row["code"]): float(row["close"])
            for row in prev_rows
            if float(row["close"]) > 0
        }
        for code in ordered:
            hit = exact.get(code)
            if hit is not None:
                result[code] = Quote(
                    code=code,
                    close=hit[1],
                    price_date=hit[0],
                    stale=False,
                    prev_close=previous_closes.get(code),
                )
                continue
            row = self.conn.execute(
                "SELECT date, close FROM etf_daily WHERE code=? AND date<=? AND close IS NOT NULL "
                "ORDER BY date DESC LIMIT 1",
                (code, day),
            ).fetchone()
            if row is None:
                result[code] = Quote(code=code, close=None, price_date=None, stale=True)
            else:
                result[code] = Quote(
                    code=code,
                    close=row["close"],
                    price_date=str(row["date"])[:10],
                    stale=True,
                )
        return result

    def quotes_for(self, day: str, codes: set[str]) -> dict[str, Quote]:
        """给定代码的当日/最近收盘；供正式日度与今日预估共用。"""
        return self._quotes(day, codes)

    # -------------------------------------------------------------------- day
    def settled(self, day: str) -> tuple[bool, str]:
        """正式日度的最小数据边界：宏微观/指数/两条排名都必须是当日 settled。"""
        macro = self.macro_rows.get(day)
        if macro is None or macro.get("hs300_close") is None:
            return False, "macro_not_settled"
        attack = self._attack(day)
        if attack.status not in {"ok", "empty"}:
            return False, f"attack_{attack.status}"
        defense = self._defense(day)
        if defense.status not in {"ok", "empty"}:
            return False, f"defense_{defense.status}"
        index = self.conn.execute(
            "SELECT 1 FROM index_daily WHERE code='000300' AND date=?", (day,)
        ).fetchone()
        if index is None:
            return False, "index_not_settled"
        return True, "ok"

    def _split_context(
        self,
        day: str,
        macro_override: Mapping[str, Any] | None = None,
    ):
        """返回拆分风险序列与该日是否为有效拆分事件的 T+1 触发日。"""
        from pentad.finance.rankings.split_risk import split_clean_trigger_days
        from pentad.finance.rankings.split_risk_data import load_split_risk_series

        if self._split_series is not None and macro_override is None:
            return self._split_series, day in self._split_trigger_days
        series = load_split_risk_series(
            self.conn, day, day, macro_override=macro_override
        )
        trigger = day in split_clean_trigger_days(
            series.events, self.calendar, series.by_day
        )
        return series, trigger

    def split_day_flags(
        self,
        day: str,
        codes: set[str] | frozenset[str] | list[str],
        *,
        macro_override: Mapping[str, Any] | None = None,
    ) -> tuple[bool, frozenset[str]]:
        """计算某日拆分触发标记与给定代码中命中行业/小宽基惩罚的集合（只读）。"""
        series, trigger = self._split_context(day, macro_override=macro_override)
        risk = series.for_day(day)
        penalized = frozenset(
            code
            for code in codes
            if risk.penalty_hit(series.industry_of(code), series.board_of(code)) is not None
        )
        return trigger, penalized

    def split_consensus_flags(
        self,
        day: str,
        codes: set[str] | frozenset[str] | list[str],
    ) -> SplitConsensusFlags:
        """计算某日 L2 多经理拆分共识保护因子与命中行业暴露的代码集合（只读）。

        day 为信号日；规则在 split_consensus_data 中只使用 day 前一交易日及之前的
        行业行情与拆分事件。未触发时返回 active=False、因子均为 1.0；批量任务通过
        预加载序列复用，单日/盘中路径按日加载；不写数据库。
        """
        from pentad.finance.rankings.split_consensus_data import load_split_consensus_series

        series = self._split_consensus_series
        if series is None:
            series = load_split_consensus_series(self.conn, day, day)
        return series.flags_for_day(day, codes)

    def load_day(self, day: str, state: EngineState) -> DayFacts:
        attack = self._attack(day)
        defense = self._defense(day)
        codes = {holding.code for holding in state.holdings}
        codes.update(row.code for row in attack.ranks)
        codes.update(row.code for row in defense.candidates)
        codes.add(TREASURY_CODE)
        split_trigger, split_penalized_codes = self.split_day_flags(day, codes)
        consensus = self.split_consensus_flags(day, codes)
        return DayFacts(
            date=day,
            calendar=self.calendar,
            macro=self._macro(day),
            attack=attack,
            defense=defense,
            quotes=self._quotes(day, codes),
            names=self.names,
            qfq_revision=self.qfq_revision,
            overlay_vol20=self.overlay_vol20(day),
            theme_risk_multiplier=self.theme_risk_multiplier(day),
            split_trigger=split_trigger,
            split_penalized_codes=split_penalized_codes,
            split_consensus_active=consensus.active,
            split_consensus_industries=consensus.industries,
            split_consensus_affected_codes=consensus.affected_codes,
            split_consensus_market_factor=consensus.market_factor,
            split_consensus_industry_factor=consensus.industry_factor,
        )
