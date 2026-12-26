"""L4 每日排名事实：把当天候选池的 score/rank/status 写入 ranking_daily。

攻击排名复用 `core_data.score_signal(shares_before=True)`，与进攻评分同源；
防御排名复用 `defense.build_at`。页面与全天候引擎只读这张表，排名不再由页面现算。

时点纪律：`signal_date` 只读 <= 当天的数据；攻击份额严格早于 signal（T-1），
实际使用的份额日期写进 `shares_through`，决策层不得再用之后的份额重算。
"""

from __future__ import annotations

import json
import sqlite3
import time
import zlib
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from pentad.finance.marketdata.repositories import adjustments as adjust_repo
from pentad.finance.rankings import defense
from pentad.finance.rankings.constants import ATTACK_RULE_VERSION, DEFENSE_RULE_VERSION
from pentad.finance.rankings.market_split_data import load_market_split_factor
from pentad.finance.rankings.scoring import features
from pentad.finance.rankings.scoring.core import data as core_data
from pentad.finance.rankings.scoring.core.rebalance import rebalance
from pentad.finance.rankings.split_risk import day_split_risk_payload
from pentad.finance.rankings.split_risk_data import load_split_risk_series

RUN_OK = "ok"
RUN_EMPTY = "empty"
RUN_FAILED = "failed"


def shares_through(conn: sqlite3.Connection, signal: str) -> str | None:
    """严格早于 signal 的最后一个份额日期（T-1 口径）。"""
    row = conn.execute(
        "SELECT MAX(date) FROM etf_shares WHERE date < ?", (signal,)
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _stamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def build_attack_day(
    conn: sqlite3.Connection,
    signal: str,
    min_aum: float = features.DEFAULT_MIN_AUM_YI,
    today_bars: dict[str, dict[str, Any]] | None = None,
    today_index: dict[str, Any] | None = None,
    macro: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """进攻候选池排名 + 展开行因子明细（与进攻排名同一评分函数）。

    行业拆分风险按 signal 日读取：盘中由 macro 覆盖当日 risk_condition，
    盘后/回填读 settled 宏观事实；拆分事件严格早于信号日（T+1 可用）。
    全市场20日拆分ETF因子只读 fact_macro_split_daily 中严格早于 signal 的最近事实行。
    """
    ctx = core_data.load_context(
        conn, signal, today_bars=today_bars, today_index=today_index
    )
    split_risk = load_split_risk_series(conn, signal, signal, macro_override=macro)
    day_risk = split_risk.for_day(signal)
    market_split = load_market_split_factor(conn, signal)
    scored = core_data.score_signal(
        ctx,
        signal,
        min_aum,
        shares_before=True,
        industries_by_code=split_risk.industries,
        boards_by_code=split_risk.boards,
        exposures_by_code=split_risk.exposures,
        split_risk=day_risk,
        market_split=market_split,
    )
    qfq_revision = adjust_repo.qfq_revision(conn)
    through = shares_through(conn, signal)
    generated_at = _stamp()
    rows = [
        {
            "strategy": "attack",
            "signal_date": signal,
            "code": str(row["code"]),
            "score": row.get("core_score"),
            "rank": row.get("core_rank"),
            "in_pool": 1,
            "status": "candidate",
            "shares_through": through,
            "qfq_revision": qfq_revision,
            "rule_version": ATTACK_RULE_VERSION,
            "generated_at": generated_at,
        }
        for row in scored
    ]
    details = {
        str(row["code"]): {
            "stage_text": "策略评分池",
            "core_factors": row.get("core_factors"),
            "industry": row.get("industry"),
            "industry_label": split_risk.industry_label_of(row.get("industry")),
            "board": row.get("board"),
            "board_label": split_risk.board_label_of(row.get("board")),
            "split_kind": row.get("split_kind"),
            "split_industry": row.get("split_industry"),
            "split_industry_label": split_risk.industry_label_of(row.get("split_industry")),
            "split_exposure": row.get("split_exposure"),
            "split_penalty": row.get("split_penalty", 0.0),
            "split_risk": row.get("split_status"),
            "market_split": market_split.to_dict() if market_split is not None else None,
        }
        for row in scored
        if row.get("core_factors")
    }
    return rows, {
        "scored": len(scored),
        "details": details,
        "split_risk_day": day_split_risk_payload(day_risk),
        "market_split": market_split.to_dict() if market_split is not None else None,
    }


def build_defense_day(
    conn: sqlite3.Connection,
    signal: str,
    today_bars: dict[str, dict[str, Any]] | None = None,
    today_index: dict[str, Any] | None = None,
    macro: dict[str, Any] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """防御候选池排名 + 展开行候选指标（硬底线后的全部候选）。"""
    basket = defense.build_at(
        conn,
        signal,
        with_ma60=True,
        today_bars=today_bars,
        today_index=today_index,
        macro_override=macro,
    )
    qfq_revision = adjust_repo.qfq_revision(conn)
    generated_at = _stamp()
    ranking = basket.get("ranking") or []
    rows = [
        {
            "strategy": "defense",
            "signal_date": signal,
            "code": str(row["code"]),
            "score": row.get("score"),
            "rank": row.get("rank"),
            "in_pool": 1,
            "status": row.get("status_kind") or row.get("status"),
            "shares_through": None,  # 防御资格走成交额流动性，不读份额
            "qfq_revision": qfq_revision,
            "rule_version": DEFENSE_RULE_VERSION,
            "generated_at": generated_at,
        }
        for row in ranking
    ]
    details = {str(row["code"]): row for row in ranking}
    return rows, {"scored": len(ranking), "details": details}


def _upsert_rows(conn: sqlite3.Connection, rows: list[dict[str, Any]]) -> None:
    if not rows:
        return
    conn.executemany(
        "INSERT INTO ranking_daily "
        "(strategy, signal_date, code, score, rank, in_pool, status, shares_through, "
        " qfq_revision, rule_version, generated_at) "
        "VALUES (:strategy, :signal_date, :code, :score, :rank, :in_pool, :status, "
        " :shares_through, :qfq_revision, :rule_version, :generated_at) "
        "ON CONFLICT(strategy, signal_date, code) DO UPDATE SET "
        "score=excluded.score, rank=excluded.rank, in_pool=excluded.in_pool, "
        "status=excluded.status, shares_through=excluded.shares_through, "
        "qfq_revision=excluded.qfq_revision, rule_version=excluded.rule_version, "
        "generated_at=excluded.generated_at",
        rows,
    )


def _run_row(
    conn: sqlite3.Connection,
    signal: str,
    strategy: str,
    rows_total: int,
    status: str,
    duration_ms: int | None,
    error: str | None = None,
    *,
    shares_through_value: str | None = None,
    compute_shares: bool = True,
    qfq_revision: str | None = None,
    rule_version: str | None = None,
    generated_at: str | None = None,
) -> dict[str, Any]:
    """一次排名运行的槽位: 即使 0 行也记录, 并带上计算时的数据边界。"""
    universe = conn.execute("SELECT COUNT(*) FROM etf_daily WHERE date=?", (signal,)).fetchone()[0]
    data_through = conn.execute("SELECT MAX(date) FROM etf_daily WHERE date<=?", (signal,)).fetchone()[0]
    default_rule = ATTACK_RULE_VERSION if strategy == "attack" else DEFENSE_RULE_VERSION
    if compute_shares:
        shares_value = shares_through(conn, signal) if strategy == "attack" else None
    else:
        shares_value = shares_through_value if strategy == "attack" else None
    return {
        "strategy": strategy,
        "signal_date": signal,
        "status": status,
        "rows_total": rows_total,
        "universe": int(universe or 0),
        "shares_through": shares_value,
        "qfq_revision": qfq_revision if qfq_revision is not None else adjust_repo.qfq_revision(conn),
        "rule_version": rule_version or default_rule,
        "data_through": str(data_through)[:10] if data_through else None,
        "duration_ms": duration_ms,
        "error": error,
        "generated_at": generated_at or _stamp(),
    }


def _upsert_run(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO ranking_run "
        "(strategy, signal_date, status, rows_total, universe, shares_through, qfq_revision, "
        " rule_version, data_through, duration_ms, error, generated_at) "
        "VALUES (:strategy, :signal_date, :status, :rows_total, :universe, :shares_through, "
        " :qfq_revision, :rule_version, :data_through, :duration_ms, :error, :generated_at) "
        "ON CONFLICT(strategy, signal_date) DO UPDATE SET "
        "status=excluded.status, rows_total=excluded.rows_total, universe=excluded.universe, "
        "shares_through=excluded.shares_through, qfq_revision=excluded.qfq_revision, "
        "rule_version=excluded.rule_version, data_through=excluded.data_through, "
        "duration_ms=excluded.duration_ms, error=excluded.error, generated_at=excluded.generated_at",
        row,
    )


def write_run(conn: sqlite3.Connection, row: dict[str, Any]) -> None:
    with conn:
        _upsert_run(conn, row)


def _upsert_detail(
    conn: sqlite3.Connection,
    strategy: str,
    signal: str,
    payload: dict[str, Any],
    run: dict[str, Any],
) -> None:
    body = {"strategy": strategy, "date": signal, **payload}
    blob = zlib.compress(
        json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    )
    conn.execute(
        "INSERT INTO ranking_detail_daily "
        "(strategy, signal_date, generated_at, qfq_revision, payload) "
        "VALUES (?, ?, ?, ?, ?) ON CONFLICT(strategy, signal_date) DO UPDATE SET "
        "generated_at=excluded.generated_at, qfq_revision=excluded.qfq_revision, "
        "payload=excluded.payload",
        (strategy, signal, run["generated_at"], run["qfq_revision"], blob),
    )


def _quote_bar(signal: str, quote: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(quote, dict):
        return None
    price = quote.get("price")
    if not isinstance(price, (int, float)) or price <= 0:
        return None
    volume = quote.get("volume")
    return {
        "date": signal,
        "open": quote.get("open") or price,
        "close": float(price),
        "high": quote.get("high") or price,
        "low": quote.get("low") or price,
        "volume": float(volume) if isinstance(volume, (int, float)) else 0.0,
        "raw_close": float(price),
    }


def _previous_ranking_day(conn: sqlite3.Connection, day: str) -> str | None:
    """day 之前最近一期已落库排名（盘中排名变化的比较基准）。"""
    row = conn.execute(
        "SELECT MAX(signal_date) FROM ranking_run WHERE status IN (?, ?) AND signal_date < ?",
        (RUN_OK, RUN_EMPTY, day),
    ).fetchone()
    return str(row[0])[:10] if row and row[0] else None


def _rank_map(conn: sqlite3.Connection, strategy: str, day: str | None) -> dict[str, int]:
    if not day:
        return {}
    return {
        str(row["code"]): int(row["rank"])
        for row in conn.execute(
            "SELECT code, rank FROM ranking_daily WHERE strategy=? AND signal_date=? AND rank IS NOT NULL",
            (strategy, day),
        )
    }


def annotate_rows(
    strategy: str,
    rows: list[dict[str, Any]],
    held_weights: Mapping[str, float] | None = None,
) -> list[dict[str, Any]]:
    """读时装饰排名行：补当前持仓 held/held_weight，进攻按 canonical rebalance 补 selected。"""
    weights = {str(code): float(weight) for code, weight in (held_weights or {}).items()}
    selected_codes: set[str] = set()
    if strategy == "attack" and rows:
        ranked: list[tuple[int, str]] = []
        for row in rows:
            code = row.get("code")
            rank = row.get("attack_rank")
            if rank is None:
                rank = row.get("rank")
            if code is not None and rank is not None:
                ranked.append((int(rank), str(code)))
        ranked_codes = [code for _, code in sorted(ranked)]
        selected_codes = set(rebalance(list(weights), ranked_codes))
    annotated: list[dict[str, Any]] = []
    for row in rows:
        code = str(row.get("code"))
        item = dict(row)
        item["held"] = code in weights
        item["held_weight"] = weights.get(code)
        if strategy == "attack":
            item["selected"] = code in selected_codes
        annotated.append(item)
    return annotated


def build_intraday_rankings(
    conn: sqlite3.Connection,
    signal: str,
    quotes: dict[str, dict[str, Any]],
    macro: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """用实时行情合成今日 bar，生成盘中进攻/防御排名快照（不写正式 ranking_* 表）。"""
    prev_day = _previous_ranking_day(conn, signal)
    prev_attack = _rank_map(conn, "attack", prev_day)
    prev_defense = _rank_map(conn, "defense", prev_day)
    today_bars = {
        code: bar
        for code, quote in quotes.items()
        if code != "000300" and (bar := _quote_bar(signal, quote)) is not None
    }
    today_index = _quote_bar(signal, quotes.get("000300"))
    attack_rows, attack_detail = build_attack_day(
        conn,
        signal,
        today_bars=today_bars,
        today_index=today_index,
        macro=macro,
    )
    defense_rows, defense_detail = build_defense_day(
        conn, signal, today_bars=today_bars, today_index=today_index, macro=macro
    )
    names = {code: info.get("name") for code, info in features.load_meta(conn).items()}

    def attack_payload() -> dict[str, Any]:
        details = attack_detail.get("details", {})
        rows = []
        for row in attack_rows:
            code = str(row["code"])
            item = details.get(code, {})
            quote = quotes.get(code, {})
            rows.append(
                {
                    "code": code,
                    "name": names.get(code),
                    "theme": None,
                    "stage": item.get("stage_text"),
                    "reason_text": item.get("stage_text"),
                    "last_bar": signal,
                    "last_close": quote.get("price"),
                    "last_pct": quote.get("pct"),
                    "attack_rank": row["rank"],
                    "attack_score": row["score"],
                    "score": row["score"],
                    "prev_rank": prev_attack.get(code),
                    "core_factors": item.get("core_factors"),
                    "selected": False,
                }
            )
        return {
            "trade_date": signal,
            "as_of": signal,
            "live": True,
            "scored": len(rows),
            "prev_rank_available": prev_day is not None,
            "rows": rows,
        }

    def defense_payload() -> dict[str, Any]:
        details = defense_detail.get("details", {})
        rows = []
        for code, item in details.items():
            row = dict(item)
            quote = quotes.get(str(code), {})
            row.setdefault("code", str(code))
            row.setdefault("name", names.get(str(code)))
            row.setdefault("last_close", quote.get("price"))
            if quote.get("pct") is not None:
                row["last_pct"] = quote.get("pct")
            else:
                row.setdefault("last_pct", None)
            row.setdefault("selected", False)
            row["prev_rank"] = prev_defense.get(str(code))
            rows.append(row)
        return {
            "trade_date": signal,
            "as_of": signal,
            "live": True,
            "scored": len(rows),
            "prev_rank_available": prev_day is not None,
            "rows": rows,
        }

    return attack_payload(), defense_payload()


def build_day(
    conn: sqlite3.Connection,
    signal: str,
    strategies: tuple[str, ...] = ("attack", "defense"),
) -> dict[str, int]:
    """构建并写入某一天的排名事实、运行槽位与因子明细（0 行也写空槽位）。"""
    written: dict[str, int] = {}
    builders = {"attack": build_attack_day, "defense": build_defense_day}
    for strategy in strategies:
        started = time.monotonic()
        try:
            rows, detail = builders[strategy](conn, signal)
        except Exception as exc:  # noqa: BLE001 - 失败也要留槽位, 再原样抛出
            elapsed = int((time.monotonic() - started) * 1000)
            write_run(conn, _run_row(conn, signal, strategy, 0, RUN_FAILED, elapsed, str(exc)))
            raise
        elapsed = int((time.monotonic() - started) * 1000)
        status = RUN_OK if rows else RUN_EMPTY
        run = _run_row(conn, signal, strategy, len(rows), status, elapsed)
        with conn:
            # 整日替换：旧版本池子里存在、这次已不在池内的代码必须一起清掉，
            # 否则 ranking_daily 会残留旧行，和 ranking_run/因子明细对不上。
            conn.execute(
                "DELETE FROM ranking_daily WHERE strategy=? AND signal_date=?",
                (strategy, signal),
            )
            _upsert_rows(conn, rows)
            _upsert_run(conn, run)
            _upsert_detail(conn, strategy, signal, detail, run)
        written[strategy] = len(rows)
    return written

