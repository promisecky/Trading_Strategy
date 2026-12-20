"""迁移 v2: 以修复后的反推检测器(污染行守卫)全量重建 TR, 覆盖 run1 的假台阶污染。

run1 教训: 旧检测器把存量"raw 冒充 hfq"污染行的大涨跌日误刻为除权台阶(001965 十例)。
v2: 现拉腾讯 hfq(干净交叉验证源, 首窗失败整只放弃) + 库内分红/送转表(run1 已刷新)
→ adjust.rebuild_tr_rows(含污染日剔除/hfq≡raw 拒作事件双守卫) → replace_kline。
hfq 不可用(科创板镜像缺 hfqday)→ 仅表内重建(fail-open, 同时抹掉假台阶)。
跳过 511880(闲钱计息口径不变)。幂等可重跑。
"""

import os
import sys
import time
from datetime import datetime, timedelta

os.environ["VALUE_NO_PREWARM"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from value import adjust, fetch, store
from value.config import IDLE_FUND_CODE, KLINE_START_YEAR


def _fresh_hfq_map(code: str) -> dict[str, float]:
    symbol = fetch._symbol(code)
    start = datetime(KLINE_START_YEAR, 1, 1)
    end = datetime.now()
    windows: list[tuple[str, str]] = []
    cur = start
    while cur <= end:
        win_end = min(cur + timedelta(days=850), end)
        windows.append((cur.strftime("%Y-%m-%d"), win_end.strftime("%Y-%m-%d")))
        cur = win_end + timedelta(days=1)
    out: dict[str, float] = {}
    for ws, we in windows:
        d = fetch._tencent_kline(symbol, ws, we, fq="hfq")
        if d is None:
            break  # 首窗即失败: 整只放弃 hfq(省限流), 仅表内重建
        for r in fetch._kline_rows(d, symbol, "hfq", ws, we):
            out[r[0]] = r[2]
        time.sleep(0.3)
    return out


counts = store.kline_row_counts()
codes = [c for c in sorted(counts) if counts[c] > 0 and c != IDLE_FUND_CODE]
t0 = time.time()
done = no_hfq = implied_total = 0
review: list[tuple] = []
for i, code in enumerate(codes):
    divs = (store.get_snapshot(code) or {}).get("dividends", [])
    rows9 = store.get_kline_rows9(code)
    if not rows9:
        continue
    hfq = _fresh_hfq_map(code) or None
    if hfq is None:
        no_hfq += 1
    rebuilt, rep = adjust.rebuild_tr_rows(rows9, divs, hfq)
    store.replace_kline(code, rebuilt)
    done += 1
    implied_total += rep["n_implied"]
    if rep["n_implied"]:
        review.append((code, rep["k"], rep["n_implied"], rep["implied_dates"]))
    if i % 25 == 0:
        print(
            f"[migrate-tr2] {i}/{len(codes)} {code} k={rep['k']} table={rep['n_table']} implied={rep['n_implied']}",
            flush=True,
        )
print(
    f"[migrate-tr2] done {done}/{len(codes)} no_hfq={no_hfq} implied_total={implied_total} {time.time() - t0:.0f}s",
    flush=True,
)
for r in review:
    print("   review(表外事件反推, 人工抽检):", r, flush=True)
