"""实验专用(非生产): 复权口径判定 + 数据质量审计(第二轮, 精确版)。

第一轮发现两个疑点, 本轮定性:
  A) 510880 在 2008-01-02/03 出现 -68.36% / +226.79% 的相邻跳变 → 是份额折算还是脏数据?
  B) qfq/bfq 比值逐日漂移 → 腾讯 qfq 疑为"减法复权"(qfq = raw - 累计未来分红),
     若成立, 直接用 qfq 的百分比收益做回测会系统性失真(早期收益被放大)。

判定方法(不依赖外部源, 纯内部一致性):
  - 减法复权特征: 同一分红周期内 Δqfq == Δraw (斜率恒为 1), 差值 D=raw-qfq 仅在
    除权日跳变, 跳变量即该次每份分红 dps;
  - 等比复权特征: 同一周期内 qfq/raw 比值恒定(斜率为常数 F≠1)。
"""

from __future__ import annotations

import json
from pathlib import Path

DIR = Path("/tmp/ma250")


def load(tag: str, fq: str) -> list[dict]:
    fn = DIR / f"{tag}_{fq}.json"
    return json.loads(fn.read_text()) if fn.exists() else []


def classify(tag: str) -> None:
    q, b, h = load(tag, "qfq"), load(tag, "bfq"), load(tag, "hfq")
    print(f"\n{'=' * 78}\n{tag}  bars bfq={len(b)} qfq={len(q)} hfq={len(h)}  {b[0]['date']} ~ {b[-1]['date']}")
    if len(q) != len(b):
        print("  [跳过] qfq/bfq 长度不一致, 无法逐日对齐")
        return

    # --- D = raw - qfq 序列: 减法复权下 D 为阶梯常数, 仅在除权日下降 dps ---
    D = [bb["close"] - qq["close"] for bb, qq in zip(b, q)]
    # 逐日检验 Δqfq == Δraw (容差 1e-4, 价格 3 位小数)
    bad_slope = []
    for i in range(1, len(b)):
        dq = q[i]["close"] - q[i - 1]["close"]
        dr = b[i]["close"] - b[i - 1]["close"]
        if abs(dq - dr) > 2e-3:
            bad_slope.append((b[i]["date"], round(dq - dr, 4), round(D[i - 1] - D[i], 4)))
    print(f"  减法复权检验: Δqfq≠Δraw 的日子 {len(bad_slope)} 处 (应为除权日; 0 处=纯等比复权)")
    for d0, diff, ddrop in bad_slope[:20]:
        print(f"    {d0}  Δqfq-Δraw={diff:+.4f}  D 下降={ddrop:+.4f}(=隐含每份分红 dps)")

    # 等比复权检验: 周期内 qfq/raw 比值是否恒定
    ratio = [qq["close"] / bb["close"] for qq, bb in zip(q, b)]
    ratio_moves = sum(1 for i in range(1, len(ratio)) if abs(ratio[i] / ratio[i - 1] - 1) > 1e-4)
    print(f"  等比复权检验: qfq/raw 比值变动日数={ratio_moves}  首={ratio[0]:.5f} 末={ratio[-1]:.5f}")
    verdict = "减法复权(additive)" if bad_slope and ratio_moves > len(bad_slope) else "等比复权(multiplicative)"
    print(f"  ==> 判定: 腾讯 qfq 为 {verdict}")

    # --- hfq 同法判定 ---
    if len(h) == len(b):
        bad_h = []
        for i in range(1, len(b)):
            dh = h[i]["close"] - h[i - 1]["close"]
            dr = b[i]["close"] - b[i - 1]["close"]
            if abs(dh - dr) > 2e-3:
                bad_h.append((b[i]["date"], dh, dr, dh / dr if dr else float("nan")))
        print(f"  hfq: Δhfq≠Δraw 日数={len(bad_h)}; 抽样斜率 Δhfq/Δraw:")
        for d0, dh, dr, sl in bad_h[:6]:
            print(f"    {d0}  Δhfq={dh:+.4f} Δraw={dr:+.4f} 斜率={sl:.5f}")

    # --- A) 异常跳变定位 ---
    print("  原始价异常跳变(|ret|>10.5%):")
    for i in range(1, len(b)):
        r = b[i]["close"] / b[i - 1]["close"] - 1
        if abs(r) > 0.105:
            lo = max(0, i - 2)
            ctx = [
                (b[j]["date"], b[j]["open"], b[j]["close"], b[j]["high"], b[j]["low"], b[j]["volume"])
                for j in range(lo, i + 2)
            ]
            print(f"    {b[i]['date']} ret={r * 100:+.2f}%  上下文(date,open,close,high,low,vol):")
            for c in ctx:
                print(f"      {c}")
            if len(q) == len(b):
                print(f"    同日 qfq close={[round(q[j]['close'], 4) for j in range(lo, i + 2)]}")
            if len(h) == len(b):
                print(f"    同日 hfq close={[round(h[j]['close'], 4) for j in range(lo, i + 2)]}")

    # --- 成交量单位与流动性(冲击成本评估) ---
    vols = [r["volume"] for r in b[-60:]]
    print(f"  近60日成交量: min={min(vols):,.0f} 中位={sorted(vols)[len(vols) // 2]:,.0f} max={max(vols):,.0f}")


for t in ["510720", "510880", "512890", "515450", "515080", "510300", "511880"]:
    classify(t)

# 指数类只有 bfq, 仅做跳变与连续性检查
print(f"\n{'=' * 78}\n指数序列检查(仅 bfq)")
for t in ["000824", "000015", "000922", "000300"]:
    b = load(t, "bfq")
    if not b:
        continue
    big = [
        (b[i]["date"], round((b[i]["close"] / b[i - 1]["close"] - 1) * 100, 2))
        for i in range(1, len(b))
        if abs(b[i]["close"] / b[i - 1]["close"] - 1) > 0.105
    ]
    zero = [r["date"] for r in b if r["volume"] <= 0]
    print(
        f"  {t}: {len(b)} 根 {b[0]['date']}~{b[-1]['date']} close {b[0]['close']:.2f}->{b[-1]['close']:.2f} | 异常跳变 {len(big)} {big[:5]} | 零量日 {len(zero)}"
    )
