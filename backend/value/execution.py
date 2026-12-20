from __future__ import annotations

from collections.abc import Mapping

from value.config import (
    COST_COMMISSION_BP,
    GEM_20PCT_DATE,
    LIMIT_RATE_20,
    LIMIT_RATE_MAIN,
    STAMP_TAX_BP_LEGACY,
    STAMP_TAX_BP_NEW,
    STAMP_TAX_CUT_DATE,
    TRADING_DAYS_PER_YEAR,
)

_EPS = 1e-9


def _sell_cost_rate(d: str) -> float:
    """卖出费率 = 佣金 + 印花税(2023-08-28 起减半)。"""
    stamp = STAMP_TAX_BP_NEW if d >= STAMP_TAX_CUT_DATE else STAMP_TAX_BP_LEGACY
    return (COST_COMMISSION_BP + stamp) / 1e4


def _buy_cost_rate() -> float:
    return COST_COMMISSION_BP / 1e4


def _limit_rate(code: str, d: str) -> float:
    """涨跌停幅度: 科创板开板即 20%; 创业板 2020-08-24 注册制起 20%; 其余主板 10%。"""
    if code.startswith(("688", "689")):
        return LIMIT_RATE_20
    if code.startswith(("300", "301")):
        return LIMIT_RATE_20 if d >= GEM_20PCT_DATE else LIMIT_RATE_MAIN
    return LIMIT_RATE_MAIN


def _sell_blocked(code: str, d: str, row: dict, prev_raw_close: float | None) -> bool:
    """一字跌停无法卖出: 开盘触跌停且全天未开板(high 亦 ≤ 跌停价)。
    缺 high/low 数据时退化为仅开盘价判定(保守)。"""
    if prev_raw_close is None or row.get("open") is None:
        return False
    limit_down = round(prev_raw_close * (1 - _limit_rate(code, d)), 2)
    if row["open"] > limit_down + _EPS:
        return False
    hi = row.get("high")
    return True if hi is None else hi <= limit_down + _EPS


def _buy_blocked(code: str, d: str, row: dict, prev_raw_close: float | None) -> bool:
    """一字涨停无法买入: 开盘触涨停且全天未开板(low 亦 ≥ 涨停价)。"""
    if prev_raw_close is None or row.get("open") is None:
        return False
    limit_up = round(prev_raw_close * (1 + _limit_rate(code, d)), 2)
    if row["open"] < limit_up - _EPS:
        return False
    lo = row.get("low")
    return True if lo is None else lo >= limit_up - _EPS


def _metrics(history: list[dict], trade_log: list[dict], dates: list[str], risk_free_pct: float) -> dict:
    eq = [h["equity"] for h in history]
    rf_d = risk_free_pct / 100 / TRADING_DAYS_PER_YEAR
    rets = [(eq[i] / eq[i - 1] - 1) for i in range(1, len(eq)) if eq[i - 1] > 0]
    excess = [r - rf_d for r in rets]
    n_years = len(eq) / TRADING_DAYS_PER_YEAR if eq else 0
    total_ret = (eq[-1] / eq[0] - 1) if eq else 0.0
    ann = ((eq[-1] / eq[0]) ** (1 / n_years) - 1) if eq and n_years > 0 and eq[0] > 0 else 0.0
    mean = sum(excess) / len(excess) if excess else 0.0
    var = sum((r - mean) ** 2 for r in excess) / len(excess) if excess else 0.0
    std = var**0.5
    sharpe = (mean / std * (TRADING_DAYS_PER_YEAR**0.5)) if std > 0 else 0.0
    peak = eq[0] if eq else 1.0
    maxdd = 0.0
    for v in eq:
        peak = max(peak, v)
        maxdd = min(maxdd, v / peak - 1)
    rounds = [t for t in trade_log if t["action"] == "SELL"]
    wins = sum(1 for t in rounds if (t.get("pnl_pct") or 0) > 0)
    util = sum(h["position_pct"] for h in history) / len(history) if history else 0.0
    return {
        "total_return_pct": round(total_ret * 100, 2),
        "annual_return_pct": round(ann * 100, 2),
        "sharpe": round(sharpe, 2),
        "max_drawdown_pct": round(maxdd * 100, 2),
        "calmar": round(ann / abs(maxdd), 2) if maxdd < 0 else 0.0,
        "win_rate_pct": round(wins / len(rounds) * 100, 1) if rounds else 0.0,
        "round_count": len(rounds),
        "trade_count": len(trade_log),
        "trades_per_year": round(len(trade_log) / n_years, 1) if n_years > 0 else 0.0,
        "utilization_pct": round(util, 1),
    }


def _next_cooldown(code: str, days: int, repeats: tuple[int, ...], stops: dict[str, int]) -> int:
    """实验版按单只股票的历史止损次数延长冷却，默认版本始终使用固定天数。"""
    if not repeats:
        return days
    previous = stops.get(code, 0)
    stops[code] = previous + 1
    return days if not previous else repeats[min(previous, len(repeats)) - 1]


def fill_orders(
    d: str,
    next_d: str | None,
    idx: int,
    kline: Mapping[str, Mapping[str, dict]],
    snapshots: dict[str, dict],
    prev_raw_close: dict[str, list[float | None]],
    cash: float,
    positions: dict[str, dict],
    pending: list[dict],
    blocked_log: list[dict],
    trade_log: list[dict],
    cooldown_until: dict[str, int],
    cooldown_days: int,
    repeat_cooldowns: tuple[int, ...],
    stop_counts: dict[str, int],
) -> tuple[float, list[dict]]:
    """开盘先卖后买。停牌、封板保留原有的买单取消和卖单顺延逻辑。"""
    due = [ev for ev in pending if ev["exec_date"] == d]
    pending = [ev for ev in pending if ev["exec_date"] != d]
    for ev in sorted(due, key=lambda e: 0 if e["action"] == "SELL" else 1):
        code = ev["code"]
        row = kline[code].get(d)
        tradable = row is not None and row.get("open") and row.get("aopen")
        if ev["action"] == "SELL":
            pos = positions.get(code)
            if not pos:
                continue
            if row is None or not tradable:  # 停牌 → 顺延复牌再卖
                if next_d:
                    ev["exec_date"] = next_d
                    pending.append(ev)
                continue
            if _sell_blocked(code, d, row, prev_raw_close[code][idx]):
                blocked_log.append({"date": d, "code": code, "action": "SELL", "why": "一字跌停无法卖出, 顺延"})
                if next_d:
                    ev["exec_date"] = next_d
                    pending.append(ev)
                continue
            positions.pop(code, None)
            adj_open = row["aopen"]
            gross = pos["adj_shares"] * adj_open
            net = gross * (1 - _sell_cost_rate(d))
            cash += net
            pnl_pct = round((net / pos["cash_in"] - 1) * 100, 2) if pos["cash_in"] > 0 else 0.0  # 实现盈亏(净额口径)
            if ev["rule"] == 1:
                cooldown_until[code] = idx + _next_cooldown(code, cooldown_days, repeat_cooldowns, stop_counts)
            trade_log.append(
                {
                    **{k: v for k, v in ev.items() if k != "exec_date"},
                    "exec_date": d,
                    "name": snapshots.get(code, {}).get("name", ""),
                    "price": row["open"],  # RAW 成交价(真实金额口径)
                    "shares": pos["raw_shares"],
                    "amount": round(pos["raw_shares"] * row["open"], 2),
                    "net_proceeds": round(net, 6),
                    "pnl_pct": pnl_pct,
                }
            )
        else:  # BUY
            if code in positions:
                continue
            if row is None or not tradable:  # 停牌 → 委托当日失效, 放弃(不追复牌价)
                blocked_log.append({"date": d, "code": code, "action": "BUY", "why": "执行日停牌, 放弃"})
                continue
            if _buy_blocked(code, d, row, prev_raw_close[code][idx]):
                blocked_log.append({"date": d, "code": code, "action": "BUY", "why": "一字涨停无法买入, 放弃"})
                continue
            amount = min(ev["amount"], cash)
            if amount <= 0:
                continue
            net_invest = amount * (1 - _buy_cost_rate())
            adj_open, raw_open = row["aopen"], row["open"]
            adj_shares = net_invest / adj_open
            raw_shares = net_invest / raw_open
            cash -= amount
            positions[code] = {
                "adj_shares": adj_shares,
                "raw_shares": raw_shares,
                "cost": adj_open,  # 规则基准成本(HFQ 空间)
                "cost_raw": raw_open,
                "cash_in": amount,
                "buy_date": d,
            }
            trade_log.append(
                {
                    **{k: v for k, v in ev.items() if k != "exec_date"},
                    "exec_date": d,
                    "name": snapshots.get(code, {}).get("name", ""),
                    "price": raw_open,
                    "shares": raw_shares,
                    "amount": round(amount, 6),  # 实际现金支出(含佣金)
                }
            )

    return cash, pending
