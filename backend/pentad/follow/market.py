"""在同一个 SQLite 只读事务中核对主历、真实价、策略快照和派生数据版本。"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, time

from pentad.finance.marketdata.changes import current_revisions, revision_mismatches

from .ledger import TOLERANCE, ZERO, Row, decimal

CLOSE = time(15)
OPEN = time(9, 15)  # 集合竞价开始后不再给当次开盘发单
MAX_TARGETS = 10


@dataclass
class Snapshot:
    dates: list[str]
    states: dict[str, Row]
    positions: dict[str, list[Row]]
    names: dict[str, str]
    issues: list[str]
    upcoming: str | None
    actions: dict[str, list[Row]]

    def target(self, d: str) -> Row:
        s = self.states[d]
        rows = self.positions.get(d, [])
        if s["data_status"] != "ok":
            raise ValueError(f"{d} 官方结果不完整，暂停调仓")
        if s["positions_count"] != len(rows) or len(rows) > MAX_TARGETS:
            raise ValueError("目标持仓数量不一致")
        if not rows and s["state"] != "cash":
            raise ValueError("非现金状态缺少目标")
        goals = {}
        for row in rows:
            if row["stale"] or row["price_date"] != d or not 0 < row["weight"] <= 1:
                raise ValueError(f"{d} {row['code']} 目标使用旧价或异常权重")
            goals[row["code"]] = row["weight"]
        total = sum((decimal(v) for v in goals.values()), ZERO)
        if len(goals) != len(rows) or abs(total + decimal(s["cash_weight"]) - 1) > TOLERANCE or total > 1 + TOLERANCE:
            raise ValueError("现金与仓位合计校验失败")
        return goals


def bars(c: sqlite3.Connection, d: str, codes: set[str]) -> dict[str, Row]:
    if not codes:
        return {}
    args = sorted(codes)
    marks = ",".join("?" for _ in args)
    rows = c.execute(f"SELECT * FROM etf_daily WHERE date=? AND code IN ({marks})", (d, *args))
    return {r["code"]: dict(r) for r in rows}


def checks(c: sqlite3.Connection, d: str, next_day: str | None, now: datetime, state: Row) -> list[str]:
    issues = []
    today = now.date().isoformat()
    if d > today or (d == today and now.time() < CLOSE):
        issues.append("信号日尚未收盘")
    if not next_day:
        issues.append("交易日历尚未覆盖下一交易日")
    elif next_day < today or (today == next_day and now.time() >= OPEN):
        issues.append("该开盘窗口已过，等待新的收盘结果")
    if state["data_status"] != "ok":
        issues.append("官方策略结果缺失或降级")
    if state["macro_date"] != d or state["regime"] not in ("bull", "bear"):
        issues.append("当日宏观状态不完整")
    rev = current_revisions(c)
    if revision_mismatches(rev) or rev.qfq_revision != state["qfq_revision"]:
        issues.append("复权、份额或分类已修订，等待重算")
    if not all((rev.derived_qfq_revision, rev.derived_category_revision, rev.derived_share_scale_revision)):
        issues.append("派生数据尚未完成版本核对")
    macro = c.execute("SELECT hs300_close,breadth60 FROM fact_macro_daily WHERE signal_date=?", (d,)).fetchone()
    if not macro or any(
        macro[k] is None or state[k] is None or abs(macro[k] - state[k]) > float(TOLERANCE)
        for k in ("hs300_close", "breadth60")
    ):
        issues.append("宏观事实与回测快照不符")
    runs = {r["strategy"]: r for r in c.execute("SELECT * FROM ranking_run WHERE signal_date=?", (d,))}
    prev = c.execute("SELECT max(date) FROM trade_calendar WHERE date<?", (d,)).fetchone()[0]
    for k in ("attack", "defense"):
        r = runs.get(k)
        if not r or r["status"] != "ok" or r["data_through"] != d or r["qfq_revision"] != state["qfq_revision"]:
            issues.append(f"{k} 排名或行情未同步")
        elif (
            not r["rows_total"]
            or r["rows_total"]
            != c.execute("SELECT COUNT(*) FROM ranking_daily WHERE signal_date=? AND strategy=?", (d, k)).fetchone()[0]
        ):
            issues.append(f"{k} 排名记录不完整")
        elif k == "attack" and r["shares_through"] != prev:
            issues.append("份额未严格截止上一交易日")
    return issues


def snapshot(c: sqlite3.Connection, start: str, now: datetime) -> Snapshot:
    states = {r["date"]: dict(r) for r in c.execute("SELECT * FROM allweather_state_daily ORDER BY date")}
    if not states:
        raise ValueError("暂无 Pentad 正式回测，请在运维中完成种子恢复与全链路计算")
    end = next(reversed(states))
    calendar = [
        r[0] for r in c.execute("SELECT date FROM trade_calendar WHERE date>=? ORDER BY date", (next(iter(states)),))
    ]
    next_day = next((t for t in calendar if t > end), None)
    ds = [d for d in calendar if max(start, next(iter(states))) <= d <= end]
    if not ds:
        raise ValueError(f"起算日晚于最新可用收盘 {end}，或日历未覆盖")
    if ds != [d for d in states if d >= start]:
        raise ValueError("交易日历与正式结果不连续，请先补齐数据")
    pos: dict[str, list[Row]] = {}
    for t in c.execute("SELECT * FROM allweather_position_daily WHERE date>=? ORDER BY date,code", (ds[0],)):
        pos.setdefault(t["date"], []).append(dict(t))
    names = dict(c.execute("SELECT code,name FROM etfs"))
    acts: dict[str, list[Row]] = {}
    for t in c.execute("SELECT * FROM etf_adjust_event WHERE ex_date>=?", (ds[0],)):
        acts.setdefault(t["ex_date"], []).append(dict(t))
    issues = checks(c, end, next_day, now, states[end])
    return Snapshot(ds, states, pos, names, issues, next_day, acts)
