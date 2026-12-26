#!/usr/bin/env python3
"""生成市场课三张静态教学图的数据。

数据全部来自当前库与当前引擎规则：
- allweather_state_daily：全天候净值、状态、宏观四象限输入
- allweather_position_daily / allweather_pnl_daily：逐日持仓、当日涨跌与贡献
- index_daily 000300：沪深300 日线
- 纯进攻：从窗口起点前一交易日全天候进攻断点出发，强制保持进攻的反事实
- 熊市空仓：红色危险背景的合并熊市区间内持币，其余时间跟随纯进攻；前一日信号次日生效
- 每个窗口输出策略折线、红色熊市蒙版 bear_episodes、顶部卡片 stats 与收益率/最大回撤对比表 comparison

输出：frontend/src/features/docs/data/marketLessons.json
"""

from __future__ import annotations

import argparse
import json
import math
import sqlite3
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

DEFAULT_DB = Path.home() / ".etf-monitor" / "pentad" / "dailyscope.db"
DEFAULT_OUT = ROOT / "frontend" / "src" / "pentad" / "features" / "docs" / "data" / "marketLessons.json"

COLOR_ALLWEATHER = "#1677ff"
COLOR_ATTACK = "#fa541c"
COLOR_BEAR_CASH = "#13c2c2"
COLOR_HS300 = "#8c8c8c"

BEAR_MERGE_GAP_DAYS = 5

Window = dict[str, Any]


def _fmt_pct(value: float | None) -> str:
    if value is None or not math.isfinite(value):
        return "—"
    if abs(value) < 0.05:
        return "0.0%"
    return f"{value:+.1f}%" if value > 0 else f"{value:.1f}%"


def _normalise(values: Sequence[float | None]) -> list[float | None]:
    base = next((v for v in values if v is not None and v > 0), None)
    if base is None:
        return [None for _ in values]
    return [None if v is None else 100.0 * v / base for v in values]


def _max_drawdown(dates: Sequence[str], values: Sequence[float | None]) -> dict[str, Any]:
    peak: float | None = None
    peak_date: str | None = None
    worst = 0.0
    trough_date: str | None = None
    worst_peak_date: str | None = None
    for day, value in zip(dates, values):
        if value is None:
            continue
        if peak is None or value > peak:
            peak = value
            peak_date = day
        if peak:
            drawdown = value / peak - 1.0
            if drawdown < worst:
                worst = drawdown
                trough_date = day
                worst_peak_date = peak_date
    return {
        "value": round(worst * 100.0, 2),
        "peak": worst_peak_date,
        "trough": trough_date,
    }


def _return_from(dates: Sequence[str], values: Sequence[float | None], start: str) -> float | None:
    base: float | None = None
    last: float | None = None
    for day, value in zip(dates, values):
        if value is None:
            continue
        if day >= start and base is None:
            base = value
        last = value
    if base is None or last is None or base <= 0:
        return None
    return (last / base - 1.0) * 100.0


def _segment_return(
    dates: Sequence[str], values: Sequence[float | None], start: str, end: str
) -> float | None:
    first: float | None = None
    last: float | None = None
    for day, value in zip(dates, values):
        if value is None or day < start or day > end:
            continue
        if first is None:
            first = value
        last = value
    if first is None or last is None or first <= 0:
        return None
    return (last / first - 1.0) * 100.0


def _latest_common_date(conn: sqlite3.Connection) -> str:
    """返回全天候与沪深300共同覆盖的最新交易日。"""
    row = conn.execute(
        "SELECT MAX(s.date) AS date FROM allweather_state_daily s "
        "JOIN index_daily i ON i.date = s.date AND i.code = '000300'"
    ).fetchone()
    if row is None or row["date"] is None:
        raise ValueError("数据库缺少全天候与沪深300共同交易日")
    return str(row["date"])[:10]


def _comparison_row(
    key: str,
    name: str,
    color: str,
    dates: Sequence[str],
    values: Sequence[float | None],
) -> dict[str, Any]:
    """生成对比表的一行：区间收益、最大回撤与回撤峰谷日期。"""
    if not dates:
        raise ValueError(f"{name} 缺少可对比的日期序列")
    total = _return_from(dates, values, dates[0])
    if total is None:
        raise ValueError(f"{name} 缺少可计算的区间收益")
    drawdown = _max_drawdown(dates, values)
    return {
        "key": key,
        "name": name,
        "color": color,
        "return_pct": round(total, 2),
        "max_drawdown_pct": drawdown["value"],
        "max_drawdown_peak": drawdown["peak"],
        "max_drawdown_trough": drawdown["trough"],
    }


def _episodes(flags: Sequence[bool]) -> list[tuple[str, str, int]]:
    """连续 True 区间；第三个值是区间内的交易日数。"""
    out: list[tuple[str, str, int]] = []
    start: int | None = None
    for index, flag in enumerate(flags):
        if flag and start is None:
            start = index
        elif not flag and start is not None:
            out.append((str(start), str(index - 1), index - start))
            start = None
    if start is not None:
        out.append((str(start), str(len(flags) - 1), len(flags) - start))
    return out


def _load_index(conn: sqlite3.Connection, end: str) -> dict[str, tuple[dict[str, Any], float | None]]:
    rows = conn.execute(
        "SELECT date, open, close, low, high FROM index_daily "
        "WHERE code='000300' AND date <= ? ORDER BY date",
        (end,),
    ).fetchall()
    window: list[float] = []
    total = 0.0
    out: dict[str, tuple[dict[str, Any], float | None]] = {}
    for row in rows:
        close = float(row["close"]) if row["close"] is not None else None
        if close is not None:
            window.append(close)
            total += close
            if len(window) > 250:
                total -= window.pop(0)
        ma250 = total / 250.0 if close is not None and len(window) == 250 else None
        out[str(row["date"])[:10]] = (dict(row), ma250)
    return out


def _state_of(row: sqlite3.Row) -> str | None:
    below = row["hs300_below_ma250"]
    breadth = row["breadth60"]
    threshold = row["breadth_threshold"]
    if below is None or breadth is None or threshold is None:
        return None
    above = not bool(below)
    breadth_ok = float(breadth) >= float(threshold)
    if above:
        return "normal" if breadth_ok else "sentiment"
    return "recovery" if breadth_ok else "danger"


def _load_window(
    conn: sqlite3.Connection,
    index: dict[str, tuple[dict[str, Any], float | None]],
    start: str,
    end: str,
) -> list[dict[str, Any]]:
    from pentad.finance.allweather.reasons import reason_text

    rows = conn.execute(
        "SELECT date, nav, state, regime, breadth60, breadth_threshold, "
        "hs300_close, hs300_ma250, hs300_below_ma250, risk_condition, "
        "cash_weight, is_rebalance, reason "
        "FROM allweather_state_daily WHERE date BETWEEN ? AND ? ORDER BY date",
        (start, end),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        day = str(row["date"])[:10]
        item = index.get(day)
        if item is None:
            continue
        idx_row, ma250 = item
        if any(idx_row.get(key) is None for key in ("open", "close", "low", "high")):
            continue
        out.append(
            {
                "date": day,
                "nav": row["nav"],
                "state": row["state"],
                "regime": row["regime"],
                "breadth60": row["breadth60"],
                "threshold": row["breadth_threshold"],
                "risk_condition": bool(row["risk_condition"]),
                "hs300_below_ma250": (
                    None if row["hs300_below_ma250"] is None else bool(row["hs300_below_ma250"])
                ),
                "cash_weight": row["cash_weight"],
                "is_rebalance": bool(row["is_rebalance"]),
                "reason": row["reason"],
                "reason_text": reason_text(row["reason"]),
                "open": float(idx_row["open"]),
                "close": float(idx_row["close"]),
                "low": float(idx_row["low"]),
                "high": float(idx_row["high"]),
                "ma250": ma250,
                "quadrant": _state_of(row),
            }
        )
    return out


def _attach_tooltip_data(
    conn: sqlite3.Connection,
    rows: Sequence[dict[str, Any]],
    start: str,
    end: str,
) -> dict[str, Any]:
    positions = conn.execute(
        "SELECT date, code, name, weight FROM allweather_position_daily "
        "WHERE date BETWEEN ? AND ? ORDER BY date, weight DESC",
        (start, end),
    ).fetchall()
    pnl = conn.execute(
        "SELECT date, code, day_return, contribution FROM allweather_pnl_daily "
        "WHERE date BETWEEN ? AND ?",
        (start, end),
    ).fetchall()
    pnl_map = {
        (str(row["date"])[:10], str(row["code"])): (row["day_return"], row["contribution"])
        for row in pnl
    }
    by_date: dict[str, list[list[Any]]] = {}
    names: dict[str, str | None] = {}
    for row in positions:
        day = str(row["date"])[:10]
        code = str(row["code"])
        names[code] = row["name"]
        day_return, contribution = pnl_map.get((day, code), (None, None))
        by_date.setdefault(day, []).append([code, row["weight"], day_return, contribution])
    return {
        "names": names,
        "holdings": [by_date.get(str(row["date"]), []) for row in rows],
        "cash_weight": [row["cash_weight"] for row in rows],
        "portfolio_state": [row["state"] for row in rows],
        "is_rebalance": [row["is_rebalance"] for row in rows],
        "reason_text": [row["reason_text"] for row in rows],
        "risk_condition": [row["risk_condition"] for row in rows],
    }


def _pure_attack_series(conn: sqlite3.Connection, start: str, end: str) -> dict[str, float]:
    """从 start 前一交易日断点出发强制保持进攻的反事实净值，start 收盘归一为 100。

    历史排名写入后若又发生新的分红/拆分事件，qfq_revision 会递增，旧 ranking_run
    的复权版本号与当前值不同；但统一复权因子不改变日收益，旧排名仍代表当时信号，
    因此重放时只校验日期、状态与规则版本。
    """
    from pentad.finance.allweather.data.facts import FactsRepository
    from pentad.finance.allweather.data.store import load_checkpoint
    from pentad.finance.allweather.engine.models import MacroDay
    from pentad.finance.allweather.engine.step import step_day
    from pentad.finance.rankings.constants import ATTACK_RULE_VERSION, DEFENSE_RULE_VERSION

    class _HistoricalFactsRepository(FactsRepository):
        def _run_usable(self, strategy: str, day: str, run: sqlite3.Row | None) -> str | None:
            if run is None:
                return "missing"
            status = str(run["status"])
            if status == "failed":
                return "failed"
            if status not in {"ok", "empty"}:
                return "failed"
            if str(run["data_through"] or "")[:10] != day:
                return "missing"
            expected = ATTACK_RULE_VERSION if strategy == "attack" else DEFENSE_RULE_VERSION
            if run["rule_version"] != expected:
                return "failed"
            return None

    state = load_checkpoint(conn, start)
    if state is None or state.state != "attack":
        raise ValueError(f"纯进攻需要 {start} 之前处于进攻状态的全天候断点")
    repo = _HistoricalFactsRepository(conn)
    base_nav: float | None = None
    out: dict[str, float] = {}
    for day in repo.trading_days(start, end):
        facts = repo.load_day(day, state)
        macro = facts.macro
        bull = (
            replace(macro, risk_condition=False)
            if macro is not None
            else MacroDay(date=day, risk_condition=False)
        )
        result = step_day(state, replace(facts, macro=bull))
        state = result.state_after
        if base_nav is None:
            base_nav = result.nav
        if base_nav is None or base_nav <= 0:
            raise ValueError(f"纯进攻在 {start} 缺少有效起点净值")
        out[day] = 100.0 * result.nav / base_nav
    if not out:
        raise ValueError(f"纯进攻区间 {start} → {end} 无交易日")
    return out


def _merged_danger_episodes(
    rows: Sequence[dict[str, Any]],
    max_gap: int = BEAR_MERGE_GAP_DAYS,
) -> list[dict[str, Any]]:
    """把红色危险象限背景合并为连贯的熊市区间。

    相邻两段危险象限之间最多相隔 max_gap 个交易日时合并为一段；返回的索引均指向
    窗口 rows，供图表蒙版、时长标注与熊市空仓策略共用同一套区间口径；同时计算
    区间内沪深300 收盘价最大回撤用于蒙版标签。
    """
    raw: list[tuple[int, int]] = []
    index = 0
    while index < len(rows):
        if rows[index]["quadrant"] != "danger":
            index += 1
            continue
        end = index
        while end + 1 < len(rows) and rows[end + 1]["quadrant"] == "danger":
            end += 1
        raw.append((index, end))
        index = end + 1
    merged: list[tuple[int, int]] = []
    for start, end in raw:
        if merged and start - merged[-1][1] - 1 <= max_gap:
            merged[-1] = (merged[-1][0], end)
        else:
            merged.append((start, end))
    out: list[dict[str, Any]] = []
    for start, end in merged:
        peak: float | None = None
        worst = 0.0
        for idx in range(start, end + 1):
            close = rows[idx].get("close")
            if close is None or not math.isfinite(float(close)):
                continue
            value = float(close)
            peak = value if peak is None else max(peak, value)
            if peak and peak > 0:
                worst = min(worst, value / peak - 1.0)
        out.append(
            {
                "start": rows[start]["date"],
                "end": rows[end]["date"],
                "start_index": start,
                "end_index": end,
                "days": end - start + 1,
                "danger_days": sum(
                    1 for idx in range(start, end + 1) if rows[idx]["quadrant"] == "danger"
                ),
                "segments": sum(1 for seg_start, seg_end in raw if seg_start >= start and seg_end <= end),
                "hs300_drawdown_pct": round(worst * 100.0, 2),
            }
        )
    return out


def _bear_cash_series(
    rows: Sequence[dict[str, Any]],
    base_values: Sequence[float | None],
    episodes: Sequence[dict[str, Any]],
) -> list[float]:
    """熊市空仓：红色危险背景合并区间内持币，其余时间跟随纯进攻的日收益。

    使用前一日收盘确认的熊市区间信号、当日收益生效，避免未来函数；起点归一为 100。
    合并区间内包含短暂的非红间隔，保证空仓段与图表红色蒙版连贯一致。
    """
    in_bear = [False] * len(rows)
    for episode in episodes:
        for index in range(int(episode["start_index"]), int(episode["end_index"]) + 1):
            in_bear[index] = True
    values = [100.0]
    for index in range(1, len(rows)):
        before = base_values[index - 1]
        current = base_values[index]
        daily = (
            0.0
            if in_bear[index - 1] or not before or current is None
            else current / before - 1.0
        )
        values.append(values[-1] * (1.0 + daily))
    return values


def _regime_switches(rows: Sequence[dict[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    previous: bool | None = None
    for row in rows:
        current = bool(row["risk_condition"])
        if previous is not None and current != previous:
            out.append({"date": row["date"], "type": "bear" if current else "bull"})
        previous = current
    return out


def _window_payload(
    rows: Sequence[dict[str, Any]],
    series: list[dict[str, Any]],
    tooltip: dict[str, Any],
    **extra: Any,
) -> Window:
    payload: Window = {
        "start": rows[0]["date"],
        "end": rows[-1]["date"],
        "dates": [row["date"] for row in rows],
        "ohlc": [[row["open"], row["close"], row["low"], row["high"]] for row in rows],
        "close": [row["close"] for row in rows],
        "ma250": [row["ma250"] for row in rows],
        "breadth60": [row["breadth60"] for row in rows],
        "threshold": next(
            (row["threshold"] for row in rows if row["threshold"] is not None), 0.30
        ),
        "states": [row["quadrant"] for row in rows],
        "series": series,
        **tooltip,
    }
    payload.update(extra)
    return payload


def _build_2026(
    conn: sqlite3.Connection,
    index: dict[str, tuple[dict[str, Any], float | None]],
    end: str,
) -> Window:
    start = "2025-12-05"
    rows = _load_window(conn, index, start, end)
    dates = [row["date"] for row in rows]
    nav = _normalise([row["nav"] for row in rows])
    hs300 = _normalise([row["close"] for row in rows])
    pure = _pure_attack_series(conn, start, end)
    attack_values = [pure[day] for day in dates]
    episodes = _merged_danger_episodes(rows)
    switch_row = next((row for row in rows if row["state"] == "defense"), None)
    if switch_row is None:
        raise ValueError("2026 窗口未找到防御切换日")
    switch = switch_row["date"]
    early_gap = [abs(a - b) for day, a, b in zip(dates, attack_values, nav) if day < switch]
    if early_gap and max(early_gap) > 0.1:
        raise ValueError(f"纯进攻与全天候在 {switch} 之前差异过大: {max(early_gap):.3f}")
    attack_md = _max_drawdown(dates, attack_values)
    nav_md = _max_drawdown(dates, nav)
    attack_after = _return_from(dates, attack_values, switch)
    nav_after = _return_from(dates, nav, switch)
    gap = abs((attack_after or 0.0) - (nav_after or 0.0))
    tooltip = _attach_tooltip_data(conn, rows, start, end)
    comparison = [
        _comparison_row("hs300", "沪深300", COLOR_HS300, dates, hs300),
        _comparison_row("attack", "纯进攻", COLOR_ATTACK, dates, attack_values),
        _comparison_row("allweather", "全天候", COLOR_ALLWEATHER, dates, nav),
    ]
    return _window_payload(
        rows,
        [
            {
                "key": "allweather",
                "name": "全天候",
                "color": COLOR_ALLWEATHER,
                "dashed": False,
                "values": nav,
            },
            {
                "key": "attack",
                "name": "纯进攻",
                "color": COLOR_ATTACK,
                "dashed": True,
                "values": attack_values,
            },
            {
                "key": "hs300",
                "name": "沪深300",
                "color": COLOR_HS300,
                "dashed": False,
                "values": hs300,
            },
        ],
        tooltip,
        key="2026",
        title="2026 行情：K 线与策略收益（起点=100）",
        marks=[
            {"date": switch, "label": "切防御", "color": COLOR_ALLWEATHER, "position": "top"},
        ],
        longest_episode=None,
        regime_switches=[],
        bear_episodes=episodes,
        comparison=comparison,
        stats=[
            {
                "label": "纯进攻最大回撤",
                "value": _fmt_pct(attack_md["value"]),
                "suffix": f"{attack_md['peak']} → {attack_md['trough']}",
            },
            {
                "label": "全天候最大回撤",
                "value": _fmt_pct(nav_md["value"]),
                "suffix": f"{nav_md['peak']} → {nav_md['trough']}",
            },
            {
                "label": "切防御后 · 纯进攻",
                "value": _fmt_pct(attack_after),
                "suffix": f"{switch[5:]} → {end[5:]}",
            },
            {
                "label": "切防御后 · 全天候",
                "value": _fmt_pct(nav_after),
                "suffix": f"{switch[5:]} → {end[5:]}",
            },
        ],
        caption=(
            "蜡烛 = 沪深300 日线（归一，起点=100）；折线右端标签为区间收益率；"
            "纯进攻 = 从 2025-12-05 当前持仓出发、强制保持进攻；"
            f"红色蒙版 = 熊市区间（相邻间隔 ≤{BEAR_MERGE_GAP_DAYS} 个交易日合并，"
            "标注持续天数与区间内沪深300最大回撤）；背景色 = 宏观四象限。"
        ),
        note=(
            f"{switch} 之前纯进攻与全天候完全重合；切防御后，纯进攻 {_fmt_pct(attack_after)}，"
            f"全天候 {_fmt_pct(nav_after)}，相差 {gap:.1f} 个百分点。"
        ),
    )


def _build_2024(
    conn: sqlite3.Connection,
    index: dict[str, tuple[dict[str, Any], float | None]],
    pure_history: dict[str, float],
) -> Window:
    start, end = "2024-01-02", "2024-12-31"
    rows = _load_window(conn, index, start, end)
    dates = [row["date"] for row in rows]
    nav = _normalise([row["nav"] for row in rows])
    hs300 = _normalise([row["close"] for row in rows])
    pure_base = pure_history.get(start)
    if not pure_base:
        raise ValueError(f"纯进攻历史缺少 {start} 净值")
    attack_values = [100.0 * pure_history[day] / pure_base for day in dates]
    episodes = _merged_danger_episodes(rows)
    bear_cash = _bear_cash_series(rows, attack_values, episodes)
    year = _return_from(dates, nav, start)
    bear_year = _return_from(dates, bear_cash, start)
    decline = _segment_return(dates, nav, "2024-08-02", "2024-09-13")
    rally = _segment_return(dates, nav, "2024-09-13", "2024-10-08")
    bear_rally = _segment_return(dates, bear_cash, "2024-09-13", "2024-10-08")
    tooltip = _attach_tooltip_data(conn, rows, start, end)
    comparison = [
        _comparison_row("bear_cash", "熊市空仓", COLOR_BEAR_CASH, dates, bear_cash),
        _comparison_row("allweather", "全天候", COLOR_ALLWEATHER, dates, nav),
        _comparison_row("hs300", "沪深300", COLOR_HS300, dates, hs300),
    ]
    return _window_payload(
        rows,
        [
            {
                "key": "allweather",
                "name": "全天候",
                "color": COLOR_ALLWEATHER,
                "dashed": False,
                "values": nav,
            },
            {
                "key": "bear_cash",
                "name": "熊市空仓",
                "color": COLOR_BEAR_CASH,
                "dashed": True,
                "values": bear_cash,
            },
            {
                "key": "hs300",
                "name": "沪深300",
                "color": COLOR_HS300,
                "dashed": False,
                "values": hs300,
            },
        ],
        tooltip,
        key="2024",
        title="2024 行情：熊市空仓与全天候（起点=100）",
        marks=[
            {
                "date": "2024-09-13",
                "label": "反转起点",
                "color": "#cf1322",
                "position": "bottom",
            },
            {
                "date": "2024-09-26",
                "label": "年线转多",
                "color": COLOR_ALLWEATHER,
                "position": "top",
            },
        ],
        longest_episode=None,
        regime_switches=[],
        bear_episodes=episodes,
        comparison=comparison,
        stats=[
            {
                "label": "2024 全年 · 熊市空仓",
                "value": _fmt_pct(bear_year),
                "suffix": "01-02 → 12-31",
            },
            {
                "label": "2024 全年 · 全天候",
                "value": _fmt_pct(year),
                "suffix": "01-02 → 12-31",
            },
            {
                "label": "反转段 · 熊市空仓",
                "value": _fmt_pct(bear_rally),
                "suffix": "09-13 → 10-08",
            },
            {
                "label": "反转段 · 全天候",
                "value": _fmt_pct(rally),
                "suffix": "09-13 → 10-08",
            },
        ],
        caption=(
            "蜡烛 = 沪深300 日线（归一，起点=100）；折线右端标签为区间收益率；"
            "熊市空仓 = 红色危险背景合并区间内持币，其余时间跟随纯进攻，前一日信号次日生效；"
            f"红色蒙版 = 熊市区间（相邻间隔 ≤{BEAR_MERGE_GAP_DAYS} 个交易日合并，"
            "标注持续天数与区间内沪深300最大回撤）；背景色 = 宏观四象限。"
        ),
        note=(
            f"熊市空仓在红色危险区间内持币（2024 年合并为 {len(episodes)} 段），其余时间跟随纯进攻；"
            f"全天候下跌段 {_fmt_pct(decline)}，反转段 {_fmt_pct(rally)}；"
            f"熊市空仓反转段 {_fmt_pct(bear_rally)}。"
        ),
    )


def _build_2021_2024(
    conn: sqlite3.Connection,
    index: dict[str, tuple[dict[str, Any], float | None]],
    pure_history: dict[str, float],
) -> Window:
    start, end = "2021-02-01", "2024-12-31"
    rows = _load_window(conn, index, start, end)
    dates = [row["date"] for row in rows]
    nav = _normalise([row["nav"] for row in rows])
    hs300 = _normalise([row["close"] for row in rows])
    attack_values = [pure_history[day] for day in dates]
    episodes = _merged_danger_episodes(rows)
    bear_cash = _bear_cash_series(rows, attack_values, episodes)
    year = _return_from(dates, nav, start)
    hs_year = _return_from(dates, hs300, start)
    nav_md = _max_drawdown(dates, nav)
    hs_md = _max_drawdown(dates, hs300)
    risk = _episodes([row["risk_condition"] for row in rows])
    short = sum(1 for _, _, days in risk if days <= 2)
    defense_entries = 0
    previous: str | None = None
    for row in rows:
        if row["state"] == "defense" and previous != "defense":
            defense_entries += 1
        previous = row["state"]
    defense_days = sum(1 for row in rows if row["state"] == "defense")
    sw = _regime_switches(rows)
    tooltip = _attach_tooltip_data(conn, rows, start, end)
    comparison = [
        _comparison_row("attack", "纯进攻", COLOR_ATTACK, dates, attack_values),
        _comparison_row("allweather", "全天候", COLOR_ALLWEATHER, dates, nav),
        _comparison_row("bear_cash", "熊市空仓", COLOR_BEAR_CASH, dates, bear_cash),
        _comparison_row("hs300", "沪深300", COLOR_HS300, dates, hs300),
    ]
    return _window_payload(
        rows,
        [
            {
                "key": "allweather",
                "name": "全天候",
                "color": COLOR_ALLWEATHER,
                "dashed": False,
                "values": nav,
            },
            {
                "key": "attack",
                "name": "纯进攻",
                "color": COLOR_ATTACK,
                "dashed": True,
                "values": attack_values,
            },
            {
                "key": "bear_cash",
                "name": "熊市空仓",
                "color": COLOR_BEAR_CASH,
                "dashed": True,
                "values": bear_cash,
            },
            {
                "key": "hs300",
                "name": "沪深300",
                "color": COLOR_HS300,
                "dashed": False,
                "values": hs300,
            },
        ],
        tooltip,
        key="2021-2024",
        title="2021–2024：反复的熊牛与四种做法（起点=100）",
        marks=[
            {
                "date": "2021-09-29",
                "label": "第一次触发",
                "color": "#cf1322",
                "position": "top",
            },
            {"date": "2024-09-24", "label": "反转", "color": COLOR_ALLWEATHER, "position": "bottom"},
        ],
        longest_episode=None,
        regime_switches=sw,
        bear_episodes=episodes,
        comparison=comparison,
        stats=[
            {
                "label": "风险条件触发",
                "value": f"{len(risk)} 次",
                "suffix": f"{short} 次仅 1–2 天",
            },
            {
                "label": "实际防御切换",
                "value": f"{defense_entries} 次",
                "suffix": f"防御天数 {defense_days}",
            },
            {
                "label": "2021–2024 · 全天候",
                "value": _fmt_pct(year),
                "suffix": f"最大回撤 {_fmt_pct(nav_md['value'])}",
            },
            {
                "label": "2021–2024 · 沪深300",
                "value": _fmt_pct(hs_year),
                "suffix": f"最大回撤 {_fmt_pct(hs_md['value'])}",
            },
        ],
        caption=(
            "蜡烛 = 沪深300 日线（归一，起点=100）；折线与 K 线同轴，右端标签为区间收益率；"
            "纯进攻 = 强制保持进攻反事实；熊市空仓 = 红色危险背景合并区间内持币，"
            "其余时间跟随纯进攻（前一日信号次日生效）；"
            f"红色蒙版 = 熊市区间（相邻间隔 ≤{BEAR_MERGE_GAP_DAYS} 个交易日合并，"
            "标注持续天数与区间内沪深300最大回撤）；"
            f"背景色 = 宏观四象限；细竖线 = 每次牛熊切换（{len(sw)} 次）。"
        ),
        note=(
            f"牛熊不是一次开关；{len(risk)} 次风险触发中 {short} 次只持续 1–2 天，"
            f"规则把噪声压缩成 {defense_entries} 次实际防御切换；"
            f"红色蒙版合并后共 {len(episodes)} 段熊市区间。"
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="生成市场课静态教学数据")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    latest = _latest_common_date(conn)
    index = _load_index(conn, latest)
    pure_history = _pure_attack_series(conn, "2021-02-01", "2024-12-31")
    windows = {
        "2026": _build_2026(conn, index, latest),
        "2024": _build_2024(conn, index, pure_history),
        "2021-2024": _build_2021_2024(conn, index, pure_history),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps({"windows": windows}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8",
    )
    print(f"wrote {args.out}")
    for key, window in windows.items():
        returns = {
            row["name"]: {
                "return": row["return_pct"],
                "max_drawdown": row["max_drawdown_pct"],
            }
            for row in window["comparison"]
        }
        print(f"  {key}: {len(window['dates'])} days, comparison={returns}")


if __name__ == "__main__":
    main()
