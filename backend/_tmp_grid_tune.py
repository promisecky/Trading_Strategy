# mypy: ignore-errors
"""网格参数扫描实验(一次性研究脚本, 不进生产): 间距 / 格数 / 手数 三者谁在起决定作用。

问题:
  Q1 格数与间距哪个是独立变量? —— 本实验把它们解耦: 先按"目标格距"反推格数,
     再看收益/回撤, 而不是直接比较 4/6/8 格。
  Q2 最优间距与波动率的关系 —— 用定价窗内的 ATR%(平均真实波幅/收盘)做标尺,
     扫描 d = m×ATR%×A, m ∈ {0.4 … 2.0}。
  Q3 手数(资金占用)怎么定 —— 固定间距下扫描"买满时占总资金比例" f ∈ {35%…95%},
     看收益/回撤效率而不是只看收益。
  Q4 大盘/小票/ETF 是否同一条曲线 —— 分品种看, 避免用个别标的的运气当结论。

窗口构造(防前视): 定价窗=250 个交易日(只用窗内数据算 L/H/A/ATR), 回放窗=其后 250 日,
每 125 日滚动一次; 统一启用"跌破下沿线 5% 止损"(与线上默认一致)。

口径提醒: 网格收益 ≈ 穿线次数×每格净利 − 趋势行情里的踏空/被套; 所以本实验同时看
净收益、最大回撤、往返轮数与资金占用, 不做单指标排序。
"""

from __future__ import annotations

import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from grid import engine, sources, store

CODES = ["603009", "002415", "600519", "000001", "510300", "159915", "510500", "512100", "588000", "601398"]
MULTS = [0.4, 0.6, 0.8, 1.0, 1.2, 1.5, 2.0]
CAP_FRACS = [0.35, 0.5, 0.65, 0.8, 0.95]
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


def atr_pct(bars: list[engine.Bar]) -> float:
    """定价窗内平均真实波幅占收盘比例(不含未来数据)。"""
    vals = []
    for i, b in enumerate(bars):
        prev = bars[i - 1].close if i else b.close
        tr = max(b.high - b.low, abs(b.high - prev), abs(b.low - prev))
        if b.close > 0:
            vals.append(tr / b.close)
    return statistics.mean(vals) if vals else 0.0


def even_n(x: float) -> int:
    n = max(4, min(12, round(x)))
    return n if n % 2 == 0 else n - 1


def size_with_cap(grid: dict, capital: float, fees, cap_frac: float | None) -> dict:
    """在引擎标准仓位规则基础上, 再按"买满占总资金比例"上限封顶(用于手数扫描)。"""
    base = engine.size_position(grid, capital, fees)
    if not base.get("ok") or cap_frac is None:
        return base
    n = grid["n_grid"]
    center = grid["lines"][n // 2]
    per_round = sum(grid["lines"][: n // 2]) + center * (n // 2)
    cap_q = int(capital * cap_frac / (per_round * 100)) * 100 if per_round > 0 else 0
    q = min(base["qty"], cap_q)
    if q <= 0:
        return {"ok": False, "qty": 0}
    shares_full = q * n
    total = engine.buy_cash(center, q * (n // 2), fees) + sum(
        engine.buy_cash(p, q, fees) for p in grid["lines"][: n // 2]
    )
    stress_liq = engine.sell_cash(grid["lines"][0] * 0.95, shares_full, fees)
    return {
        "ok": True,
        "qty": q,
        "total_cost": total,
        "shares_full": shares_full,
        "stress_loss_pct": (total - stress_liq) / capital,
    }


def run(code: str, bars, starts, tick, kind) -> list[dict]:
    fees = engine.Fees.for_kind(kind)
    out = []
    for s in starts:
        price, play = bars[s : s + PRICE_WIN], bars[s + PRICE_WIN : s + PRICE_WIN + REPLAY_WIN]
        if len(price) < PRICE_WIN or len(play) < 60:
            continue
        amp = engine.price_grid(price, 4, 1.0, tick)["amplitude"]
        anchor = price[-1].close
        atr = atr_pct(price)
        if amp <= 0 or atr <= 0 or anchor <= 0:
            continue
        for m in MULTS:
            d_target = m * atr * anchor
            grid = engine.price_grid(price, even_n(amp / d_target), 1.0, tick)
            if grid["d"] <= 0:
                continue
            sized = size_with_cap(grid, CAP, fees, None)
            if not sized.get("ok"):
                continue
            res = engine.replay(play, grid, sized["qty"], CAP, fees, stop_mode="line", stop_pct=0.05)
            if not res.get("ok"):
                continue
            mm = res["metrics"]
            out.append(
                {
                    "code": code,
                    "start": price[0].date,
                    "m": m,
                    "n": grid["n_grid"],
                    "d_pct": grid["d"] / anchor,
                    "atr_pct": atr,
                    "net": mm["net_pct"],
                    "dd": mm["maxdd_pct"],
                    "rt": mm["round_trips"],
                    "stop": res.get("stop_triggered", False),
                    "exposure": (sized["shares_full"] * anchor) / CAP,
                }
            )
        # 手数扫描: 固定 m=0.8
        grid = engine.price_grid(price, even_n(amp / (0.8 * atr * anchor)), 1.0, tick)
        if grid["d"] > 0:
            for f in CAP_FRACS:
                sized = size_with_cap(grid, CAP, fees, f)
                if not sized.get("ok"):
                    continue
                res = engine.replay(play, grid, sized["qty"], CAP, fees, stop_mode="line", stop_pct=0.05)
                if not res.get("ok"):
                    continue
                mm = res["metrics"]
                out.append(
                    {
                        "code": code,
                        "start": price[0].date,
                        "cap_frac": f,
                        "n": grid["n_grid"],
                        "d_pct": grid["d"] / anchor,
                        "net": mm["net_pct"],
                        "dd": mm["maxdd_pct"],
                        "rt": mm["round_trips"],
                        "stop": res.get("stop_triggered", False),
                        "exposure": sized["total_cost"] / CAP,
                    }
                )
    return out


def show(title: str, rows: list[dict], key: str) -> None:
    print(f"\n=== {title} (样本 {len(rows)}) ===")
    keys = sorted({r[key] for r in rows}) if key != "cap_frac" else CAP_FRACS
    print(
        f"{'参数':<10}{'样本':>6}{'均值':>9}{'中位':>9}{'5分位':>9}{'均回撤':>9}{'最差回撤':>10}{'净/回撤':>9}{'往返':>7}{'止损率':>8}{'均格数':>8}{'仓位占比':>9}"
    )
    for k in keys:
        rs = [r for r in rows if r.get(key) == k]
        if not rs:
            continue
        nets = sorted(r["net"] for r in rs)
        dds = [r["dd"] for r in rs]
        mean_dd = statistics.mean(dds)
        ratio = statistics.mean(nets) / mean_dd if mean_dd > 0 else 0
        print(
            f"{k:<10}{len(rs):>6}{statistics.mean(nets) * 100:>8.2f}%{statistics.median(nets) * 100:>8.2f}%"
            f"{nets[max(0, int(len(nets) * 0.05))] * 100:>8.2f}%{mean_dd * 100:>8.2f}%{max(dds) * 100:>9.2f}%"
            f"{ratio:>9.2f}{statistics.mean([r['rt'] for r in rs]):>7.1f}"
            f"{sum(1 for r in rs if r['stop']) / len(rs) * 100:>7.1f}%"
            f"{statistics.mean([r.get('n', 0) for r in rs]):>8.1f}"
            f"{statistics.mean([r['exposure'] for r in rs]) * 100:>8.1f}%"
        )


def main() -> None:
    all_rows: list[dict] = []
    for code in CODES:
        try:
            meta, bars = load(code)
        except Exception as e:  # 单个标的数据失败不影响整体
            print(f"[{code}] load failed: {e}")
            continue
        n = len(bars)
        starts = list(range(600, n - REPLAY_WIN - PRICE_WIN, STEP))
        rows = run(code, bars, starts, float(meta["tick"]), meta["kind"])
        all_rows.extend(rows)
        print(f"[{code}] windows={len(starts)} rows={len(rows)}", flush=True)

    spacing = [r for r in all_rows if "m" in r]
    sizing = [r for r in all_rows if "cap_frac" in r]
    show("间距扫描: d = m × ATR% × 锚价", spacing, "m")
    show("手数扫描: 买满占总资金比例(m=0.8)", sizing, "cap_frac")

    print("\n=== 间距与波动匹配度(间距d ÷ ATR%; 理想区间应落在 0.8~1.2 附近) ===")
    for m in MULTS:
        rs = [r for r in spacing if r["m"] == m]
        if not rs:
            continue
        print(
            f"  m={m}: 均格数 {statistics.mean([r['n'] for r in rs]):.1f}, "
            f"实际 d/ATR% {statistics.mean([r['d_pct'] / r['atr_pct'] for r in rs]):.2f}, "
            f"均往返 {statistics.mean([r['rt'] for r in rs]):.1f} 轮"
        )

    print("\n=== 分标的: 最优 m(按净/回撤) vs 最差 ===")
    for code in CODES:
        rs = [r for r in spacing if r["code"] == code]
        if not rs:
            continue
        per = []
        for m in MULTS:
            sub = [r for r in rs if r["m"] == m]
            if sub:
                per.append(
                    (m, statistics.mean([r["net"] for r in sub]) * 100, statistics.mean([r["dd"] for r in sub]) * 100)
                )
        best = max(per, key=lambda x: x[1] / x[2] if x[2] > 0 else 0)
        worst = min(per, key=lambda x: x[1] / x[2] if x[2] > 0 else 0)
        print(
            f"  {code}: 最优 m={best[0]}(净{best[1]:.1f}%/回撤{best[2]:.1f}%)  "
            f"最差 m={worst[0]}(净{worst[1]:.1f}%/回撤{worst[2]:.1f}%)"
        )


if __name__ == "__main__":
    main()
