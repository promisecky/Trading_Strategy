"""价格与口径体检(纯函数 + 一个可选的外部交叉源): 回答"这份价格凭什么可信"。

四项检查:
  1. 双源价格: 腾讯 raw close vs 东财 raw close 逐日比对(偏差 >0.5% 记账);
  2. 指数一致性: ETF raw 日收益 − 跟踪指数日收益(偏离 >3pp 记账, 除息/折算日天然偏离);
  3. 日历完整: 交易日历应有交易日 − 实际行(停牌/折算停牌属正常, 只披露不删);
  4. 分红事件: 本模块由 hfq−a·raw 台阶反推的除息日, 与天天基金 pingzhongdata
     的分红/拆分记录逐条比对(±3 个自然日), 列为 matched / missing / extra。
另附: 自建全收益 vs 官方全收益指数(沪深300→H00300, 中证500→H00905)的年化差。
"""

from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timedelta, timezone

from base.store.calendar_repo import get_trade_days
from quad.config import HTTP_TIMEOUT_SEC

EM_DIFF_PCT = 0.005  # 双源收盘偏差阈值
IDX_DEV_PP = 0.03  # ETF 与指数日收益偏离阈值
EVENT_TOL_DAYS = 3  # 分红日交叉核对容差(自然日)
PZ_URL = "https://fund.eastmoney.com/pingzhongdata/{code}.js"


def _ret(a: float, b: float) -> float:
    return a / b - 1 if b else 0.0


def _cagr(v0: float, v1: float, days: float) -> float:
    return (v1 / v0) ** (365.25 / days) - 1 if v0 > 0 and days > 0 else 0.0


def audit_payload(
    bars: list[dict], events: list[dict], em: dict[str, float], idx: dict[str, float], tr_idx: dict[str, float] | None
) -> dict:
    raw = {b["date"]: b["raw_close"] for b in bars}
    cmp_days = sorted(set(raw) & set(em))
    diffs = [(d, raw[d] / em[d] - 1) for d in cmp_days if em[d]]
    bad = [(d, round(x * 100, 3)) for d, x in diffs if abs(x) > EM_DIFF_PCT]
    devs = []
    for k in range(1, len(bars)):
        d, p = bars[k]["date"], bars[k - 1]["date"]
        if d in idx and p in idx:
            devs.append((d, (raw[d] / raw[p] - 1) - (idx[d] / idx[p] - 1)))
    ev_days = {e["date"] for e in events if e["kind"] == "div"}
    split_days = {e["date"] for e in events if e["kind"] == "split"}
    big = [(d, round(x * 100, 2)) for d, x in devs if abs(x) > IDX_DEV_PP and d not in ev_days | split_days]
    cal = set(get_trade_days(bars[0]["date"], bars[-1]["date"]))
    gaps = sorted(cal - set(raw)) if cal else []

    # 折算日前后的缺口通常是份额折算停牌(510500 的 2015-04-13/14), 与普通缺数据区分
    def _near_split(d: str) -> bool:
        return any(
            abs((datetime.strptime(d, "%Y-%m-%d") - datetime.strptime(s, "%Y-%m-%d")).days) <= 5 for s in split_days
        )

    halt_gaps = [d for d in gaps if _near_split(d)]
    plain_gaps = [d for d in gaps if not _near_split(d)]
    excess = None
    if tr_idx:
        com = [b["date"] for b in bars if b["date"] in tr_idx]
        if len(com) > 2:
            f = {b["date"]: b["factor"] for b in bars}
            days = (datetime.strptime(com[-1], "%Y-%m-%d") - datetime.strptime(com[0], "%Y-%m-%d")).days
            etf = _cagr(raw[com[0]] * f[com[0]], raw[com[-1]] * f[com[-1]], days)
            itr = _cagr(tr_idx[com[0]], tr_idx[com[-1]], days)
            excess = {
                "window": f"{com[0]}~{com[-1]}",
                "etf_tr_cagr": round(etf, 6),
                "index_tr_cagr": round(itr, 6),
                "excess_pp": round((etf - itr) * 100, 2),
            }
    return {
        "em_compared": len(cmp_days),
        "em_mismatch": len(bad),
        "em_examples": bad[:5],
        "em_max_diff_pct": round(max((abs(x) for _, x in diffs), default=0) * 100, 3),
        "idx_days": len(devs),
        "idx_big_days": len(big),
        "idx_examples": big[:5],
        "idx_max_dev_pp": round(max((abs(x) for _, x in devs), default=0) * 100, 2),
        "div_days": sorted(ev_days),
        "split_days": sorted(split_days),
        "calendar_days": len(cal),
        "gap_days": len(plain_gaps),
        "gap_examples": plain_gaps[:5],
        "halt_gap_days": len(halt_gaps),
        "halt_gap_examples": halt_gaps[:5],
        "tr_vs_index": excess,
        "audit_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }


def fund_events(code: str) -> list[dict]:
    """天天基金 pingzhongdata: 分红/拆分记录(只取日期与类型, 用于交叉核对)。来源不可达返回 []。"""
    url = PZ_URL.format(code=code)
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:
            text = resp.read().decode("utf-8", errors="ignore")
        nav = json.loads(m.group(1)) if (m := re.search(r"Data_netWorthTrend = (\[.*?\]);", text)) else []
    except Exception:
        return []
    out = []
    for r in nav:
        note = r.get("unitMoney") or ""
        if not note:
            continue
        # 源时间戳是 UTC 毫秒 → 转北京时间(UTC+8)取日期; 否则凌晨净值会记到前一天
        d = datetime.fromtimestamp(r["x"] / 1000, tz=timezone.utc) + timedelta(hours=8)
        out.append({"date": d.strftime("%Y-%m-%d"), "kind": "split" if "拆分" in note else "div", "note": note})
    return out


def cross_check_events(
    events: list[dict], fund: list[dict], tol_days: int = EVENT_TOL_DAYS, listing: str | None = None
) -> dict:
    """分红/折算事件与基金公告逐条比对(±tol_days 视为同一事件; 上市前记录单列)。"""
    if not fund:
        return {"available": False}
    pre = [f["date"] for f in fund if listing and f["date"] < listing]
    fund = [f for f in fund if not (listing and f["date"] < listing)]
    used: set[int] = set()
    matched, extra = [], []
    for e in events:
        hit = None
        for k, f in enumerate(fund):
            if k in used or f["kind"] != e["kind"]:
                continue
            dd = abs((datetime.strptime(e["date"], "%Y-%m-%d") - datetime.strptime(f["date"], "%Y-%m-%d")).days)
            if dd <= tol_days:
                hit = k
                break
        if hit is None:
            extra.append(e["date"])
        else:
            used.add(hit)
            matched.append({"date": e["date"], "fund_date": fund[hit]["date"], "kind": e["kind"]})
    missing = [f["date"] for k, f in enumerate(fund) if k not in used]
    return {
        "available": True,
        "matched": matched,
        "missing": missing,
        "extra": extra,
        "prelisting": pre,
        "matched_n": len(matched),
        "missing_n": len(missing),
        "extra_n": len(extra),
    }
