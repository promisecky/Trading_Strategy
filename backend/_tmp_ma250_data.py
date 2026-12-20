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
    ("H00151", "000151"),
    ("H00015", "000015"),
    ("H00922", "000922"),
    ("H00300", "000300"),
    ("H00824", "000824"),
    ("H00825", "000825"),
    ("H00905", "000905"),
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
        nav_match = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", src, re.DOTALL)
        cumulative_match = re.search(r"Data_ACWorthTrend\s*=\s*(\[.*?\]);", src, re.DOTALL)
        if not nav_match or not cumulative_match:
            return {}, 0.0
        nw = json.loads(nav_match.group(1))
        ac = json.loads(cumulative_match.group(1))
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
        tx_total > 0 and nav_total > 0 and abs(nav_total - tx_total) / tx_total < 0.05 and tx_dates <= set(nav_divs)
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
            {
                "date": date,
                "dps": dps,
                "dps_tencent": dps_tx,
                "prev_close": prev,
                "src": "天天基金" if (use_nav and date in nav_divs) else "腾讯隐含",
            }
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
