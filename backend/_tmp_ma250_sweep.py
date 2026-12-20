from __future__ import annotations

from dataclasses import replace
from datetime import date as _d
from datetime import timedelta

from _tmp_ma250_backtest import Cfg, Result, run
from _tmp_ma250_report import bars_of, bh_row, header, name_of, row, sec


def zoo() -> list[tuple[str, Cfg]]:
    Z: list[tuple[str, Cfg]] = [
        ("01  永不卖(持有到期末)", Cfg(exit_rule="never")),
        ("02  对称:回穿MA250", Cfg(exit_rule="ma_cross_up", exit_ma=250)),
        ("03  回穿MA200", Cfg(exit_rule="ma_cross_up", exit_ma=200)),
        ("04  回穿MA120", Cfg(exit_rule="ma_cross_up", exit_ma=120)),
        ("05  回穿MA60", Cfg(exit_rule="ma_cross_up", exit_ma=60)),
        ("06  回穿MA20", Cfg(exit_rule="ma_cross_up", exit_ma=20)),
        ("07  回穿MA250或MA250拐头", Cfg(exit_rule="ma_cross_up", exit_ma=250, slope_exit=True)),
        ("08  MA250拐头即卖", Cfg(exit_rule="dev", exit_ma=250, slope_exit=True)),
        ("09  偏离MA250达+0%", Cfg(exit_rule="dev", exit_ma=250, dev_k=0.0)),
        ("10  偏离MA250达+5%", Cfg(exit_rule="dev", exit_ma=250, dev_k=0.05)),
        ("11  偏离MA250达+10%", Cfg(exit_rule="dev", exit_ma=250, dev_k=0.10)),
        ("12  偏离MA120达+5%", Cfg(exit_rule="dev", exit_ma=120, dev_k=0.05)),
        ("13  止盈+5%", Cfg(exit_rule="target", target=0.05)),
        ("14  止盈+10%", Cfg(exit_rule="target", target=0.10)),
        ("15  止盈+15%", Cfg(exit_rule="target", target=0.15)),
        ("16  止盈+20%", Cfg(exit_rule="target", target=0.20)),
        ("17  止盈+30%", Cfg(exit_rule="target", target=0.30)),
        ("18  止损-5%", Cfg(exit_rule="stop", stop=0.05)),
        ("19  止损-10%", Cfg(exit_rule="stop", stop=0.10)),
        ("20  止损-15%", Cfg(exit_rule="stop", stop=0.15)),
        ("21  移动止损5%(收盘峰)", Cfg(exit_rule="trail", trail=0.05)),
        ("22  移动止损8%", Cfg(exit_rule="trail", trail=0.08)),
        ("23  移动止损10%", Cfg(exit_rule="trail", trail=0.10)),
        ("24  移动止损15%", Cfg(exit_rule="trail", trail=0.15)),
        ("25  移动止损20%", Cfg(exit_rule="trail", trail=0.20)),
        ("26  吊灯止损10%(最高价)", Cfg(exit_rule="chandelier", chandelier=0.10)),
        ("27  吊灯止损15%", Cfg(exit_rule="chandelier", chandelier=0.15)),
        ("28  时间止损20日", Cfg(exit_rule="time", max_hold=20)),
        ("29  时间止损60日", Cfg(exit_rule="time", max_hold=60)),
        ("30  时间止损120日", Cfg(exit_rule="time", max_hold=120)),
        ("31  时间止损250日", Cfg(exit_rule="time", max_hold=250)),
        ("32  组合:止盈15%+移损10%", Cfg(exit_rule="combo", target=0.15, trail=0.10)),
        ("33  组合:止盈20%+移损12%", Cfg(exit_rule="combo", target=0.20, trail=0.12)),
        ("34  组合:回穿MA250+硬止损15%", Cfg(exit_rule="ma_cross_up", exit_ma=250, hard_stop=0.15)),
        ("35  组合:回穿MA120+硬止损15%", Cfg(exit_rule="ma_cross_up", exit_ma=120, hard_stop=0.15)),
        ("36  组合:移损10%+时间250日", Cfg(exit_rule="combo", trail=0.10, max_hold=250)),
        ("37  组合:止盈20%+时间250日", Cfg(exit_rule="combo", target=0.20, max_hold=250)),
        ("【对照】镜像:上穿MA250买/跌破卖", Cfg(mirror=True, exit_rule="ma_cross_down", exit_ma=250)),
    ]
    return Z


def run_zoo(
    tag: str, base_cost: float = 0.0003, start: str | None = None, end: str | None = None
) -> list[tuple[str, dict, Result]]:
    bars = bars_of(tag)
    out = []
    for label, cfg in zoo():
        c = replace(cfg, cost=base_cost, start=start, end=end)
        r = run(tag, bars, c)
        out.append((label, r.metrics(), r))
    return out


def print_zoo(res: list[tuple[str, dict, Result]], title: str) -> None:
    sec(title)
    print(header())
    print("-" * 104)
    if res:
        print(bh_row(res[0][2]))
        print("-" * 104)
    for label, m, _ in res:
        print(row(label, m))


# ---------------------------------------------------------------- P3 稳健性
def sweep(tag: str, best: Cfg) -> None:
    bars = bars_of(tag)
    sec(f"P3 对抗性稳健性套件 — {tag} {name_of(tag)} (基准卖点: {_label_of(best)})")
    ref = run(tag, bars, best)

    print("\n[1] MA 窗口敏感性(买入信号均线, 其余参数不变) — 若 250 只是幸运峰则不可信")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for N in (20, 60, 120, 200, 220, 250, 280, 300):
        m = run(tag, bars, replace(best, ma_window=N)).metrics()
        print(row(f"MA{N}", m))

    print("\n[2] 出场均线窗口敏感性(仅对称回穿类有效)")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for M in (20, 60, 120, 200, 250, 300):
        m = run(tag, bars, replace(best, exit_rule="ma_cross_up", exit_ma=M)).metrics()
        print(row(f"回穿MA{M}", m))

    print("\n[3] 成本敏感性(单边; 0.03%=佣金+滑点基准, 0.3%=极端)")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for c in (0.0, 0.0001, 0.0003, 0.001, 0.003):
        m = run(tag, bars, replace(best, cost=c)).metrics()
        print(row(f"单边成本{c * 100:.2f}%", m))

    print("\n[4] 成交时点敏感性(信号在收盘后产生 → 实盘最早次日开盘)")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for et in ("same_close", "next_open", "next_close"):
        for xt in ("same_close", "next_open", "next_close"):
            m = run(tag, bars, replace(best, entry_timing=et, exit_timing=xt)).metrics()
            print(row(f"入{et}/出{xt}", m))
    m = run(tag, bars, replace(best, exit_timing="intraday")).metrics()
    print(row("出场改盘中挂单(intraday)", m))

    print("\n[5] 信号口径: 全收益(TR, 等价软件前复权) vs 原始价(raw, 不复权看图)")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for s in ("tr", "raw"):
        m = run(tag, bars, replace(best, signal_on=s)).metrics()
        print(row(f"signal_on={s}", m))

    print("\n[6] 入场缓冲(需跌破 MA×(1-buffer) 才买, 过滤贴线噪声)")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for bf in (0.0, 0.01, 0.02, 0.03, 0.05):
        m = run(tag, bars, replace(best, entry_buffer=bf)).metrics()
        print(row(f"buffer={bf * 100:.0f}%", m))

    print("\n[7] 空仓现金收益(货基 1.5%/年)与再入场冷却")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    for cr in (0.0, 0.015):
        for cd in (0, 20):
            m = run(tag, bars, replace(best, cash_rate=cr, reentry_cooldown=cd)).metrics()
            print(row(f"现金{cr * 100:.1f}%/冷却{cd}日", m))

    print("\n[9] 信号源交叉: 用价格指数出信号(看指数点位操作) vs 用本标全收益出信号")
    print(header())
    print(bh_row(ref))
    print("-" * 104)
    px_map = {"510720": "000151", "510880": "000015", "510300": "000300", "H00151": "000151", "H00015": "000015"}
    src = px_map.get(tag)
    if src:
        m = run(tag, bars, replace(best, signal_from=src)).metrics()
        print(row(f"信号源={src}(价格指数)", m))
    print(row("信号源=本标全收益", ref.metrics()))


def _label_of(cfg: Cfg) -> str:
    for label, c in zoo():
        if (
            c.exit_rule,
            c.exit_ma,
            c.target,
            c.stop,
            c.trail,
            c.chandelier,
            c.max_hold,
            c.dev_k,
            c.slope_exit,
            c.hard_stop,
        ) == (
            cfg.exit_rule,
            cfg.exit_ma,
            cfg.target,
            cfg.stop,
            cfg.trail,
            cfg.chandelier,
            cfg.max_hold,
            cfg.dev_k,
            cfg.slope_exit,
            cfg.hard_stop,
        ):
            return label
    return f"{cfg.exit_rule}(exit_ma={cfg.exit_ma},target={cfg.target},stop={cfg.stop},trail={cfg.trail},max_hold={cfg.max_hold})"


def walk_forward(tag: str, cfg: Cfg, segs: list[tuple[str, str, str]]) -> None:
    """子区间一致性: 每段向前多给 400 自然日做 MA250 暖机, 避免段首无信号。"""
    bars = bars_of(tag)
    print(f"\n[8] 子区间一致性(walk-forward, 每段已预留暖机): {tag}")
    print(header())
    for lab, s, e in segs:
        warm = (_d.fromisoformat(s) - timedelta(days=400)).isoformat()
        r = run(tag, bars, replace(cfg, start=warm, end=e))
        m = r.metrics()
        print(row(lab, m))
        if m:
            print(f"{'':<34}实际窗口 {m['window']} ({m['years']:.1f}年) 基准CAGR {m['bh_cagr'] * 100:+.2f}%")
