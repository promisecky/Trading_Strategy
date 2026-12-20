"""价值回归策略引擎 — 纯函数, 数据注入, 无 I/O。

第一性原理设计:
- 所有基本面记录带生效日(分红=预案公告日/除权日, ROE=披露日), as-of 过滤杜绝前视;
- 指标(bias/z)仅用历史收盘价滚动计算, 含完整暖机期;
- 买卖判定与仓位军规分离为独立纯函数, 便于对抗性单测。

数据结构约定:
  dividend: {"fiscal_year": int, "dps": float, "announce_date": str, "ex_date": str}
  roe:      {"fiscal_year": int, "roe": float, "disclose_date": str}
  snapshot: {"code","name","industry","total_shares_yi" 无关—市值直接注入,
             "mcap_yi","pe_ttm","price","dividends":[...],"roes":[...]}
  quote:    {"code","close","prev_close","bias","z","pe_ttm","industry"}
"""

from __future__ import annotations

from value.config import (
    BIAS_EXIT,
    BIAS_MAIN,
    BIAS_SIDE_HI,
    BIAS_SIDE_LO,
    COOLDOWN_DAYS,  # noqa: F401  (re-export for backtest/tests)
    PE_IND_MULT,
    STOP_BASE,
    STOP_TIGHTEN,
    STOP_WIDEN,
    TP_ARM,
    TP_CAP,
    TP_TRAIL,
    Z_SIDE,
)
from value.indicators import activity_series, bias_series, z_series
from value.universe import _effective_dividends, _effective_roes, _industry_pe_medians, build_pool, check_gates


def _clip(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def dynamic_stop(act: float | None) -> float:
    """动态止损线: 基准 0.92, 缩幅阴跌放宽(抗洗盘), 放幅急跌收紧(砍出货)。"""
    a = act if act is not None else 1.0
    return STOP_BASE - STOP_WIDEN * _clip(1 - a, 0, 1) + STOP_TIGHTEN * _clip(a - 1.5, 0, 1)


# ---------------------------------------------------------------- 指标


def sell_signals(positions: dict[str, dict], quotes_by_code: dict[str, dict]) -> list[dict]:
    """持仓每日收盘检查, 按 ①动态止损→②移动止盈→③bias 优先级触发其一。

    移动止盈状态(armed/max_close)存于 positions 条目, 随日滚动更新(调用方持有同一 dict)。
    返回 [{code, rule, reason}]。"""
    out = []
    for code, pos in positions.items():
        q = quotes_by_code.get(code)
        cost = pos.get("cost")
        if q is None or not cost:
            continue
        close = q["close"]
        # ① 动态止损: 缩幅阴跌放宽(抗洗盘), 放幅急跌收紧(砍出货)
        s = dynamic_stop(q.get("act"))
        if close <= cost * s:
            out.append(
                {
                    "code": code,
                    "rule": 1,
                    "reason": f"①动态止损: 收盘{close:.2f} ≤ 成本{cost:.2f}×{s:.3f}(水位{q.get('act') or 1.0:.2f})",
                }
            )
            continue
        # ② 移动止盈: +8% 激活 → 自最高收盘回落4% 或 +30% 封顶
        armed = bool(pos.get("armed"))
        max_close = pos.get("max_close") or 0.0
        if not armed and close >= cost * TP_ARM:
            armed, max_close = True, close
        if armed:
            max_close = max(max_close, close)
            if close <= max_close * TP_TRAIL or close >= cost * TP_CAP:
                out.append({"code": code, "rule": 2, "reason": f"②移动止盈: 最高{max_close:.2f} 回落≥4%或触+30%封顶"})
                pos["armed"], pos["max_close"] = armed, max_close
                continue
        pos["armed"], pos["max_close"] = armed, max_close
        # ③ 情绪修复离场
        if q.get("bias") is not None and q["bias"] >= BIAS_EXIT:
            out.append({"code": code, "rule": 3, "reason": f"③情绪修复: bias {q['bias']:.3f} ≥ {BIAS_EXIT}"})
    return out


def buy_signals(
    pool_quotes: list[dict],
    free_slots: int,
    cooldown_codes: set[str],
) -> list[dict]:
    """买入候选: 主信号优先于侧门; 同类永远 bias 最小优先; 满仓/冷却忽略。

    偏离程度相同时按代码升序确定优先级，避免集合遍历顺序影响有限槽位的分配。
    返回 [{code, kind, bias, reason}], 长度 ≤ free_slots。
    """
    if free_slots <= 0:
        return []
    medians = _industry_pe_medians(pool_quotes)

    def eligible(q: dict) -> bool:
        return q["code"] not in cooldown_codes and q.get("bias") is not None

    def pe_gate_ok(q: dict) -> bool:
        ind = q.get("industry") or ""
        med = medians.get(ind)
        if med is None:
            return True  # 行业不足 3 只跳过该闸
        pe = q.get("pe_ttm")
        return pe is not None and pe < med * PE_IND_MULT

    mains = [
        q
        for q in pool_quotes
        if eligible(q) and q["bias"] <= BIAS_MAIN and q["close"] > q["prev_close"] and pe_gate_ok(q)
    ]
    mains.sort(key=lambda q: (q["bias"], q["code"]))
    picks = [
        {
            "code": q["code"],
            "kind": "main",
            "bias": q["bias"],
            "reason": f"主信号: bias {q['bias']:.3f} ≤ {BIAS_MAIN} 且企稳",
        }
        for q in mains[:free_slots]
    ]

    # 侧门: 仅当主信号不够(无主候选)且有空槽
    if not picks:
        sides = [
            q
            for q in pool_quotes
            if eligible(q)
            and BIAS_SIDE_LO < q["bias"] <= BIAS_SIDE_HI
            and q.get("z") is not None
            and q["z"] <= Z_SIDE
            and q["close"] > q["prev_close"]
        ]
        sides.sort(key=lambda q: (q["bias"], q["code"]))
        picks = [
            {
                "code": q["code"],
                "kind": "side",
                "bias": q["bias"],
                "reason": f"侧门: bias {q['bias']:.3f} + z {q['z']:.2f}",
            }
            for q in sides[:free_slots]
        ]
    return picks


def is_pool_rebuild_day(dates: list[str], idx: int) -> bool:
    """季度首日: 1/4/7/10 月的第一个交易日。"""
    month = int(dates[idx][5:7])
    if month not in (1, 4, 7, 10):
        return False
    return idx == 0 or int(dates[idx - 1][5:7]) != month


def cooldown_active(cooldown_until_idx: dict[str, int], code: str, idx: int) -> bool:
    """冷却期内(idx ≤ 止损日+60 个交易日)该股信号一律忽略。"""
    return idx <= cooldown_until_idx.get(code, -1)


__all__ = [
    "_effective_dividends",
    "_effective_roes",
    "activity_series",
    "bias_series",
    "build_pool",
    "buy_signals",
    "check_gates",
    "cooldown_active",
    "dynamic_stop",
    "is_pool_rebuild_day",
    "sell_signals",
    "z_series",
]
