# mypy: ignore-errors
"""网格止损方案对照实验(一次性研究脚本, 不进生产路径)。

问题: 现设计"越界不加档、不强平"没有止损, 跌破下沿后满仓继续下跌时亏损无边界。
本实验在**同一批历史窗口**上对照几种止损口径, 只看风险收益结构是否真的改善:

  none      不止损(原口径)
  line{X}   收盘跌破最下档线×(1−X) 即清仓离场
  cap{X}    浮亏达本金 X 即清仓离场

窗口构造(避免前视): 定价窗=前 250 个交易日(只用窗内数据估线与仓位), 回放窗=其后
125~250 个交易日; 每 125 个交易日滚动一次, 覆盖 2018 年以来多轮风格。
标的: 2 只 ETF + 4 只个股(含北特科技这种高波动小票), 固定中性四格模板以隔离止损变量。

输出: 每个口径的均值/中位/5分位(尾部)/最差回撤/止损触发率/往返轮数。
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from base.store.calendar_repo import get_trade_days  # noqa: F401 - 保留: 供后续窗口按交易日切分
from grid import engine, sources, store

CODES = ["603009", "002415", "600519", "000001", "510300", "159915"]
N_GRID, COEF = 4, 1.0
PRICE_WIN, REPLAY_WIN, STEP = 250, 250, 125
VARIANTS = [("none", 0.0), ("line", 0.03), ("line", 0.05), ("line", 0.08), ("cap", 0.08), ("cap", 0.12), ("cap", 0.15)]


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


def main() -> None:
    result: dict[tuple[str, float], list[dict]] = {v: [] for v in VARIANTS}
    for code in CODES:
        meta, bars = load(code)
        tick = float(meta["tick"])
        f = engine.Fees.for_kind(meta["kind"])
        n = len(bars)
        for start in range(600, n - REPLAY_WIN - PRICE_WIN, STEP):
            price = bars[start : start + PRICE_WIN]
            play = bars[start + PRICE_WIN : start + PRICE_WIN + REPLAY_WIN]
            grid = engine.price_grid(price, N_GRID, COEF, tick)
            if grid["d"] <= 0:
                continue
            sized = engine.size_position(grid, 100_000.0, f)
            if not sized.get("ok"):
                continue
            for mode, pct in VARIANTS:
                res = engine.replay(play, grid, sized["qty"], 100_000.0, f, stop_mode=mode, stop_pct=pct)
                if not res.get("ok"):
                    continue
                m = res["metrics"]
                result[(mode, pct)].append(
                    {
                        "code": code,
                        "start": price[0].date,
                        "net": m["net_pct"],
                        "dd": m["maxdd_pct"],
                        "final": m["final_equity"] / 100_000.0 - 1,
                        "stop": res.get("stop_triggered", False),
                        "rt": m["round_trips"],
                    }
                )
        print(f"[{code}] done", flush=True)

    base = result[("none", 0.0)]
    print(f"\n样本数 {len(base)} (每口径相同窗口)\n")
    print(
        f"{'口径':<12}{'均值':>8}{'中位':>8}{'5分位':>9}{'最差':>8}{'均回撤':>8}{'最差回撤':>9}{'止损率':>8}{'胜率':>7}"
    )
    for mode, pct in VARIANTS:
        rs = result[(mode, pct)]
        if not rs:
            continue
        nets = sorted(r["net"] for r in rs)
        dds = [r["dd"] for r in rs]
        label = "none" if mode == "none" else f"{mode}{int(pct * 100)}%"
        print(
            f"{label:<12}{statistics.mean(nets) * 100:>7.2f}%{statistics.median(nets) * 100:>7.2f}%"
            f"{nets[max(0, int(len(nets) * 0.05))] * 100:>8.2f}%{min(nets) * 100:>7.2f}%"
            f"{statistics.mean(dds) * 100:>7.2f}%{max(dds) * 100:>8.2f}%"
            f"{sum(1 for r in rs if r['stop']) / len(rs) * 100:>7.1f}%"
            f"{sum(1 for r in rs if r['net'] > 0) / len(rs) * 100:>6.1f}%"
        )

    # 逐标的看差异(止损是否只在个别标的上有效)
    print("\n分标的 5 分位 / 最差回撤:")
    for code in CODES:
        row = []
        for mode, pct in VARIANTS:
            rs = [r for r in result[(mode, pct)] if r["code"] == code]
            if not rs:
                continue
            nets = sorted(r["net"] for r in rs)
            row.append(
                f"{'none' if mode == 'none' else mode + str(int(pct * 100))}:"
                f"{nets[max(0, int(len(nets) * 0.05))] * 100:.1f}%/{max(r['dd'] for r in rs) * 100:.1f}%"
            )
        print(f"  {code}: " + "  ".join(row))


if __name__ == "__main__":
    main()
