"""上交所份额的观测版本。周末拿到周五的数据，不能倒填周五收盘。

只从已记录的原始响应重建两个信号共同可见的份额序列。缺失不等于零，
重复观测不算修订。观测时间仅证明本机最晚此时见过，不能证明首次发布时间。
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from urllib.parse import urlencode

from portfolio.analysis.focus.refine import SMALL, TECH

CHINA = timezone(timedelta(hours=8))
TRACKED = (SMALL, TECH)
SSE_URL = "https://query.sse.com.cn/commonQuery.do"
QUERY = "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L"
TEN_THOUSAND = Decimal(10000)  # 上交所万份转亿份


def endpoint(day: str) -> str:
    if date.fromisoformat(day).isoformat() != day or date.fromisoformat(day).weekday() >= 5:
        raise ValueError("份额经济日格式或星期错误")
    params = {
        "isPagination": "true",
        "pageHelp.pageSize": 10000,
        "pageHelp.pageNo": 1,
        "pageHelp.beginPage": 1,
        "pageHelp.cacheSize": 1,
        "pageHelp.endPage": 1,
        "sqlId": QUERY,
        "STAT_DATE": day,
    }
    return SSE_URL + "?" + urlencode(params)


def _clock(value: str) -> datetime:
    t = datetime.fromisoformat(value)
    if t.tzinfo is None:
        raise ValueError("观测时刻必须带时区")
    return t.astimezone(CHINA)


def decode(meta: dict, raw: bytes) -> dict:
    day = meta["requested"]
    seen = _clock(meta["seen"])
    if meta["source"] != endpoint(day) or seen.date().isoformat() < day:
        raise ValueError("来源或观测时刻不匹配")
    digest = sha256(raw).hexdigest()
    if digest != meta["sha256"]:
        raise ValueError("份额响应摘要不匹配")
    result = {}
    for row in json.loads(raw)["result"]:
        code = row["SEC_CODE"]
        if code not in TRACKED:
            continue
        if row["STAT_DATE"] != day or code in result:
            raise ValueError("份额日期错位或代码重复")
        value = Decimal(str(row["TOT_VOL"]))
        if not value.is_finite() or value <= 0:
            raise ValueError("份额异常")
        result[code] = str(value / TEN_THOUSAND)
    return {"day": day, "seen": seen.isoformat(), "sha256": digest, "shares_yi": result}


def versions(rows: list[dict], cutoff: str) -> dict:
    """只返回截至该时刻已经观测到的版本与共同可用的最新值。"""
    limit = _clock(cutoff)
    history: dict = {}
    for r in sorted(rows, key=lambda x: _clock(x["seen"])):
        if _clock(r["seen"]) > limit:
            break
        by_code = history.setdefault(r["day"], {})
        for c, value in r["shares_yi"].items():
            chain = by_code.setdefault(c, [])
            if chain and Decimal(chain[-1]["value"]) == Decimal(value):
                continue
            if chain and chain[-1]["seen"] == r["seen"]:
                raise ValueError("同时观测的份额互相矛盾")
            chain.append({"seen": r["seen"], "value": value, "sha256": r["sha256"]})
    paired = {d: {c: v[c][-1]["value"] for c in TRACKED} for d, v in history.items() if set(v) == set(TRACKED)}
    return {"versions": history, "complete": paired}
