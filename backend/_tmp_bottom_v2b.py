# mypy: ignore-errors
"""寻底 v2b: 优胜组合补齐决策矩阵(全期/标的/基日敏感性)。"""
from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tmp_bottom_cross import CACHE, CACHE_DIR, build_norm, detect_episodes  # noqa: E402
from _tmp_bottom_v2 import load_extra, run2, show  # noqa: E402


def series_of(extra, code, dates):
    m = {x["date"]: x["close"] for x in extra[code]}
    ser = [m.get(d) for d in dates]
    if ser[0] is None:
        return None
    b0 = ser[0]
    return [v / b0 for v in ser]


def main():
    base = json.load(open(CACHE, encoding="utf-8"))
    extra = load_extra()
    dates, eq, bond = build_norm(base, "2006-12-29")
    below = [e < b for e, b in zip(eq, bond)]
    above_run = []
    r = 0
    for b in below:
        r = 0 if b else r + 1
        above_run.append(r)
    episodes, _bl, tranches = detect_episodes(dates, eq, bond, confirm=3, gap=20)
    R = [e / b for e, b in zip(eq, bond)]
    last = dates[-1]
    win10 = f"{int(last[:4]) - 10}{last[4:]}"
    inst50 = series_of(extra, "H00016", dates)
    inst500 = series_of(extra, "H00905", dates)

    def step_entries(ep_list, eq_s, below_s, step):
        out = []
        for st, en, _tr in ep_list:
            last_px = eq_s[st]
            out.append(st)
            for k in range(st + 1, en + 1):
                if below_s[k] and eq_s[k] <= last_px * (1 - step):
                    out.append(k)
                    last_px = eq_s[k]
        return out

    print("== 决策矩阵: 加仓×标的×卖点 (近10年 / 全期) ==")
    for inst_tag, eq_s in (("300", eq), ("50", inst50), ("500", inst500)):
        for add_tag, ents in (("全跌破", tranches),
                              ("跌5%", step_entries(episodes, eq, below, 0.05)),
                              ("跌8%", step_entries(episodes, eq, below, 0.08))):
            for sell_tag, kw in (("v1卖", dict(rule="EXIT_EPISODE")),
                                 ("R1.15卖", dict(rule="R_THR", thr=1.15)),
                                 ("R1.15或区结束", dict(rule="MIX", thr=1.15, or_exit=True))):
                m10, _, _ = run2(dates, eq_s, bond, below, ents, start=win10,
                                 above_run=above_run, R=R, **kw)
                mfu, _, _ = run2(dates, eq_s, bond, below, ents, start=dates[0],
                                 above_run=above_run, R=R, **kw)
                print(f"  标的{inst_tag} 加{add_tag:<4} {sell_tag:<6} | 10y: 年化{m10['cagr']:>6.2f}% "
                      f"夏普{m10['sharpe']:>5.2f} 回撤{m10['mdd']:>6.1f}% 胜{m10['win']:>5.1f}% | "
                      f"全期: 年化{mfu['cagr']:>6.2f}% 夏普{mfu['sharpe']:>5.2f} 回撤{mfu['mdd']:>6.1f}% 胜{mfu['win']:>5.1f}%")

    print("\n== 基日敏感性 (加仓=跌5%, 标的=300/50, 卖=v1) ==")
    for bd in ("2006-12-29", "2012-12-31", "2015-12-31"):
        d2, e2, b2 = build_norm(base, bd)
        bl2 = [e < b for e, b in zip(e2, b2)]
        ar2 = []
        r = 0
        for b in bl2:
            r = 0 if b else r + 1
            ar2.append(r)
        eps2, _, _ = detect_episodes(d2, e2, b2, confirm=3, gap=20)
        ents2 = step_entries(eps2, e2, bl2, 0.05)
        i50 = series_of(extra, "H00016", d2)
        for tag, es in (("300", e2), ("50", i50)):
            m, _, _ = run2(d2, es, b2, bl2, ents2, start=win10, above_run=ar2, rule="EXIT_EPISODE")
            print(f"  基日{bd} 标的{tag}: 年化{m['cagr']:>6.2f}% 夏普{m['sharpe']:>5.2f} "
                  f"回撤{m['mdd']:>6.1f}% 往返{m['rounds']:>3} 胜{m['win']:>5.1f}%")

    print("\n== lag 敏感性 (跌5%+50+v1卖, 近10年) ==")
    ents = step_entries(episodes, eq, below, 0.05)
    for lag in (0, 1, 2):
        m, _, _ = run2(dates, inst50, bond, below, ents, start=win10, above_run=above_run,
                       rule="EXIT_EPISODE", lag=lag, R=R)
        show(f"lag={lag}", m)


if __name__ == "__main__":
    main()
