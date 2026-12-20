"""止损后再入场对照实验(一次性研究脚本): 止损清仓后是"永久离场"还是"重回下沿线再进场"?

现状: 跌破下沿线 5% 止损后回放即结束(资本闲置到区间末), 好处是不二次挨打,
坏处是趋势反转后完全踏空。本实验在同一批窗口上对照:
  A 止损后不再入场(线上现状)
  B 止损后, 收盘重新站回最下档线之上即按原格数重建底仓并继续跑(entry_gate 关闭)
只比"净收益 / 回撤 / 尾部", 不看单窗口运气。
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from grid import engine, sources, store

CODES = ["603009", "002415", "600519", "000001", "510300", "159915", "510500", "512100", "601398"]
PRICE_WIN, REPLAY_WIN, STEP = 250, 250, 125
CAP = 100_000.0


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


def replay_chain(play, grid, qty, fees, stop_pct=0.05):
    """A: 止损即止; B: 止损后重回下沿线再入场(可多次)。返回 (net, dd, stops, reentries)。"""
    res = engine.replay(play, grid, qty, CAP, fees, stop_mode="line", stop_pct=stop_pct)
    if not res.get("ok"):
        return None
    # A 口径
    net_a = res["metrics"]["net_pct"]
    dd_a = res["metrics"]["maxdd_pct"]
    # B 口径: 在 A 的基础上继续
    equity = CAP * (1 + net_a)
    peak = CAP
    worst_dd = dd_a
    stops = 1 if res.get("stop_triggered") else 0
    reentries = 0
    tail = res
    while tail.get("stop_triggered"):
        stop_date = tail["trades"][-1]["date"]
        rest = [b for b in play if b.date > stop_date]
        bottom = grid["lines"][0]
        start = next((i for i, b in enumerate(rest) if b.close > bottom), None)
        if start is None or len(rest) - start < 30:
            break
        sub = rest[start:]
        r2 = engine.replay(sub, grid, qty, equity, fees, entry_gate=False, stop_mode="line", stop_pct=stop_pct)
        if not r2.get("ok"):
            break
        reentries += 1
        stops += 1 if r2.get("stop_triggered") else 0
        equity *= 1 + r2["metrics"]["net_pct"]
        peak = max(peak, equity)
        worst_dd = max(worst_dd, max((peak - e["equity"]) / peak for e in r2["equity"]))
        tail = r2
    return {
        "net_a": net_a,
        "dd_a": dd_a,
        "net_b": equity / CAP - 1,
        "dd_b": worst_dd,
        "stops": stops,
        "reentries": reentries,
        "stop_a": bool(res.get("stop_triggered")),
    }


def main() -> None:
    rows = []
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
            grid = engine.price_grid(price, 4, 1.0, tick)
            sized = engine.size_position(grid, CAP, fees)
            if grid["d"] <= 0 or not sized.get("ok"):
                continue
            r = replay_chain(play, grid, sized["qty"], fees)
            if r:
                rows.append({**r, "code": code, "start": price[0].date})
        print(f"[{code}] done", flush=True)

    stopped = [r for r in rows if r["stop_a"]]
    print(f"\n总窗口 {len(rows)}, 其中触发止损 {len(stopped)} ({len(stopped) / max(1, len(rows)) * 100:.0f}%)")
    if not stopped:
        return
    a = [r["net_a"] for r in stopped]
    b = [r["net_b"] for r in stopped]
    da = [r["dd_a"] for r in stopped]
    db = [r["dd_b"] for r in stopped]
    print("\n=== 只看触发止损的窗口(A=离场不出, B=重回下沿线再进) ===")
    print(
        f"  净收益: A 均值 {statistics.mean(a) * 100:+.2f}%  中位 {statistics.median(a) * 100:+.2f}%  "
        f"5分位 {sorted(a)[int(len(a) * 0.05)] * 100:+.2f}%"
    )
    print(
        f"          B 均值 {statistics.mean(b) * 100:+.2f}%  中位 {statistics.median(b) * 100:+.2f}%  "
        f"5分位 {sorted(b)[int(len(b) * 0.05)] * 100:+.2f}%"
    )
    print(f"  回撤:   A 均值 {statistics.mean(da) * 100:.2f}%  最差 {max(da) * 100:.2f}%")
    print(f"          B 均值 {statistics.mean(db) * 100:.2f}%  最差 {max(db) * 100:.2f}%")
    better = sum(1 for x, y in zip(a, b) if y > x)
    print(f"  B 优于 A 的窗口: {better}/{len(stopped)} ({better / len(stopped) * 100:.0f}%)")
    print(f"  平均再入场次数 {statistics.mean([r['reentries'] for r in stopped]):.2f}")
    # 全场(含未触发止损的窗口)对照: B 只在止损窗口与 A 不同
    all_a = statistics.mean([r["net_a"] for r in rows])
    all_b = statistics.mean([r["net_b"] for r in rows])
    print(f"\n全窗口均值: A {all_a * 100:+.2f}% vs B {all_b * 100:+.2f}%")


if __name__ == "__main__":
    main()
