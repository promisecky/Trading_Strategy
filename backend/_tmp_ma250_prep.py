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
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

DIR = Path("/tmp/ma250")
DB = Path("~/.etf-monitor/etf_monitor.db").expanduser()
CST = timezone(timedelta(hours=8))  # 天天基金时间戳为北京时间零点, 用 UTC 解析会整体错位一天

# 指数: (标签, csindex 代码, 中文名, 是否全收益)
INDICES = [
    ("H00151", "H00151", "上证国有企业红利全收益(510720 同源)", True),
    ("000151", "000151", "上证国有企业红利(价格指数)", False),
    ("H00824", "H00824", "中证国有企业红利全收益", True),
    ("000824", "000824", "中证国有企业红利(价格指数)", False),
    ("H00825", "H00825", "中证中央企业红利全收益", True),
    ("000825", "000825", "中证中央企业红利(价格指数)", False),
    ("H00015", "H00015", "上证红利全收益(510880 同源)", True),
    ("000015", "000015", "上证红利(价格指数)", False),
    ("H00922", "H00922", "中证红利全收益", True),
    ("000922", "000922", "中证红利(价格指数)", False),
    ("H00300", "H00300", "沪深300全收益(非红利对照组)", True),
    ("000300", "000300", "沪深300(价格指数)", False),
    ("H00905", "H00905", "中证500全收益(非红利对照组)", True),
    ("000905", "000905", "中证500(价格指数)", False),
]
# 全收益指数 → 对应价格指数(csindex 的全收益序列只给收盘, open=high=low=close,
# 会让"成交时点/盘中止损"分析退化; 用同日价格指数的日内形态按比例重建 OHLC)
TR_PX_PAIRS = [
    ("H00151", "000151"), ("H00015", "000015"), ("H00922", "000922"),
    ("H00300", "000300"), ("H00824", "000824"), ("H00825", "000825"), ("H00905", "000905"),
]
# ETF: (标签, 中文名, 跟踪全收益指数, 跟踪价格指数)
ETFS = [
    ("510720", "红利国企ETF国泰", "H00151", "000151"),
    ("510880", "红利ETF华泰柏瑞", "H00015", "000015"),
    ("510300", "沪深300ETF华泰柏瑞", "H00300", "000300"),
]
OUTLIER_PP = 0.15  # raw 日涨跌与跟踪指数偏离超过此值判为脏数据(分红缺口一般 ≤5pp)


def load_tencent(tag: str, fq: str) -> list[dict]:
    fn = DIR / f"{tag}_{fq}.json"
    return json.loads(fn.read_text()) if fn.exists() else []


def trading_days() -> set[str]:
    conn = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        return {r[0] for r in conn.execute("SELECT date FROM trade_calendar")}
    finally:
        conn.close()


def fund_dividends(tag: str) -> tuple[dict[str, float], float]:
    """天天基金: 由 累计净值 - 单位净值 的跳变反推每份分红(4 位精度)。

    返回 (日期→dps, 累计差额)。老基金的累计净值序列可能不可靠(510880 的
    累计差额最终为**负值** -0.11, 且有2166 个伪跳变), 由调用方用门控判定是否采用。
    """
    fn = DIR / f"pz_{tag}.js"
    if not fn.exists():
        return {}, 0.0
    src = fn.read_text(encoding="utf-8")
    try:
        nw = json.loads(re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", src, re.S).group(1))
        ac = json.loads(re.search(r"Data_ACWorthTrend\s*=\s*(\[.*?\]);", src, re.S).group(1))
    except (AttributeError, json.JSONDecodeError):
        return {}, 0.0
    d = lambda ts: datetime.fromtimestamp(ts / 1000, tz=CST).strftime("%Y-%m-%d")
    navm = {d(r["x"]): r["y"] for r in nw if r.get("y") is not None and r.get("x")}
    acm = {d(x[0]): x[1] for x in ac if len(x) > 1 and x[1] is not None}
    ks = sorted(k for k in navm if k in acm)
    diff = [(k, acm[k] - navm[k]) for k in ks]
    out: dict[str, float] = {}
    for i in range(1, len(diff)):
        jump = diff[i][1] - diff[i - 1][1]
        if jump > 5e-4:
            out[diff[i][0]] = round(jump, 4)
    return out, (diff[-1][1] if diff else 0.0)


def derive_dividends(
    raw: list[dict], qfq: list[dict], nav_divs: dict[str, float], nav_total: float
) -> tuple[list[dict], list[str]]:
    """由 D = raw - qfq 的阶梯下降反推 (除息日, dps)。

    金额源门控: 仅当天天基金累计差额 >0 且与腾讯合计相差 <5% 且日期集合能
    覆盖腾讯除息日时, 才采用其 4 位精度金额; 否则回退腾讯隐含值(精度 0.001)。
    同时给出第三个独立估计: 用跟踪指数当日涨幅推算的隐含 dps, 用于交叉校验。
    """
    notes: list[str] = []
    if len(raw) != len(qfq):
        return [], ["qfq/raw 长度不一致, 无法反推分红"]
    D = [r["close"] - q["close"] for r, q in zip(raw, qfq)]
    tx_total = sum(round(D[i - 1] - D[i], 4) for i in range(1, len(raw)) if D[i - 1] - D[i] > 5e-4)
    tx_dates = {raw[i]["date"] for i in range(1, len(raw)) if D[i - 1] - D[i] > 5e-4}
    use_nav = (
        tx_total > 0
        and nav_total > 0
        and abs(nav_total - tx_total) / tx_total < 0.05
        and tx_dates <= set(nav_divs)
    )
    if tx_total > 0:
        notes.append(
            f"分红金额源={'天天基金(4位精度)' if use_nav else '腾讯隐含(3位精度)'}: "
            f"天天基金累计 {nav_total:.4f} vs 腾讯累计 {tx_total:.4f}"
            + ("" if use_nav else " → 天天基金累计净值序列不可靠, 已回退腾讯值")
        )
    divs = []
    for i in range(1, len(raw)):
        drop = D[i - 1] - D[i]
        if drop <= 5e-4:
            if drop < -5e-4:
                notes.append(f"{raw[i]['date']} D 反向上升 {drop:+.4f}(异常)")
            continue
        dps_tx = round(drop, 4)
        prev = raw[i - 1]["close"]
        date = raw[i]["date"]
        dps = nav_divs.get(date, dps_tx) if use_nav else dps_tx
        if dps >= prev * 0.5:
            notes.append(f"{date} dps={dps} 相对前收 {prev} 过大(>50%), 丢弃")
            continue
        divs.append(
            {"date": date, "dps": dps, "dps_tencent": dps_tx, "prev_close": prev,
             "src": "天天基金" if (use_nav and date in nav_divs) else "腾讯隐含"}
        )
    if use_nav:
        unmatched = sorted(set(nav_divs) - {d["date"] for d in divs})
        if len(unmatched) > len(divs):
            notes.append(f"天天基金伪跳变日 {len(unmatched)} 个(>分红次数), 序列噪声偏大")
    return divs, notes


def sanitize(raw: list[dict], qfq: list[dict], idx_close: dict[str, float]) -> tuple[list[int], list[str]]:
    """返回需剔除的下标与原因: 非法价 / 与跟踪指数同区间涨跌偏离过大。

    逐个与"上一根有效 K 线"比较(而非机械地与前一天比), 避免误删紧跟坑点
    之后的正常 K 线: 510880 的 2008-01-02 是真脏数据, 但 2008-01-03 本身正常
    (4.794 vs 指数同区间 +3.6%), 不应一并剔除。
    """
    bad: list[int] = []
    why: list[str] = []
    qmap = {q["date"]: q["close"] for q in qfq}
    last_good: int | None = None
    for i, r in enumerate(raw):
        if r["close"] <= 0 or r["open"] <= 0 or r["high"] < r["low"] or r["high"] <= 0:
            bad.append(i)
            why.append(f"{r['date']} 非法价格 close={r['close']} high={r['high']} low={r['low']}")
            continue
        if qmap.get(r["date"], 1) <= 0:
            why.append(f"{r['date']} 腾讯 qfq 为负({qmap[r['date']]:.3f}) — 减法复权的合法产物, 不剔除")
        if last_good is None:
            last_good = i
            continue
        g = raw[last_good]
        r_etf = r["close"] / g["close"] - 1
        pe, pp = idx_close.get(r["date"]), idx_close.get(g["date"])
        if pe and pp and abs(r_etf - (pe / pp - 1)) > OUTLIER_PP:
            bad.append(i)
            why.append(
                f"{r['date']} raw {g['close']}(上一有效日 {g['date']})→{r['close']} ({r_etf * 100:+.1f}%) "
                f"但跟踪指数同期 {((pe / pp - 1) * 100):+.1f}% → 源数据错误, 剔除"
            )
            continue
        last_good = i
    return bad, why


def build_tr(raw: list[dict], divs: list[dict], drop: set[int]) -> list[dict]:
    """等比后复权(锚定首日因子=1): TR = raw × 累积分红再投资因子。"""
    div_by_date = {d["date"]: d["dps"] for d in divs}
    factor = 1.0
    prev_close = None
    out = []
    for i, r in enumerate(raw):
        if i in drop:
            continue
        dps = div_by_date.get(r["date"])
        if dps and prev_close and prev_close > dps:
            factor *= prev_close / (prev_close - dps)
        out.append(
            {
                "date": r["date"],
                "open": r["open"] * factor,
                "high": r["high"] * factor,
                "low": r["low"] * factor,
                "close": r["close"] * factor,
                "raw_close": r["close"],
                "raw_open": r["open"],
                "factor": factor,
                "volume": r["volume"],
            }
        )
        prev_close = r["close"]
    return out


def build_index(tag: str, cal: set[str]) -> tuple[list[dict], list[str]]:
    fn = DIR / f"cs_{tag}.json"
    notes: list[str] = []
    if not fn.exists():
        return [], [f"{tag}: 缺 csindex 文件"]
    rows = json.loads(fn.read_text()).get("data") or []
    seen: set[str] = set()
    out = []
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
    jumps = [(out[i]["date"], round((out[i]["close"] / out[i - 1]["close"] - 1) * 100, 2)) for i in range(1, len(out)) if abs(out[i]["close"] / out[i - 1]["close"] - 1) > 0.11]
    notes.append(f"{tag}: {len(out)} 行, 收盘持平日 {frozen} 天, |日涨跌|>11% {len(jumps)} 次{jumps[:3]}")
    if off_cal:
        notes.append(f"{tag}: 剔除非交易日历行 {off_cal} 条")
    pes = [b["pe"] for b in out if b.get("pe")]
    if pes:
        first_pe = next(b["date"] for b in out if b.get("pe"))
        notes.append(f"{tag}: PE 覆盖 {len(pes)}/{len(out)} 行({first_pe} 起), 区间 {min(pes):.2f}~{max(pes):.2f} 中位 {sorted(pes)[len(pes) // 2]:.2f}")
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
        print(f"  {len(bars)} 行 {bars[0]['date']}~{bars[-1]['date']} ({st['yrs']:.1f}年) "
              f"{bars[0]['close']:.2f}→{bars[-1]['close']:.2f}")
        print(f"  总收益 {st['tot'] * 100:+.1f}%  CAGR {st['cagr'] * 100:.2f}%  MDD {st['mdd'] * 100:.1f}%  年化波动 {st['vol'] * 100:.1f}%")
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
        print(f"  原始 {len(raw)} 行 → 剔除 {len(drop)} 行 → 规范 {len(bars)} 行  {bars[0]['date']}~{bars[-1]['date']} ({st['yrs']:.1f}年)")
        for w in why:
            if "不剔除" not in w:
                print(f"    [剔除] {w}")
        print(f"  分红 {len(divs)} 次(其中 {n_nav} 次金额取自天天基金), 累计 dps={sum(d['dps'] for d in divs):.4f}, "
              f"平均股息率≈{sum(d['dps'] for d in divs) / bars[0]['raw_close'] / max(st['yrs'], 1e-9) * 100:.2f}%/年")
        print(f"  价格口径总收益 {raw_only * 100:+.1f}%  |  自建全收益总收益 {st['tot'] * 100:+.1f}%  "
              f"(CAGR {st['cagr'] * 100:.2f}%, MDD {st['mdd'] * 100:.1f}%, 年化波动 {st['vol'] * 100:.1f}%)")
        print(f"  分红贡献 {(st['tot'] - raw_only) * 100:.1f}pp (占全收益 {(st['tot'] - raw_only) / max(st['tot'], 1e-9) * 100:.0f}%)")
        all_notes.extend(w for w in why if "不剔除" not in w)
        all_notes.extend(f"{tag}: {n}" for n in dnotes)
        canon[tag] = {"name": name, "kind": "etf_tr", "index": tr_tag, "bars": bars, "divs": divs, "dropped": [raw[i]["date"] for i in drop]}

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
                print(f"  跟踪检验 vs {tr_tag}: 共同 {len(common)} 日 corr={corr(ra, rc):.5f} | "
                      f"指数年化 {(ca ** (1 / yrs) - 1) * 100:.2f}% vs ETF年化 {(ce ** (1 / yrs) - 1) * 100:.2f}% "
                      f"→ 年化跟踪差 {((ce ** (1 / yrs)) - (ca ** (1 / yrs))) * 100:+.2f}pp")

    all_notes.extend(rebuild_tr_ohlc(canon))

    (DIR / "canonical.json").write_text(json.dumps(canon))
    print(f"\n[已写出] {DIR / 'canonical.json'}  标的数={len(canon)}: {sorted(canon)}")
    if all_notes:
        print("\n数据质量备注:")
        for n in all_notes:
            print("  -", n)


if __name__ == "__main__":
    main()
