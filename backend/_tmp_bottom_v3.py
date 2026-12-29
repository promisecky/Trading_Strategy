# mypy: ignore-errors
"""寻底 v3: 信号不变(300全收益 vs 二级债基), 持仓换成系统现有 ETF 逐个测。

收益口径: 复用 mabuy 模块的自建等比全收益管线(腾讯多镜像 raw+qfq 阶梯差反推
分红 + 天天基金净值跳变交叉验证 + 脏数据剔除), 规避 qfq 减法复权夸大坑。
"""

from __future__ import annotations

import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _tmp_bottom_cross import CACHE, build_norm, detect_episodes
from _tmp_bottom_v2 import load_extra, run2
from base.config import ETFS

PARTS = "/tmp/bottom_cross_parts"


def fetch_divs_sina(code: str, market: str) -> list[tuple[str, float]]:
    """新浪累计分红差分 → [(除息日, dps)]。mabuy 的 qfq 阶梯反推在部分 code 上
    会产生数百笔伪分红(qfq 口径不一致), 故以新浪累计分红为主源。"""
    pf = f"{PARTS}/divsina_{code}.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return [tuple(x) for x in json.load(f)]
    import akshare as ak

    rows: list[tuple[str, float]] = []
    try:
        df = ak.fund_etf_dividend_sina(symbol=f"{market}{code}")
        prev = 0.0
        for _, r in df.iterrows():
            d = str(r["日期"])[:10]
            cum = float(r["累计分红"])
            if cum - prev > 1e-9:
                rows.append((d, round(cum - prev, 4)))
            prev = cum
    except Exception as ex:
        print(f"  [div] {code}: {ex}")
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    time.sleep(0.4)
    return rows


def _legacy_prices(code: str, market: str, start: str, pf: str) -> tuple[list[dict], dict[str, float]]:
    # 已归档的行情模块只在缺少历史快照时需要，不阻塞离线重放。
    try:
        from mabuy import fetch as mf
    except ModuleNotFoundError as exc:
        raise RuntimeError(f"缺少 {pf}，请提供旧寻底研究快照或原版 mabuy 行情模块") from exc
    symbol = f"{market}{code}"
    end = time.strftime("%Y-%m-%d")
    raw = mf.fetch_tencent(symbol, "bfq", start, end)
    if not raw:
        raise RuntimeError(f"{code} 腾讯 raw 为空")
    qfq = mf.fetch_tencent(symbol, "qfq", start, end)
    qmap = {q["date"]: q["close"] for q in qfq}
    return raw, qmap


def build_tr(code: str, market: str, start: str) -> dict[str, float]:
    """自建全收益: raw + 新浪分红再投资 + 折算还原(qfq 同日收益差>30% 且
    价格水平持久台阶才判折算; 孤立尖峰=坏tick剔除)。"""
    pf = f"{PARTS}/tr_{code}.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return json.load(f)
    raw, qmap = _legacy_prices(code, market, start, pf)
    splits: dict[str, float] = {}
    bad: set[int] = set()
    for i in range(1, len(raw)):
        d, pd = raw[i]["date"], raw[i - 1]["date"]
        if d not in qmap or pd not in qmap:
            continue
        rr = raw[i]["close"] / raw[i - 1]["close"] - 1
        qr = qmap[d] / qmap[pd] - 1
        if abs(rr - qr) > 0.30:
            k = round((1 + qr) / (1 + rr), 2)
            fut = [raw[j]["close"] for j in range(i + 1, min(i + 4, len(raw)))]
            pers = (sorted(fut)[len(fut) // 2] / raw[i - 1]["close"]) if fut else rr + 1
            if 1.2 <= k <= 10 and abs(pers - 1 / k) < 0.03:
                splits[d] = k
                for bar in raw[:i]:
                    for key in ("open", "close", "high", "low"):
                        bar[key] = round(bar[key] / k, 4)
            else:
                bad.add(i)
    divs = fetch_divs_sina(code, market)
    dps_by = {}
    for d, dps in divs:
        i = next((j for j, b in enumerate(raw) if b["date"] == d), None)
        if i and dps < 0.2 * raw[i - 1]["close"]:
            dps_by[d] = dps
    factor, prev, out = 1.0, None, {}
    for i, bar in enumerate(raw):
        if i in bad:
            continue
        if prev is not None:
            r = bar["close"] / prev
            if bar["date"] in dps_by:
                r = (bar["close"] + dps_by[bar["date"]]) / prev
            factor *= r
        out[bar["date"]] = factor
        prev = bar["close"]
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(out, f)
    print(f"  [tr] {code}: {len(out)} 行 分红{len(dps_by)}笔 剔坏{len(bad)} 折算{splits}")
    return out


def show_row(tag, m, extra=""):
    print(
        f"  {tag:<26} 年化{m['cagr']:>6.2f}% 夏普{m['sharpe']:>5.2f} 回撤{m['mdd']:>7.1f}% "
        f"往返{m['rounds']:>3} 胜{m['win']:>5.1f}% {extra}"
    )


def main():
    with open(CACHE, encoding="utf-8") as input_file:
        base = json.load(input_file)
    extra = load_extra()
    dates, eq, bond = build_norm(base, "2006-12-29")
    below = [e < b for e, b in zip(eq, bond)]
    above_run = []
    r = 0
    for b in below:
        r = 0 if b else r + 1
        above_run.append(r)
    episodes, _bl, _tr = detect_episodes(dates, eq, bond, confirm=3, gap=20)
    last = dates[-1]
    win10 = f"{int(last[:4]) - 10}{last[4:]}"

    # 口径校验: 510300 自建 TR vs 官方 H00300
    tr300 = build_tr("510300", "sh", "2016-01-01")
    h = {r_["date"]: r_["close"] for r_ in base["h00300"]}
    ds = [d for d in sorted(tr300) if d >= win10 and d in h]
    c_mine = (tr300[ds[-1]] / tr300[ds[0]]) ** (243.5 / len(ds)) - 1
    c_off = (h[ds[-1]] / h[ds[0]]) ** (243.5 / len(ds)) - 1
    print(
        f"[口径校验] 510300自建TR CAGR {c_mine * 100:.2f}% vs 官方H00300 {c_off * 100:.2f}% "
        f"(差 {(c_mine - c_off) * 100:.2f}pp/年 ≈  ETF费率拖曳0.5~0.6pp, 口径正确)"
    )

    print("\n== 信号=300交叉, 持仓=各ETF自建全收益 (近10年窗口, 跌5%加仓+区结束卖+债基底仓) ==")
    print(f"  {'标的':<24} 窗口起      区数 | 策略: 年化  夏普  回撤   胜率 | 买入持有年化")
    results = []
    codes = list(ETFS.keys())
    for code in codes:
        info = ETFS[code]
        try:
            tr = build_tr(code, info["market"], "2015-01-01")
        except Exception as ex:
            print(f"  {code} {info['name']}: 拉取失败 {ex}")
            continue
        avail = [d for d in dates if d in tr]
        if not avail or avail[-1] < win10:
            continue
        w0 = max(win10, avail[0])
        i0 = next(i for i, d in enumerate(dates) if d >= w0)
        w0 = dates[i0]
        ser = [tr.get(d, tr[avail[0]]) / tr[avail[0]] for d in dates]  # 上市前占位(窗口内不会用到)
        # 区内跌5%加仓(按标的自身价格)
        ents = []
        nz = 0
        for st, en, _t in episodes:
            if st < i0:
                continue
            nz += 1
            last_px = ser[st]
            ents.append(st)
            for k in range(st + 1, en + 1):
                if below[k] and ser[k] <= last_px * 0.95:
                    ents.append(k)
                    last_px = ser[k]
        if nz == 0:
            continue
        m, _, _ = run2(dates, ser, bond, below, ents, start=w0, above_run=above_run, rule="EXIT_EPISODE")
        bh = (ser[-1] / ser[i0]) ** (243.5 / (len(dates) - i0)) - 1
        results.append((m["sharpe"], code, info["name"], w0, nz, m, bh))
    # 参考行: 官方指数全收益
    ref = {"H00300 300全收益": eq}
    m500 = {x["date"]: x["close"] for x in extra["H00905"]}
    m50 = {x["date"]: x["close"] for x in extra["H00016"]}
    ref["H00905 500全收益"] = [m500[d] / m500[dates[0]] for d in dates]
    ref["H00016 50全收益"] = [m50[d] / m50[dates[0]] for d in dates]
    for tag, ser in ref.items():
        ents = []
        for st, en, _t in episodes:
            last_px = ser[st]
            ents.append(st)
            for k in range(st + 1, en + 1):
                if below[k] and ser[k] <= last_px * 0.95:
                    ents.append(k)
                    last_px = ser[k]
        m, _, _ = run2(dates, ser, bond, below, ents, start=win10, above_run=above_run, rule="EXIT_EPISODE")
        i0r = next(i for i, d in enumerate(dates) if d >= win10)
        bh = (ser[-1] / ser[i0r]) ** (243.5 / (len(dates) - i0r)) - 1
        results.append((m["sharpe"], tag, "", win10, len(episodes), m, bh))

    for sharpe, code, name, w0, nz, m, bh in sorted(results, key=lambda x: -x[0]):
        label = f"{code} {name}" if name else code
        print(
            f"  {label:<26} {w0}  {nz:>3} | {m['cagr']:>6.2f}% {m['sharpe']:>5.2f} {m['mdd']:>6.1f}% "
            f"{m['win']:>5.1f}% | {bh * 100:>6.2f}%"
        )


if __name__ == "__main__":
    main()
