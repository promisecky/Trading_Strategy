"""一次性迁移: value_kline 复权列 腾讯仿射hfq → 乘除红利再投资 TR(2026-11-21 审计修复)。

流程: init_db(加 split_factor 列) → 逐只: 刷新分红/送转表(失败保留旧表, 送转由 hfq 反推兜底)
→ adjust.rebuild_tr_rows(旧仿射 aclose 作 hfq 交叉验证反推配股等表外事件) → replace_kline。
跳过 511880(闲钱计息口径不变, 见 fetch 头注)。幂等: 重跑时 hfq_old 已是 TR,
k≡1/implied≡0 → 收敛到同一序列。SCHEMA_VERSION 已 bump=4, 落盘缓存/状态自动失效。
"""

import os
import sys
import time

os.environ["VALUE_NO_PREWARM"] = "1"
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from base.store.database import init_db
from value import adjust, fetch, store
from value.config import IDLE_FUND_CODE

init_db()  # value_dividend.split_factor 列迁移
counts = store.kline_row_counts()
codes = [c for c in sorted(counts) if counts[c] > 0 and c != IDLE_FUND_CODE]
t0 = time.time()
done = failed_div = implied_total = 0
review: list[tuple] = []
for i, code in enumerate(codes):
    divs = fetch._fetch_dividends(code)
    if divs is None:
        failed_div += 1  # 上游失败: 旧表+hfq 反推兜底(送转/配股走 implied), 绝不清空
        divs = (store.get_snapshot(code) or {}).get("dividends", [])
    else:
        store.replace_dividends(code, divs)
    rows9 = store.get_kline_rows9(code)
    if not rows9:
        continue
    hfq_old = {r[0]: r[6] for r in rows9}  # 旧仿射序列: 仅用于反推表外事件
    rebuilt, rep = adjust.rebuild_tr_rows(rows9, divs, hfq_old)
    store.replace_kline(code, rebuilt)
    done += 1
    implied_total += rep["n_implied"]
    if rep["n_implied"]:
        review.append((code, rep["k"], rep["n_implied"], rep["implied_dates"]))
    if i % 25 == 0:
        print(
            f"[migrate-tr] {i}/{len(codes)} {code} k={rep['k']} table={rep['n_table']} implied={rep['n_implied']}",
            flush=True,
        )
    time.sleep(fetch.FETCH_SLEEP_SEC)
print(
    f"[migrate-tr] done {done}/{len(codes)} div_failed={failed_div} implied_total={implied_total} {time.time() - t0:.0f}s",
    flush=True,
)
for r in review:
    print("   review(表外事件反推, 人工抽检):", r, flush=True)
