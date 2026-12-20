from __future__ import annotations

from grid import config
from grid.conditions import trend_check
from grid.pricing import Bar, Fees, price_grid, size_position
from grid.simulation import replay


def segment_verdict(m: dict) -> dict:
    """段内判据(选模板段与三个验证段共用)。"""
    fails: list[str] = []
    if m["net_pct"] < config.SEG_NET_MIN:
        fails.append(f"扣费净收益 {m['net_pct'] * 100:.2f}% < 0.1%")
    if m["excess_pct"] < config.SEG_EXCESS_MIN:
        fails.append(f"超额 {m['excess_pct'] * 100:.2f}% < 0.1%")
    if m["maxdd_pct"] > config.SEG_MAXDD_MAX:
        fails.append(f"最大回撤 {m['maxdd_pct'] * 100:.2f}% > 8%")
    if m["round_trips"] < config.SEG_MIN_ROUND_TRIPS:
        fails.append(f"完整往返 {m['round_trips']} 轮 < 2 轮")
    if m["tradable_ratio"] < config.SEG_TRADABLE_RATIO_MIN:
        fails.append(f"可交易日占比 {m['tradable_ratio'] * 100:.0f}% < 70%")
    if m["ambiguous_ratio"] > config.SEG_AMBIGUOUS_MAX:
        fails.append(f"双向穿线不明 {m['ambiguous_days']} 天 > 可交易日×25%")
    return {"ok": not fails, "fails": fails}


# ---------------------------------------------------------------- 稳健筛选


def _quarters(bars: list[Bar]) -> tuple[list[Bar], list[Bar], list[Bar]]:
    """前 25% 估线 / 次 25% 选模板 / 后 50% 验证。"""
    n = len(bars)
    i1 = max(1, int(n * config.SEG_EST_RATIO))
    i2 = max(i1 + 1, int(n * (config.SEG_EST_RATIO + config.SEG_PICK_RATIO)))
    return bars[:i1], bars[i1:i2], bars[i2:]


def _segment_eval(
    bars: list[Bar],
    grid: dict,
    capital: float,
    fees: Fees,
    trading_days: list[str] | None = None,
    gap_thr: float = config.GAP_STOCK,
    stop_mode: str = "none",
    stop_pct: float = 0.0,
    keep_lots: int = 0,
) -> dict:
    """单段演练: 段内用冻结的线与仓位独立起账(止损口径与最终回放一致)。"""
    sized = size_position(grid, capital, fees)
    if not sized.get("ok"):
        return {"ok": False, "reason": sized.get("reason", "仓位不成立"), "sizing": sized}
    res = replay(
        bars,
        grid,
        sized["qty"],
        capital,
        fees,
        trading_days=trading_days,
        gap_thr=gap_thr,
        stop_mode=stop_mode,
        stop_pct=stop_pct,
        keep_lots=keep_lots,
    )
    fails: list[str] = [] if res.get("ok") else [str(res.get("reason") or "未能回放")]
    if not fails:
        fails = [str(x) for x in segment_verdict(res["metrics"])["fails"]]
    if res.get("failures"):  # 资金不足/库存不足: 直接判不合格
        fails = [*fails, *[str(x) for x in res["failures"]]]
    return {
        "ok": bool(res.get("ok")) and not fails,
        "reason": "; ".join(fails),
        "sizing": sized,
        "metrics": res.get("metrics"),
        "trades": len(res.get("trades") or []),
        "stopped": res.get("stopped", False),
        "grid": grid,
        "fails": fails,
    }


def robust_screen(
    bars: list[Bar],
    capital: float,
    fees: Fees,
    tick: float,
    gap_thr: float = config.GAP_STOCK,
    stop_mode: str = "none",
    stop_pct: float = 0.0,
    keep_lots: int = 0,
) -> dict:
    """稳健筛选: 前 25% 估线 → 次 25% 选模板 → 后 50% 三段独立验证。

    - 六种组合 (4/6/8 格 × 0.8/1.1) 全部在"选模板段"内模拟;
    - 合格者优先取回撤最小, 平手取扣费超额较高;
    - 验证段全部通过才算稳健; 任一失败即整体失败(不挑最好看的一段)。
    """
    est, pick, rest = _quarters(bars)
    candidates: list[dict] = []
    trend_fail: str | None = None
    for n_grid, coef in config.TEMPLATES_SIX:
        grid = price_grid(est, n_grid, coef, tick)
        trend = trend_check(est, grid)
        if not trend["ok"]:
            candidates.append(
                {
                    "n_grid": n_grid,
                    "width_coef": coef,
                    "ok": False,
                    "reason": f"估线段趋势排除: {trend['reason']}",
                    "trend": trend,
                }
            )
            trend_fail = trend_fail or f"估线段趋势排除({trend['reason']})"
            continue
        cell = _segment_eval(
            pick, grid, capital, fees, gap_thr=gap_thr, stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots
        )
        candidates.append(
            {
                "n_grid": n_grid,
                "width_coef": coef,
                "ok": cell["ok"],
                "reason": cell["reason"],
                "trend": trend,
                "d": grid["d"],
                "qty": cell["sizing"].get("qty", 0),
                "metrics": cell.get("metrics"),
            }
        )
    passed = [c for c in candidates if c["ok"]]
    if not passed:
        return {"status": "fail", "reason": "六种组合在选模板段均未通过", "candidates": candidates, "trend": trend_fail}
    passed.sort(key=lambda c: (c["metrics"]["maxdd_pct"], -c["metrics"]["excess_pct"]))
    chosen = passed[0]
    n_grid, coef = chosen["n_grid"], chosen["width_coef"]

    segs: list[dict] = []
    idx = len(est) + len(pick)
    part = max(1, len(rest) // config.SEG_VALIDATE_PARTS)
    bounds = []
    for k in range(config.SEG_VALIDATE_PARTS):
        s = k * part
        e = len(rest) if k == config.SEG_VALIDATE_PARTS - 1 else (k + 1) * part
        bounds.append((s, e))
    for k, (s, e) in enumerate(bounds):
        seg_bars = rest[s:e]
        hist = bars[: idx + s]
        if not seg_bars or not hist:
            segs.append({"index": k + 1, "ok": False, "reason": "区间为空"})
            continue
        grid = price_grid(hist, n_grid, coef, tick)
        trend = trend_check(hist, grid)
        if not trend["ok"]:
            segs.append(
                {
                    "index": k + 1,
                    "ok": False,
                    "reason": f"趋势排除: {trend['reason']}",
                    "first": seg_bars[0].date,
                    "last": seg_bars[-1].date,
                    "trend": trend,
                    "lines": grid["lines"],
                    "d": grid["d"],
                    "qty": 0,
                }
            )
            continue
        cell = _segment_eval(
            seg_bars, grid, capital, fees, gap_thr=gap_thr, stop_mode=stop_mode, stop_pct=stop_pct, keep_lots=keep_lots
        )
        segs.append(
            {
                "index": k + 1,
                "ok": cell["ok"],
                "reason": cell["reason"],
                "first": seg_bars[0].date,
                "last": seg_bars[-1].date,
                "lines": grid["lines"],
                "d": grid["d"],
                "qty": cell["sizing"].get("qty", 0),
                "metrics": cell.get("metrics"),
                "trend": trend,
            }
        )
    all_ok = all(s.get("ok") for s in segs) and len(segs) == config.SEG_VALIDATE_PARTS
    return {
        "status": "pass" if all_ok else "fail",
        "reason": ""
        if all_ok
        else "; ".join(f"验证段{s['index']}: {s.get('reason', '')}" for s in segs if not s.get("ok")),
        "candidates": candidates,
        "chosen": {"n_grid": n_grid, "width_coef": coef},
        "segments": segs,
        "pick_metrics": chosen.get("metrics"),
        "trend": trend_fail,
    }


# ---------------------------------------------------------------- 计划编排
