"""对抗性验证: 买入时点随机置换零假设 + PB 分位前向收益秩相关(纯函数, 无 I/O)。

零假设设计(两种, 页面都展示, 避免"挑一个好看的百分位"):
  A. 无条件置换: 保持策略的"每笔持仓天数序列"与笔数不变, 把每笔的买入日
     在可用窗口内均匀随机重抽, 复合同样笔数的持仓收益 → 得到"随便哪天买、拿同样久"
     的年化分布。策略百分位 = 落在该分布的位置。检验"买点是否比随机买点好"。
  B. 闸门内置换: 随机买入日只在"月级闸门成立"的日子抽(估值型=收盘在 MA250 上方;
     159949=收盘在 MA200 上方; 588000=MA200 斜率向上), 检验"PB 分位/上穿确认
     在闸门之外是否还有增量信息"。B 更严格, 是本页主口径。
"""

from __future__ import annotations

import random

from quad.config import CONTROL_RUNS, CONTROL_SEED
from quad.engine import Indicators


def _years(dates: list[str]) -> float:
    from datetime import date as _date

    return max((_date.fromisoformat(dates[-1]) - _date.fromisoformat(dates[0])).days / 365.25, 1e-9)


def _pct_rank(dist: list[float], value: float) -> float:
    return sum(1 for x in dist if x < value) / len(dist) if dist else 0.0


def _pack(dist: list[float], value: float) -> dict:
    s = sorted(dist)
    return {
        "percentile": round(_pct_rank(s, value), 4),
        "runs": len(s),
        "strategy": round(value, 6),
        "median": round(s[len(s) // 2], 6),
        "p10": round(s[int(len(s) * 0.10)], 6),
        "p90": round(s[int(len(s) * 0.90)], 6),
        "best": round(s[-1], 6),
        "worst": round(s[0], 6),
    }


def unconditional_null(
    closes: list[float],
    durations: list[int],
    first_i: int,
    strategy_cagr: float,
    dates: list[str],
    runs: int,
    seed: int,
) -> dict:
    """A. 随机买点 + 等长持仓, 逐笔复利。"""
    n = len(closes)
    yrs = _years(dates[first_i:])
    rnd = random.Random(seed)
    dist: list[float] = []
    for _ in range(runs):
        wealth = 1.0
        for d in durations:
            if d < 1 or d >= n - first_i:
                continue
            i = rnd.randint(first_i, n - 1 - d)
            wealth *= closes[i + d] / closes[i]
        dist.append(wealth ** (1 / yrs) - 1 if wealth > 0 else -1.0)
    return _pack(dist, strategy_cagr)


def gate_universe(bars: list[dict], inst: dict, ind: Indicators) -> list[int]:
    """B. 闸门成立的可用买入日集合(与策略闸门同定义)。"""
    out = []
    for i in range(ind.first_i, len(bars)):
        if inst["kind"] == "valuation":
            ma = ind.ma_fast[i]
            if ma is not None and ind.close[i] > ma:
                out.append(i)
        elif inst["gate"] == "price_above_slow":
            ms = ind.ma_slow[i]
            if ms is not None and ind.close[i] > ms:
                out.append(i)
        else:
            s = ind.slope[i]
            if s is not None and s > 0:
                out.append(i)
    return out


def gate_null(
    bars: list[dict],
    inst: dict,
    ind: Indicators,
    durations: list[int],
    strategy_cagr: float,
    dates: list[str],
    runs: int,
    seed: int,
) -> dict:
    """B. 闸门内随机买点 + 等长持仓。"""
    n, pool = len(bars), gate_universe(bars, inst, ind)
    yrs = _years(dates[ind.first_i :])
    rnd = random.Random(seed)
    dist: list[float] = []
    for _ in range(runs):
        wealth = 1.0
        for d in durations:
            cand = [i for i in pool if i + d < n]
            if not cand:
                continue
            i = cand[rnd.randrange(len(cand))]
            wealth *= ind.close[i + d] / ind.close[i]
        dist.append(wealth ** (1 / yrs) - 1 if wealth > 0 else -1.0)
    return _pack(dist, strategy_cagr)


def pb_forward_rank(pb_rows: list[dict], horizons: tuple[int, ...] = (12, 36)) -> dict:
    """PB 分位 vs 未来 N 月指数收益的 Spearman 秩相关(验证"越便宜未来越好"是否成立)。

    样本 = 月频 PB 与其后 N 个月的指数收盘比值; 只用有前向收益的月份。
    """
    rows = [r for r in sorted(pb_rows, key=lambda x: x["date"]) if r.get("pb") and r.get("idx")]
    if len(rows) < 36:
        return {}
    seen: list[float] = []
    pcts: list[float] = []
    for r in rows:
        seen.append(r["pb"])
        pcts.append(sum(1 for v in seen if v <= r["pb"]) / len(seen))
    out: dict = {}
    for h in horizons:
        xs, ys = [], []
        for i in range(len(rows) - h):
            xs.append(pcts[i])
            ys.append(rows[i + h]["idx"] / rows[i]["idx"] - 1)
        n = len(xs)
        if n < 24:
            continue

        def rank(v: list[float]) -> list[float]:
            order = sorted(range(len(v)), key=lambda k: v[k])
            rk = [0.0] * len(v)
            for pos, k in enumerate(order):
                rk[k] = float(pos)
            return rk

        rx, ry = rank(xs), rank(ys)
        mx, my = sum(rx) / n, sum(ry) / n
        num = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
        den = (sum((a - mx) ** 2 for a in rx) * sum((b - my) ** 2 for b in ry)) ** 0.5
        out[f"h{h}"] = round(num / den, 3) if den else 0.0
        cheap = [y for x, y in zip(xs, ys) if x <= 0.2]
        rich = [y for x, y in zip(xs, ys) if x >= 0.8]
        out[f"cheap_{h}m"] = round(sum(cheap) / len(cheap), 4) if cheap else None
        out[f"rich_{h}m"] = round(sum(rich) / len(rich), 4) if rich else None
        out[f"n_{h}m"] = n
    return out


def run_controls(
    bars: list[dict],
    inst: dict,
    ind: Indicators,
    trades: list,
    strategy_cagr: float,
    seed: int = CONTROL_SEED,
    runs: int = CONTROL_RUNS,
) -> dict:
    dates = [b["date"] for b in bars]
    durations = [t.exit_i - t.entry_i for t in trades if t.exit_i > t.entry_i]
    if not durations:
        return {}
    closes = [b["close"] for b in bars]
    return {
        "unconditional": unconditional_null(closes, durations, ind.first_i, strategy_cagr, dates, runs, seed),
        "gate": gate_null(bars, inst, ind, durations, strategy_cagr, dates, runs, seed),
        "design": {
            "runs": runs,
            "seed": seed,
            "durations": durations,
            "note": "两套零假设都保持笔数与每笔持仓天数不变, 只随机化买入日; "
            "gate 口径只在闸门成立的日子抽买点(更严格, 主口径)。",
        },
    }
