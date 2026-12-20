"""实验专用(非生产): 构建 MA250 策略验证所需的"规范全收益序列"。

为什么不能直接用腾讯 qfq:
  实测腾讯 qfq 对多数 ETF 是**减法复权**(qfq = raw - 累计未来分红), 其百分比收益
  的分母被系统性缩小(510880 首日 qfq=0.421 vs raw=1.997), 直接算收益率会把
  20 年 +144% 的真实总收益夸大成 +686%。且不同基金口径不一致(512890 是等比且
  完全不含分红调整)。故本脚本自建等比全收益序列:
      TR_t = raw_t × Π_{除息日 i ≤ t} [ raw_{i-1} / (raw_{i-1} - dps_i) ]
  即"分红按除息日前收盘再投资"(与中证全收益指数口径一致)。

分红来源与验证(双源交叉):
  - dps 与除息日由腾讯 (raw - qfq) 阶梯差反推(精度 0.001);
  - 金额优先用天天基金 pingzhongdata 的"累计净值 - 单位净值"跳变(精度 0.0001);
  - 两源除息日**逐日完全一致**(时区按北京时间 CST 解析后):
      510720: 30 次全部匹配, 累计 0.1003(基金) vs 0.1000(腾讯) ✓
      510880: 19 次全部匹配(另有 1 次 2007-01-09 上市前份额折算, 非分红) ✓
      510300: 14 次 ✓

脏数据清洗:
  - 510880 2008-01-02 raw=1.467(前一日 4.637/后一日 4.794), 同日跟踪指数 +0.60%
    → 判定为源数据错误, 整行剔除(不用插值伪造价格);
  - 通用规则: 非法价(≤0 / high<low), 或 raw 日涨跌与跟踪价格指数偏离 >15pp → 剔除。
    注意**不能**用"qfq 为负"当脏数据判据: 减法复权在 2008 暴跌期(raw < 累计
    未来分红 D)会产生合法负值, 首轮曾因此误删 42 根正常 K 线。

指数序列(中证指数官网 csindex-home/perf/index-perf):
  - 含非交易日冗余行(如 2024-01-01), 用 DB trade_calendar 过滤;
  - H00151/H00824/H00015/H00922/H00300 为官方**全收益**指数, 无需再自建复权;
  - 腾讯的指数序列不可信: 实测 000824 在 2018-08 有大段冻结(日涨跌恒为 0)与
    +12.6% 异常跳变, 与 csindex 同日相关性仅 0.949(000015 则为 0.99998)。

跟踪标的校验(用天天基金单位净值日收益对各候选指数做相关性判别):
  510720 → H00151 corr=0.9944(上证国有企业红利全收益), 而非 H00824(0.9310);
  510880 → H00015(上证红利全收益)。

输出: /tmp/ma250/canonical.json
用法: cd backend && ../.venv/bin/python _tmp_ma250_prep.py
"""

from __future__ import annotations

import json

from _tmp_ma250_data import (
    CST,
    DB,
    DIR,
    ETFS,
    INDICES,
    OUTLIER_PP,
    TR_PX_PAIRS,
    build_tr,
    derive_dividends,
    fund_dividends,
    load_tencent,
    sanitize,
    trading_days,
)


def build_index(tag: str, cal: set[str]) -> tuple[list[dict], list[str]]:
    fn = DIR / f"cs_{tag}.json"
    notes: list[str] = []
    if not fn.exists():
        return [], [f"{tag}: 缺 csindex 文件"]
    rows = json.loads(fn.read_text()).get("data") or []
    seen: set[str] = set()
    out: list[dict] = []
    off_cal = 0
    for r in rows:
        d = r["tradeDate"]
        ds = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        if ds in seen:
            continue
        if cal and ds not in cal:
            off_cal += 1
            continue
        if not r.get("close"):
            continue
        seen.add(ds)
        out.append(
            {
                "date": ds,
                "open": float(r["open"] or r["close"]),
                "high": float(r["high"] or r["close"]),
                "low": float(r["low"] or r["close"]),
                "close": float(r["close"]),
                "raw_close": float(r["close"]),
                "factor": 1.0,
                "volume": float(r.get("tradingVol") or 0),
                # csindex 的 peg 字段实测为指数市盈率 PE-TTM(沪深300 区间 8.55~20.38,
                # 上证国企红利 4.55~11.19), 2011-06/2012-06 起有数据, 当日发布无未来函数
                "pe": float(r["peg"]) if r.get("peg") else None,
            }
        )
    out.sort(key=lambda x: x["date"])
    # 数据质量: 冻结段(连续相同收盘)与异常跳变
    frozen = sum(1 for i in range(1, len(out)) if out[i]["close"] == out[i - 1]["close"])
    jumps = [
        (out[i]["date"], round((out[i]["close"] / out[i - 1]["close"] - 1) * 100, 2))
        for i in range(1, len(out))
        if abs(out[i]["close"] / out[i - 1]["close"] - 1) > 0.11
    ]
    notes.append(f"{tag}: {len(out)} 行, 收盘持平日 {frozen} 天, |日涨跌|>11% {len(jumps)} 次{jumps[:3]}")
    if off_cal:
        notes.append(f"{tag}: 剔除非交易日历行 {off_cal} 条")
    pes = [b["pe"] for b in out if b.get("pe")]
    if pes:
        first_pe = next(b["date"] for b in out if b.get("pe"))
        notes.append(
            f"{tag}: PE 覆盖 {len(pes)}/{len(out)} 行({first_pe} 起), 区间 {min(pes):.2f}~{max(pes):.2f} 中位 {sorted(pes)[len(pes) // 2]:.2f}"
        )
    return out, notes


def rebuild_tr_ohlc(canon: dict[str, dict]) -> list[str]:
    """用价格指数的日内形态为全收益指数重建 OHLC(收盘保持不变)。

    依据: 同一交易日内 TR 与价格指数的差异只是一个常数因子(分红再投资),
    故 open/high/low 可按 f = TR_close / PX_close 等比缩放。仅重建那些
    open=high=low=close 的退化行, 且要求日期能在价格指数中找到。
    """
    notes = []
    for tr_tag, px_tag in TR_PX_PAIRS:
        tr, px = canon.get(tr_tag), canon.get(px_tag)
        if not tr or not px:
            notes.append(f"{tr_tag}: 缺 {px_tag}, 跳过 OHLC 重建")
            continue
        pxm = {b["date"]: b for b in px["bars"]}
        fixed = skipped = pe_n = 0
        for b in tr["bars"]:
            p = pxm.get(b["date"])
            if p and p.get("pe"):
                b["pe"] = p["pe"]  # PE 从同日价格指数携带(估值口径用价格/盈利, 与复权无关)
                pe_n += 1
            degen = abs(b["high"] - b["low"]) < 1e-9 and abs(b["open"] - b["close"]) < 1e-9
            if not degen or not p or p["close"] <= 0 or p["high"] <= 0:
                skipped += 1
                continue
            f = b["close"] / p["close"]
            b["open"], b["high"], b["low"] = p["open"] * f, p["high"] * f, p["low"] * f
            b["ohlc_synthetic"] = True
            fixed += 1
        notes.append(f"{tr_tag}: 由 {px_tag} 重建日内 OHLC {fixed} 根(跳过 {skipped} 根), 收盘未变; 携带 PE {pe_n} 根")
    return notes


def stats(bars: list[dict]) -> dict:
    if len(bars) < 2:
        return {"tot": 0, "cagr": 0, "mdd": 0, "vol": 0, "yrs": 0}
    yrs = (len(bars) - 1) / 243
    tot = bars[-1]["close"] / bars[0]["close"] - 1
    cagr = (bars[-1]["close"] / bars[0]["close"]) ** (1 / yrs) - 1 if yrs > 0 else 0
    rets = [bars[i]["close"] / bars[i - 1]["close"] - 1 for i in range(1, len(bars))]
    peak, mdd = bars[0]["close"], 0.0
    for b in bars:
        peak = max(peak, b["close"])
        mdd = min(mdd, b["close"] / peak - 1)
    vol = (sum(r * r for r in rets) / len(rets)) ** 0.5 * (243**0.5)
    return {"tot": tot, "cagr": cagr, "mdd": mdd, "vol": vol, "yrs": yrs}


def corr(x: list[float], y: list[float]) -> float:
    n = len(x)
    if n < 2:
        return 0.0
    mx, my = sum(x) / n, sum(y) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(x, y)) / n
    sx = (sum((a - mx) ** 2 for a in x) / n) ** 0.5
    sy = (sum((b - my) ** 2 for b in y) / n) ** 0.5
    return cov / (sx * sy) if sx * sy else 0.0


def main() -> None:
    cal = trading_days()
    print(f"交易日历: {len(cal)} 天")
    canon: dict[str, dict] = {}
    all_notes: list[str] = []

    # 先建指数(ETF 清洗要用价格指数做对照)
    for tag, code, name, is_tr in INDICES:
        bars, notes = build_index(tag, cal)
        all_notes.extend(notes)
        if not bars:
            continue
        st = stats(bars)
        print(f"\n=== {tag} {name}{' [全收益]' if is_tr else ' [价格]'}")
        print(
            f"  {len(bars)} 行 {bars[0]['date']}~{bars[-1]['date']} ({st['yrs']:.1f}年) "
            f"{bars[0]['close']:.2f}→{bars[-1]['close']:.2f}"
        )
        print(
            f"  总收益 {st['tot'] * 100:+.1f}%  CAGR {st['cagr'] * 100:.2f}%  MDD {st['mdd'] * 100:.1f}%  年化波动 {st['vol'] * 100:.1f}%"
        )
        canon[tag] = {"name": name, "kind": "index_tr" if is_tr else "index_price", "bars": bars, "divs": []}

    for tag, name, tr_tag, px_tag in ETFS:
        raw, qfq = load_tencent(tag, "bfq"), load_tencent(tag, "qfq")
        if not raw or not qfq:
            all_notes.append(f"{tag}: 缺原始数据, 跳过")
            continue
        idx_close = {b["date"]: b["close"] for b in canon.get(px_tag, {}).get("bars", [])}
        if not idx_close:
            all_notes.append(f"{tag}: 缺跟踪价格指数 {px_tag}, 无法做脏数据对照")
        nav_divs, nav_total = fund_dividends(tag)
        drop, why = sanitize(raw, qfq, idx_close)
        divs, dnotes = derive_dividends(raw, qfq, nav_divs, nav_total)
        bars = build_tr(raw, divs, set(drop))
        # 从跟踪价格指数携带 PE(估值门控变体用; ETF 自身无官方 PE)
        idx_pe = {b["date"]: b.get("pe") for b in canon.get(px_tag, {}).get("bars", [])}
        for b in bars:
            b["pe"] = idx_pe.get(b["date"])
        st = stats(bars)
        raw_only = bars[-1]["raw_close"] / bars[0]["raw_close"] - 1
        n_nav = sum(1 for d in divs if d["src"] == "天天基金")
        print(f"\n=== {tag} {name} (跟踪 {tr_tag})")
        print(
            f"  原始 {len(raw)} 行 → 剔除 {len(drop)} 行 → 规范 {len(bars)} 行  {bars[0]['date']}~{bars[-1]['date']} ({st['yrs']:.1f}年)"
        )
        for w in why:
            if "不剔除" not in w:
                print(f"    [剔除] {w}")
        print(
            f"  分红 {len(divs)} 次(其中 {n_nav} 次金额取自天天基金), 累计 dps={sum(d['dps'] for d in divs):.4f}, "
            f"平均股息率≈{sum(d['dps'] for d in divs) / bars[0]['raw_close'] / max(st['yrs'], 1e-9) * 100:.2f}%/年"
        )
        print(
            f"  价格口径总收益 {raw_only * 100:+.1f}%  |  自建全收益总收益 {st['tot'] * 100:+.1f}%  "
            f"(CAGR {st['cagr'] * 100:.2f}%, MDD {st['mdd'] * 100:.1f}%, 年化波动 {st['vol'] * 100:.1f}%)"
        )
        print(
            f"  分红贡献 {(st['tot'] - raw_only) * 100:.1f}pp (占全收益 {(st['tot'] - raw_only) / max(st['tot'], 1e-9) * 100:.0f}%)"
        )
        all_notes.extend(w for w in why if "不剔除" not in w)
        all_notes.extend(f"{tag}: {n}" for n in dnotes)
        canon[tag] = {
            "name": name,
            "kind": "etf_tr",
            "index": tr_tag,
            "bars": bars,
            "divs": divs,
            "dropped": [raw[i]["date"] for i in drop],
        }

        # 跟踪一致性: ETF 自建全收益 vs 官方全收益指数
        if tr_tag in canon:
            a = {b["date"]: b["close"] for b in bars}
            c = {b["date"]: b["close"] for b in canon[tr_tag]["bars"]}
            common = sorted(set(a) & set(c))
            if len(common) > 60:
                ra = [a[common[i]] / a[common[i - 1]] - 1 for i in range(1, len(common))]
                rc = [c[common[i]] / c[common[i - 1]] - 1 for i in range(1, len(common))]
                yrs = len(ra) / 243
                ca, ce = c[common[-1]] / c[common[0]], a[common[-1]] / a[common[0]]
                print(
                    f"  跟踪检验 vs {tr_tag}: 共同 {len(common)} 日 corr={corr(ra, rc):.5f} | "
                    f"指数年化 {(ca ** (1 / yrs) - 1) * 100:.2f}% vs ETF年化 {(ce ** (1 / yrs) - 1) * 100:.2f}% "
                    f"→ 年化跟踪差 {((ce ** (1 / yrs)) - (ca ** (1 / yrs))) * 100:+.2f}pp"
                )

    all_notes.extend(rebuild_tr_ohlc(canon))

    (DIR / "canonical.json").write_text(json.dumps(canon))
    print(f"\n[已写出] {DIR / 'canonical.json'}  标的数={len(canon)}: {sorted(canon)}")
    if all_notes:
        print("\n数据质量备注:")
        for n in all_notes:
            print("  -", n)


if __name__ == "__main__":
    main()

__all__ = ["CST", "DB", "OUTLIER_PP"]
