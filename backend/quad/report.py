"""回测结果 → 指标/交易明细/前端响应(纯函数, 无 I/O)。"""

from __future__ import annotations

import calendar
from datetime import date as _date

from quad.config import DRIFT_DAYS, RF, TRADING_DAYS_PER_YEAR
from quad.engine import Indicators, Result, cross_up, entry_weight, gate_ok


def _cal_years(d0: str, d1: str) -> float:
    return max((_date.fromisoformat(d1) - _date.fromisoformat(d0)).days / 365.25, 1e-9)


def _rets(curve: list[float]) -> list[float]:
    return [curve[i] / curve[i - 1] - 1 for i in range(1, len(curve)) if curve[i - 1]]


def curve_metrics(curve: list[float], dates: list[str]) -> dict:
    """净值曲线指标: 收益/波动/夏普/索提诺/回撤画像/卡玛。"""
    if len(curve) < 2:
        return {}
    r = _rets(curve)
    n = len(r)
    mu = sum(r) / n
    sd = (sum((x - mu) ** 2 for x in r) / (n - 1)) ** 0.5 if n > 1 else 0.0
    dn = [x for x in r if x < 0]
    dsd = (sum(x * x for x in dn) / n) ** 0.5 if dn else 0.0
    peak, peak_i, mdd, mdd_pi, mdd_ti = curve[0], 0, 0.0, 0, 0
    for i, v in enumerate(curve):
        if v > peak:
            peak, peak_i = v, i
        if v / peak - 1 < mdd:
            mdd, mdd_pi, mdd_ti = v / peak - 1, peak_i, i
    recover = next((j for j in range(mdd_ti, len(curve)) if curve[j] >= curve[mdd_pi]), None)
    run_max, under = curve[0], 0
    for v in curve:
        run_max = max(run_max, v)
        under += 1 if v < run_max else 0
    longest, start = 0, 0
    for i, v in enumerate(curve):
        if v >= curve[start]:
            longest, start = max(longest, i - start), i
    longest = max(longest, len(curve) - start)
    return {
        "start": dates[0],
        "end": dates[-1],
        "days": len(curve),
        "years": _cal_years(dates[0], dates[-1]),
        "total_ret": curve[-1] / curve[0] - 1,
        "cagr": (curve[-1] / curve[0]) ** (1 / _cal_years(dates[0], dates[-1])) - 1,
        "vol": sd * (TRADING_DAYS_PER_YEAR**0.5),
        "sharpe": (mu - RF / TRADING_DAYS_PER_YEAR) / sd * (TRADING_DAYS_PER_YEAR**0.5) if sd else 0.0,
        "sortino": (mu - RF / TRADING_DAYS_PER_YEAR) / dsd * (TRADING_DAYS_PER_YEAR**0.5) if dsd else 0.0,
        "mdd": mdd,
        "peak_date": dates[mdd_pi],
        "trough_date": dates[mdd_ti],
        "recover_date": dates[recover] if recover is not None else None,
        "mdd_years": _cal_years(dates[mdd_pi], dates[recover if recover is not None else -1]),
        "longest_underwater_years": longest / TRADING_DAYS_PER_YEAR,
        "underwater_pct": under / len(curve),
        "calmar": ((curve[-1] / curve[0]) ** (1 / _cal_years(dates[0], dates[-1])) - 1) / abs(mdd) if mdd < 0 else 0.0,
    }


def trade_stats(trades: list, years: float) -> dict:
    closed = [t for t in trades if t.exit_i >= 0]
    wins = [t for t in closed if t.exit_px > t.entry_px]
    losses = [t for t in closed if t.exit_px <= t.entry_px]
    gw = sum(t.exit_px / t.entry_px - 1 for t in wins)
    gl = -sum(t.exit_px / t.entry_px - 1 for t in losses)
    holds = [t.exit_i - t.entry_i for t in closed]
    return {
        "n_trades": len(closed),
        "win_rate": len(wins) / len(closed) if closed else 0.0,
        "avg_win": gw / len(wins) if wins else 0.0,
        "avg_loss": -gl / len(losses) if losses else 0.0,
        "profit_factor": (gw / gl) if gl > 0 else None,
        "profit_factor_inf": bool(gl <= 0 and gw > 0),
        "expectancy": (gw - gl) / len(closed) if closed else 0.0,
        "avg_hold_days": sum(holds) / len(holds) if holds else 0.0,
        "max_hold_days": max(holds, default=0),
        "worst_trough": min((t.trough / t.entry_px - 1 for t in closed), default=0.0),
        "best_trade": max((t.exit_px / t.entry_px - 1 for t in closed), default=0.0),
        "trades_per_year": len(closed) / years if years else 0.0,
        "max_hold_years": max((_cal_years(t.entry_date, t.exit_date) for t in closed), default=0.0),
    }


def trade_rows(trades: list, bars: list[dict], first_i: int) -> list[dict]:
    """逐笔明细: 前复权价 + 原始价 + 持仓期峰谷 + 卖后漂移。"""
    closes = [b["close"] for b in bars]
    d20, d60 = DRIFT_DAYS
    out = []
    for t in trades:
        drift = {}
        for tag, d in (("drift20", d20), ("drift60", d60)):
            drift[tag] = (
                closes[t.exit_i + d] / closes[t.exit_i] - 1 if 0 <= t.exit_i and t.exit_i + d < len(closes) else None
            )
        out.append(
            {
                "signal_date": t.signal_date,
                "confirm_date": t.confirm_date,
                "entry_date": t.entry_date,
                "entry_px": round(t.entry_px, 4),
                "entry_raw": round(t.entry_raw, 4),
                "exit_date": t.exit_date or None,
                "exit_px": round(t.exit_px, 4) if t.exit_px else None,
                "exit_raw": round(t.exit_raw, 4) if t.exit_raw else None,
                "ret": (t.exit_px / t.entry_px - 1) if t.exit_px else None,
                "days": (t.exit_i - t.entry_i) if t.exit_i >= 0 else None,
                "peak": t.peak / t.entry_px - 1,
                "trough": t.trough / t.entry_px - 1,
                "weight": round(t.weight, 4),
                "trail_armed": bool(t.trail_armed),
                "reason": t.reason or "持仓中",
                "open": t.exit_i < 0,
                **drift,
            }
        )
    return out


def _at(seq: list, i: int):
    """安全取序列值: 估值型标的的慢线/斜率序列为空, 统一返回 None。"""
    return seq[i] if 0 <= i < len(seq) else None


def _month_window(asof: str) -> tuple[str, str]:
    """月频估值的生效区间: 2024-12-31 的月末值 → 2025-01-01 ~ 2025-01-31 生效(次月才用, 无前视)。"""
    y, m = int(asof[:4]), int(asof[5:7])
    y2, m2 = (y + 1, 1) if m == 12 else (y, m + 1)
    last = calendar.monthrange(y2, m2)[1]
    return f"{y2:04d}-{m2:02d}-01", f"{y2:04d}-{m2:02d}-{last:02d}"


BUY_KEYS = {"pb", "cross", "confirm", "gate", "atr"}
# "hold"(破线天数) 只在持仓时作为卖出条件, 不参与"距买入还差"的判断, 避免噪声
SELL_KEYS = {"sell_pb", "hold", "hold_ma", "trail", "tp"}


def build_guidance(inst: dict, res: Result, conds: list[dict], state: dict, next_td: str | None) -> dict:
    """实盘操作指引: 把"末日收盘的信号"翻译成"下一交易日开盘做什么"。

    action: BUY/SELL=下一交易日开盘必须操作; HOLD=持仓无需动作; WAIT=空仓等信号。
    watch 列出当前真正决定成败的条件(已满足/未满足), lines 是可直接读的执行说明。
    """
    buy_conds = [c for c in conds if c["key"] in BUY_KEYS]
    sell_conds = [c for c in conds if c["key"] in SELL_KEYS]

    def joined(items: list[dict]) -> str:
        return " + ".join(" ".join(c["label"].split()) for c in items)

    day = next_td or "次一交易日"
    if res.pending_action == "buy":
        w = res.pending_weight
        return {
            "action": "BUY",
            "title": f"{day} 开盘买入",
            "weight": round(w, 4),
            "signal_date": state["as_of"],
            "lines": [
                f"信号日 {state['as_of']} 收盘已成立: " + joined(buy_conds),
                f"建议仓位 {w * 100:.0f}%(总资产口径), 按开盘价成交, 回测同口径",
                "若开盘前出现重大消息/停牌, 以实际能否成交为准, 不追价补单",
            ],
            "watch": buy_conds,
        }
    if res.pending_action == "sell":
        pnl = state.get("pnl")
        return {
            "action": "SELL",
            "title": f"{day} 开盘清仓",
            "weight": 0.0,
            "signal_date": state["as_of"],
            "lines": [
                f"信号日 {state['as_of']} 收盘触发: {res.pending_reason}",
                f"当前浮盈 {pnl * 100:+.1f}%" if pnl is not None else "当前持仓",
                "回测按开盘价成交; 开盘集合竞价挂对手价即可",
            ],
            "watch": sell_conds,
        }
    if state["in_pos"]:
        return {
            "action": "HOLD",
            "title": "持仓中 · 无需操作",
            "weight": state["weight"],
            "signal_date": None,
            "lines": [
                f"自 {state['entry_date']} 买入, 成本 {state['entry_px']}, 浮盈 {state['pnl'] * 100:+.1f}%",
                "下一动作只看下面这几条退出条件, 任一触发则次一交易日开盘清仓",
            ],
            "watch": sell_conds,
        }
    missing = [c for c in buy_conds if not c["ok"]]
    return {
        "action": "WAIT",
        "title": "空仓等待 · 无需操作",
        "weight": state["weight"],
        "signal_date": None,
        "lines": [
            "距买入还差: " + joined(missing) if missing else "买入条件已全部满足",
            "信号只在收盘后评估, 次日开盘执行; 盘中不预判",
        ],
        "watch": missing or buy_conds,
    }


def current_state(bars: list[dict], inst: dict, ind: Indicators, res: Result, next_td: str | None = None) -> dict:
    """末日状态 + 逐条条件打勾(页面用: 让人一眼看出"现在差哪一条")。"""
    i = len(bars) - 1
    k = 1.0 / (bars[-1].get("factor") or 1.0)
    close_q = bars[i]["close"] * k
    op = next((t for t in res.trades if t.exit_i < 0), None)
    held = next((t for t in res.trades if t.exit_date == bars[i]["date"]), None)
    mf, ms = _at(ind.ma_fast, i), _at(ind.ma_slow, i)
    mf_q = mf * k if mf is not None else None
    ms_q = ms * k if ms is not None else None
    below = _at(ind.below_run, i) or 0
    atr = _at(ind.atr, i)
    vol = _at(ind.vol, i)
    confirm = int(inst.get("confirm_days") or 0)
    conds: list[dict] = []
    st = ind.pb[i]
    if inst["kind"] == "valuation":
        conds.append(
            {
                "key": "pb",
                "label": f"PB 分位 ≤ {inst['buy_pct'] * 100:.0f}%",
                "value": f"{st['pct'] * 100:.1f}% (PB {st['pb']:.2f}, 截至 {st['asof']})" if st else "无数据",
                "ok": bool(st and st["pct"] <= inst["buy_pct"]),
            }
        )
        conds.append(
            {
                "key": "cross",
                "label": f"收盘上穿 MA{inst['ma']}",
                "value": f"{close_q:.3f} / MA {mf_q:.3f}" if mf_q else "暖机中",
                "ok": cross_up(ind.close, ind.ma_fast, i),
            }
        )
        if confirm:
            conds.append(
                {
                    "key": "confirm",
                    "label": f"连续 {confirm} 日站稳 MA{inst['ma']}",
                    "value": f"{res.armed_count[i]}/{confirm}" + (" (警戒中)" if res.armed[i] else ""),
                    "ok": res.armed_count[i] >= confirm,
                }
            )
        conds.append(
            {
                "key": "hold",
                "label": f"破 MA{inst['ma']} 连续天数 < {inst['break_confirm']}",
                "value": f"{below} 天",
                "ok": below < int(inst["break_confirm"]),
            }
        )
    else:
        conds.append(
            {
                "key": "cross",
                "label": f"收盘上穿 MA{inst['fast_ma']}",
                "value": f"{close_q:.3f} / MA {mf_q:.3f}" if mf_q else "暖机中",
                "ok": cross_up(ind.close, ind.ma_fast, i),
            }
        )
        gate_label = f"收盘 > MA{inst['slow_ma']}" if inst["gate"] == "price_above_slow" else "MA200 斜率 > 0"
        sl = _at(ind.slope, i)
        gate_val = (
            f"{close_q:.3f} / MA {ms_q:.3f}"
            if inst["gate"] == "price_above_slow" and ms_q
            else (f"斜率 {sl:+.3f}" if sl is not None else "暖机中")
        )
        conds.append({"key": "gate", "label": gate_label, "value": gate_val, "ok": gate_ok(inst, ind, i)})
        conds.append(
            {
                "key": "confirm",
                "label": f"连续 {confirm} 日站稳 MA{inst['fast_ma']}"
                + (" 且确认日闸门/斜率仍成立" if inst.get("gate_recheck") or inst.get("slope_recheck") else ""),
                "value": f"{res.armed_count[i]}/{confirm}" + (" (警戒中)" if res.armed[i] else ""),
                "ok": res.armed_count[i] >= confirm,
            }
        )
        if inst.get("atr_mult"):
            cap = mf_q + float(inst["atr_mult"]) * atr * k if (mf_q is not None and atr is not None) else None
            conds.append(
                {
                    "key": "atr",
                    "label": f"确认日收盘 ≤ MA{inst['fast_ma']} + {inst['atr_mult']}×ATR{inst.get('atr_window', 14)}",
                    "value": f"{close_q:.3f} / 上限 {cap:.3f}" if cap is not None else "暖机中",
                    "ok": cap is not None and close_q <= cap,
                }
            )
    if op is not None:
        pnl = close_q / op.entry_px - 1
        if inst["kind"] == "valuation":
            conds.append(
                {
                    "key": "sell_pb",
                    "label": f"PB 分位 < {inst['sell_pct'] * 100:.0f}%",
                    "value": f"{st['pct'] * 100:.1f}%" if st else "无数据",
                    "ok": bool(st and st["pct"] < inst["sell_pct"]),
                }
            )
        else:
            conds.append(
                {
                    "key": "hold_ma",
                    "label": f"收盘 ≥ MA{inst['fast_ma']}",
                    "value": f"{close_q:.3f} / MA {mf_q:.3f}" if mf_q else "暖机中",
                    "ok": mf_q is not None and close_q >= mf_q,
                }
            )
        if inst.get("trail_arm"):
            dd = 1 - close_q / op.peak if op.peak else 0.0
            conds.append(
                {
                    "key": "trail",
                    "label": f"浮盈保护: ≥{inst['trail_arm'] * 100:.0f}% 激活后自最高收盘回撤 < {inst['trail_draw'] * 100:.0f}%",
                    "value": f"激活={'是' if op.trail_armed else '否'} · 浮盈 {pnl * 100:+.1f}% · 自峰值 {dd * 100:.1f}%",
                    "ok": not (op.trail_armed and dd >= inst["trail_draw"]),
                }
            )
        if inst.get("take_profit"):
            conds.append(
                {
                    "key": "tp",
                    "label": f"未触及买价×{1 + inst['take_profit']:.1f} 止盈",
                    "value": f"{pnl * 100:+.1f}% (自 {op.entry_date})",
                    "ok": pnl < inst["take_profit"],
                }
            )
        if op.weight < 1:
            conds.append(
                {"key": "weight", "label": "目标波动率仓位(持仓期不调)", "value": f"{op.weight * 100:.0f}%", "ok": True}
            )
    elif held is not None:
        conds.append({"key": "sold_today", "label": "今日触发卖出", "value": held.reason, "ok": False})
    would_w = entry_weight(inst, ind, i)
    traded_today = next((t for t in res.trades if t.exit_date == bars[i]["date"] and t.reason != "数据末端强平"), None)
    bought_today = next((t for t in res.trades if t.entry_date == bars[i]["date"]), None)
    last_exec: dict | None = None
    if bought_today is not None:
        last_exec = {
            "action": "BUY",
            "date": bought_today.entry_date,
            "px": round(bought_today.entry_px, 4),
            "signal_date": bought_today.signal_date,
            "weight": round(bought_today.weight, 4),
        }
    elif traded_today is not None:
        last_exec = {
            "action": "SELL",
            "date": traded_today.exit_date,
            "px": round(traded_today.exit_px, 4),
            "signal_date": traded_today.signal_date,
            "reason": traded_today.reason,
        }
    out = {
        "as_of": bars[i]["date"],
        "close": round(close_q, 4),
        "raw_close": bars[i]["raw_close"],
        "in_pos": op is not None,
        "entry_date": op.entry_date if op else None,
        "entry_px": round(op.entry_px, 4) if op else None,
        "pnl": round(close_q / op.entry_px - 1, 6) if op else None,
        "hold_days": (i - op.entry_i) if op else None,
        "weight": round(op.weight, 4) if op else round(would_w, 4),
        "trail_armed": bool(op.trail_armed) if op else False,
        "ma_fast": round(mf_q, 4) if mf_q is not None else None,
        "ma_slow": round(ms_q, 4) if ms_q is not None else None,
        "slope": round(_at(ind.slope, i), 4) if _at(ind.slope, i) is not None else None,
        "atr": round(atr * k, 4) if atr is not None else None,
        "vol60": round(vol, 4) if vol is not None else None,
        "pb": round(st["pb"], 4) if st else None,
        "pb_pct": round(st["pct"], 4) if st else None,
        "pb_asof": st["asof"] if st else None,
        "pb_effective_from": _month_window(st["asof"])[0] if st else None,
        "pb_effective_to": _month_window(st["asof"])[1] if st else None,
        "below_run": below,
        "armed_count": res.armed_count[i],
        "armed": res.armed[i],
        "pending_action": res.pending_action,
        "pending_reason": res.pending_reason,
        "pending_weight": round(res.pending_weight, 4),
        "next_trading_day": next_td,
        "last_executed": last_exec,
        "conditions": conds,
    }
    out["guidance"] = build_guidance(inst, res, conds, out, next_td)
    return out
