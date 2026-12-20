# mypy: ignore-errors
"""网格 v2 候选规则对照实验(一次性研究脚本): 保留底仓 / ATR 自适应格距 / 区间质量。

背景(上一轮 _tmp_grid_tune.py 结论): 格数与手数是平台/线性, 收益主要来自"区间是否震荡"。
本轮只测三条可落地的规则:

  V0 现状: 4 格×1.0, 跌破下沿线 5% 止损, 卖光为止
  V1 保留 1 档底仓: 卖到剩 1 格就不再卖(趋势里不完全踏空)
  V2 ATR 自适应格距: 格数 = 波幅 ÷ (1.2×平均日波幅), 夹在 4~12 格
  V3 V2 + 保留 1 档
  V4 保留 N/4 档(更保守的"永不清仓")

并统计"区间质量"(定价窗内收盘穿越锚线的次数)与回放收益的相关性 —— 用来判断
"选区间"到底比"调参数"重要多少。

窗口: 定价 250 日 / 回放 250 日 / 步长 125 日; 10 标的。
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from grid import engine, sources, store

CODES = ["603009", "002415", "600519", "000001", "510300", "159915", "510500", "512100", "588000", "601398"]
PRICE_WIN, REPLAY_WIN, STEP = 250, 250, 125
CAP = 100_000.0
ATR_MULT = 1.2


def load(code: str):
    meta = sources.ensure_loaded(code)
    rows = store.get_kline(code)
    bars = [
        engine.Bar(
            date=r["date"],
            open=r["open"],
            high=r["high"],
            low=r["low"],
            close=r["close"],
            prev_close=r["prev_close"],
            adj_factor=r["adj_factor"] or 1.0,
        )
        for r in rows
    ]
    return meta, bars


def atr_pct(bars: list[engine.Bar]) -> float:
    vals = []
    for i, b in enumerate(bars):
        prev = bars[i - 1].close if i else b.close
        tr = max(b.high - b.low, abs(b.high - prev), abs(b.low - prev))
        vals.append(tr / b.close if b.close > 0 else 0.0)
    return statistics.mean(vals) if vals else 0.0


def cross_count(bars: list[engine.Bar], level: float) -> int:
    """收盘穿越某条水平线的次数(区间"来回"强度的粗指标)。"""
    n = 0
    prev = None
    for b in bars:
        side = 1 if b.close > level else -1
        if prev is not None and side != prev:
            n += 1
        prev = side
    return n


def even_n(x: float) -> int:
    n = max(4, min(12, round(x)))
    return n if n % 2 == 0 else n - 1


def main() -> None:

    rows: list[dict] = []
    for code in CODES:
        try:
            meta, bars = load(code)
        except Exception as e:
            print(f"[{code}] load failed: {e}")
            continue
        fees = engine.Fees.for_kind(meta["kind"])
        tick = float(meta["tick"])
        n = len(bars)
        for s in range(600, n - REPLAY_WIN - PRICE_WIN, STEP):
            price, play = bars[s : s + PRICE_WIN], bars[s + PRICE_WIN : s + PRICE_WIN + REPLAY_WIN]
            if len(play) < 60:
                continue
            base_grid = engine.price_grid(price, 4, 1.0, tick)
            if base_grid["d"] <= 0:
                continue
            atr = atr_pct(price)
            anchor = price[-1].close
            n_atr = even_n(base_grid["amplitude"] / (ATR_MULT * atr * anchor)) if atr > 0 else 4
            atr_grid = engine.price_grid(price, n_atr, 1.0, tick)
            q_score = cross_count(price, anchor)
            sized = engine.size_position(base_grid, CAP, fees)
            if not sized.get("ok"):
                continue
            variants = {
                "V0": (base_grid, 0),
                "V1": (base_grid, 1),
                "V2": (atr_grid, 0),
                "V3": (atr_grid, 1),
                "V4": (base_grid, max(1, base_grid["n_grid"] // 4)),
            }
            rec = {"code": code, "start": price[0].date, "q": q_score, "n_atr": n_atr}
            ok = True
            for name, (grid, keep) in variants.items():
                if grid["d"] <= 0:
                    ok = False
                    break
                sz = engine.size_position(grid, CAP, fees)
                if not sz.get("ok"):
                    ok = False
                    break
                res = engine.replay(play, grid, sz["qty"], CAP, fees, stop_mode="line", stop_pct=0.05, keep_lots=keep)
                if not res.get("ok"):
                    ok = False
                    break
                rec[name] = res["metrics"]["net_pct"]
                rec[name + "_dd"] = res["metrics"]["maxdd_pct"]
                rec[name + "_rt"] = res["metrics"]["round_trips"]
                rec[name + "_stop"] = 1 if res.get("stop_triggered") else 0
                rec[name + "_n"] = grid["n_grid"]
            if ok:
                rows.append(rec)
        print(f"[{code}] done, rows={len(rows)}", flush=True)

    print(f"\n样本窗口 {len(rows)}")
    print(
        f"{'口径':<6}{'均值':>9}{'中位':>9}{'5分位':>9}{'均回撤':>9}{'最差回撤':>10}{'净/回撤':>9}{'往返':>7}{'止损率':>8}{'均格数':>8}"
    )
    for name in ("V0", "V1", "V2", "V3", "V4"):
        nets = sorted(r[name] for r in rows)
        dds = [r[name + "_dd"] for r in rows]
        mean_dd = statistics.mean(dds)
        print(
            f"{name:<6}{statistics.mean(nets) * 100:>8.2f}%{statistics.median(nets) * 100:>8.2f}%"
            f"{nets[int(len(nets) * 0.05)] * 100:>8.2f}%{mean_dd * 100:>8.2f}%{max(dds) * 100:>9.2f}%"
            f"{(statistics.mean(nets) / mean_dd if mean_dd else 0):>9.2f}"
            f"{statistics.mean([r[name + '_rt'] for r in rows]):>7.1f}"
            f"{sum(r[name + '_stop'] for r in rows) / len(rows) * 100:>7.1f}%"
            f"{statistics.mean([r[name + '_n'] for r in rows]):>8.1f}"
        )

    # 区间质量 vs 收益: 相关性(皮尔逊) 与 分组均值
    xs = [r["q"] for r in rows]
    ys = [r["V0"] for r in rows]
    mx, my = statistics.mean(xs), statistics.mean(ys)
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = (sum((x - mx) ** 2 for x in xs)) ** 0.5
    sy = (sum((y - my) ** 2 for y in ys)) ** 0.5
    corr = cov / (sx * sy) if sx > 0 and sy > 0 else 0.0
    print(f"\n区间质量(定价窗收盘穿越锚线次数) 与 V0 净收益相关系数: {corr:+.2f}")
    order = sorted(rows, key=lambda r: r["q"])
    k = len(order) // 3
    for label, part in (("穿越最少 1/3", order[:k]), ("中间 1/3", order[k : 2 * k]), ("穿越最多 1/3", order[2 * k :])):
        if not part:
            continue
        print(
            f"  {label}: 平均穿越 {statistics.mean([r['q'] for r in part]):.1f} 次, "
            f"V0 均值 {statistics.mean([r['V0'] for r in part]) * 100:+.2f}%, "
            f"胜率 {sum(1 for r in part if r['V0'] > 0) / len(part) * 100:.0f}%"
        )


def paired_stats() -> None:  # 单独入口: 只跑 V0 vs V1 配对比较
    rows = []
    for code in CODES:
        meta, bars = load(code)
        fees = engine.Fees.for_kind(meta["kind"])
        tick = float(meta["tick"])
        n = len(bars)
        for s in range(600, n - REPLAY_WIN - PRICE_WIN, STEP):
            price, play = bars[s : s + PRICE_WIN], bars[s + PRICE_WIN : s + PRICE_WIN + REPLAY_WIN]
            if len(play) < 60:
                continue
            grid = engine.price_grid(price, 4, 1.0, tick)
            sz = engine.size_position(grid, CAP, fees)
            if grid["d"] <= 0 or not sz.get("ok"):
                continue
            a = engine.replay(play, grid, sz["qty"], CAP, fees, stop_mode="line", stop_pct=0.05, keep_lots=0)
            b = engine.replay(play, grid, sz["qty"], CAP, fees, stop_mode="line", stop_pct=0.05, keep_lots=1)
            if a.get("ok") and b.get("ok"):
                rows.append(
                    (
                        a["metrics"]["net_pct"],
                        b["metrics"]["net_pct"],
                        a["metrics"]["maxdd_pct"],
                        b["metrics"]["maxdd_pct"],
                    )
                )
    deltas = sorted(nb - na for na, nb, _, _ in rows)
    dd_deltas = sorted(ddb - dda for _, _, dda, ddb in rows)
    better = sum(1 for d in deltas if d > 0)
    print(f"配对样本 {len(rows)}; V1 优于 V0: {better} ({better / len(rows) * 100:.0f}%)")
    print(
        f"收益差 中位 {statistics.median(deltas) * 100:+.2f}pp  "
        f"p25 {deltas[len(deltas) // 4] * 100:+.2f}pp  p75 {deltas[3 * len(deltas) // 4] * 100:+.2f}pp"
    )
    print(
        f"回撤差 中位 {statistics.median(dd_deltas) * 100:+.2f}pp  "
        f"p90 {dd_deltas[int(len(dd_deltas) * 0.9)] * 100:+.2f}pp"
    )


if __name__ == "__main__":
    paired_stats()
    main()
