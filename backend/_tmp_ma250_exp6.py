"""实验专用(非生产): 第六轮 — 专答"破250日/125日线买入 + 涨10%卖出"的回撤画像。

回撤不只有一个数字, 这里拆成 5 个口径:
  1) 净值最大回撤 MDD(策略整体权益曲线峰谷);
  2) 最长回撤持续期(峰值 → 恢复前高所需的自然日/交易日);
  3) 单笔持仓期间最深浮亏(账户不实现但账面承受的痛);
  4) 最长锁定(单笔从入场到出场的自然年数);
  5) Calmar(年化/|MDD|), 与买入持有同口径对比。
另给三个时间窗口(全历史 / 2008起 / 近4年)以暴露"回撤主要来自哪一段"。

用法: cd backend && ../.venv/bin/python _tmp_ma250_exp6.py > /tmp/ma250/report6.txt
"""

from __future__ import annotations

from dataclasses import replace
from datetime import date as _d
from datetime import timedelta

from _tmp_ma250_backtest import Cfg, Result, load_canon, run
from _tmp_ma250_exp import bh_metrics, name_of, sec

CANON = load_canon()
INSTR = ["510720", "H00151", "510880", "H00015", "H00922", "H00300"]
WINDOWS = [("全历史", None), ("2008起", "2008-01-01"), ("近4年", "2022-01-01")]


def bars_of(t: str) -> list[dict]:
    return CANON[t]["bars"]


def warm_start(start: str | None) -> str | None:
    """预留 MA 暖机: 起点前推 550 自然日(>MA250 所需 250 交易日)。"""
    if not start:
        return None
    return (_d.fromisoformat(start) - timedelta(days=550)).isoformat()


def dd_profile(r: Result) -> dict:
    """净值曲线的回撤细节: 最大回撤 + 最长回撤期(峰→恢复)。"""
    eq, dates = r.equity, r.dates
    if len(eq) < 2:
        return {
            "mdd": 0.0,
            "mdd_peak": "",
            "mdd_trough": "",
            "mdd_recover": "",
            "longest_dd_days": 0,
            "underwater_pct": 0.0,
            "cur_dd_days": 0,
        }
    peak, peak_i, mdd, mdd_pi, mdd_ti = eq[0], 0, 0.0, 0, 0
    for i, v in enumerate(eq):
        if v > peak:
            peak, peak_i = v, i
        dd = v / peak - 1
        if dd < mdd:
            mdd, mdd_pi, mdd_ti = dd, peak_i, i
    # 最长水下期(从任一峰值到重新突破该峰值)
    longest, cur_peak, cur_start = 0, eq[0], 0
    recover_i = None
    for i, v in enumerate(eq):
        if v >= cur_peak:
            longest = max(longest, i - cur_start)
            cur_peak, cur_start = v, i
        cur_peak = max(cur_peak, v)
    longest = max(longest, len(eq) - cur_start)  # 末尾仍未恢复
    recover_i = None
    if mdd_ti < len(eq) - 1:
        recover_i = next((j for j in range(mdd_ti, len(eq)) if eq[j] >= eq[mdd_pi]), None)
    run_max, under_n = eq[0], 0
    for v in eq:  # 水下天数占比(运行最大值, O(n))
        run_max = max(run_max, v)
        if v < run_max:
            under_n += 1
    under = under_n / len(eq)
    return {
        "mdd": mdd,
        "mdd_peak": dates[mdd_pi],
        "mdd_trough": dates[mdd_ti],
        "mdd_recover": dates[recover_i] if recover_i else "未恢复",
        "mdd_span_days": (_d.fromisoformat(dates[recover_i]) - _d.fromisoformat(dates[mdd_pi])).days
        if recover_i
        else (_d.fromisoformat(dates[-1]) - _d.fromisoformat(dates[mdd_pi])).days,
        "longest_dd_days": longest,
        "underwater_pct": under,
    }


def one(tag: str, cfg: Cfg, start: str | None) -> tuple[dict, dict, dict]:
    bars = bars_of(tag)
    r = run(tag, bars, replace(cfg, cost=0.0003, start=warm_start(start)))
    return r.metrics(), bh_metrics(r), dd_profile(r)


def main() -> None:
    print("=" * 118)
    print("「破 MA250 / MA125 买入 + 上涨 10% 卖出」回撤画像 (单边成本 0.03%, T+1 开盘成交, 全收益口径)")
    print("=" * 118)

    for ma in (250, 125):
        for hs_lab, hs in [("无硬止损", None), ("+硬止损-20%", 0.20)]:
            sec(f"◆ 买入信号 MA{ma} 跌破 | 卖点 止盈+10% {hs_lab}")
            for wlab, wstart in WINDOWS:
                print(f"\n  ── 窗口: {wlab} ──")
                print(
                    f"  {'标的':<26}{'笔数':>5}{'胜率':>6}{'总收益':>10}{'年化':>9}{'MDD':>9}"
                    f"{'Calmar':>8}{'Sharpe':>8}{'暴露':>6}{'最长水下':>10}{'单笔最深浮亏':>13}{'最长锁定':>10}"
                )
                for tag in INSTR:
                    m, bm, dp = one(tag, Cfg(exit_rule="target", target=0.10, hard_stop=hs, ma_window=ma), wstart)
                    if not m or not m["n_trades"]:
                        print(f"  {tag + ' ' + name_of(tag)[:12]:<26}{'(无交易/数据不足)':>20}")
                        continue
                    print(
                        f"  {tag + ' ' + name_of(tag)[:12]:<26}{m['n_trades']:>5}{m['win_rate'] * 100:>5.0f}%"
                        f"{m['total_ret'] * 100:>+9.1f}%{m['cagr'] * 100:>+8.2f}%{m['mdd'] * 100:>8.1f}%"
                        f"{m['calmar']:>8.3f}{m['sharpe']:>8.2f}{m['exposure'] * 100:>5.0f}%"
                        f"{dp['longest_dd_days'] / 243:>8.1f}年{m['worst_trough'] * 100:>+12.1f}%"
                        f"{m['max_lock_years']:>8.1f}年"
                    )
                    print(
                        f"  {'   └ 买入持有对照':<26}{'':>5}{'':>6}{bm['total_ret'] * 100:>+9.1f}%"
                        f"{bm['cagr'] * 100:>+8.2f}%{bm['mdd'] * 100:>8.1f}%{bm['calmar']:>8.3f}"
                        f"{bm['sharpe']:>8.2f}{100:>5.0f}%"
                    )
                # 回撤区间明细
                print("  回撤区间明细(策略净值):")
                for tag in INSTR:
                    m, bm, dp = one(tag, Cfg(exit_rule="target", target=0.10, hard_stop=hs, ma_window=ma), wstart)
                    if not m or not m["n_trades"]:
                        continue
                    print(
                        f"    {tag:<8} MDD {dp['mdd'] * 100:6.1f}%  峰 {dp['mdd_peak']} → 谷 {dp['mdd_trough']} → "
                        f"恢复 {dp['mdd_recover']}  历时 {dp['mdd_span_days'] / 365.25:.1f}年  "
                        f"水下时间占比 {dp['underwater_pct'] * 100:.0f}%"
                    )

    sec("◆ 止盈档位 × MA 窗口 的回撤/收益权衡 (H00151, 全历史, 无硬止损)")
    print(
        f"  {'MA':>5}{'止盈档':>8}{'笔数':>6}{'胜率':>6}{'年化':>9}{'MDD':>9}{'Calmar':>8}{'Sharpe':>8}"
        f"{'最长水下':>10}{'单笔最深浮亏':>13}{'最长锁定':>10}{'暴露':>6}"
    )
    for ma in (125, 250):
        for tg in (0.05, 0.08, 0.10, 0.12, 0.15, 0.20):
            m, bm, dp = one("H00151", Cfg(exit_rule="target", target=tg, ma_window=ma), None)
            if not m:
                continue
            print(
                f"  {ma:>5}{tg * 100:>7.0f}%{m['n_trades']:>6}{m['win_rate'] * 100:>5.0f}%"
                f"{m['cagr'] * 100:>+8.2f}%{m['mdd'] * 100:>8.1f}%{m['calmar']:>8.3f}{m['sharpe']:>8.2f}"
                f"{dp['longest_dd_days'] / 243:>8.1f}年{m['worst_trough'] * 100:>+12.1f}%"
                f"{m['max_lock_years']:>8.1f}年{m['exposure'] * 100:>5.0f}%"
            )
    m, bm, dp = one("H00151", Cfg(exit_rule="never"), None)
    print(
        f"  {'买持':>5}{'—':>8}{0:>6}{'—':>6}{bm['cagr'] * 100:>+8.2f}%{bm['mdd'] * 100:>8.1f}%"
        f"{bm['calmar']:>8.3f}{bm['sharpe']:>8.2f}"
    )

    sec("◆ 510720 实盘标的逐笔(破MA250 + 止盈10%) — 全部可展示的交易明细")
    for ma in (250, 125):
        r = run("510720", bars_of("510720"), Cfg(exit_rule="target", target=0.10, ma_window=ma, cost=0.0003))
        m = r.metrics()
        if not m:
            print(f"\n  MA{ma}: 数据不足(MA{ma} 暖机后无信号窗口)")
            continue
        print(
            f"\n  MA{ma} + 止盈10%: {m['n_trades']}笔 胜率{m['win_rate'] * 100:.0f}% "
            f"总收益{m['total_ret'] * 100:+.1f}% 年化{m['cagr'] * 100:+.2f}% MDD{m['mdd'] * 100:.1f}% "
            f"Sharpe{m['sharpe']:.2f} 窗口{m['window']}"
        )
        for t in r.trades:
            print(
                f"    信号{r.bars[t.entry_i - 1]['date'] if t.entry_i > 0 else '-'} 入场{t.entry_date} "
                f"px={t.entry_raw:.3f}(复权{t.entry_px:.4f}) → 出场{t.exit_date} px={t.exit_raw:.3f} "
                f"收益{t.gross * 100:+.2f}% 持仓{t.days}d 期间峰值{(t.peak_close / t.entry_px - 1) * 100:+.1f}% "
                f"谷值{(t.trough_close / t.entry_px - 1) * 100:+.1f}% [{t.reason}]"
            )


if __name__ == "__main__":
    main()
