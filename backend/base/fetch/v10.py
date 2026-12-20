"""V10 独立行情补段。只请求缺失范围，原始报价以腾讯手数与新浪份数交叉核验。
仅解析数据，不运行远端脚本。任一必需来源无效时返回空，由上层保留最后成功日。
"""

from __future__ import annotations

import json
import re
import time
from decimal import Decimal
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from base.config import FETCH_SLEEP_SEC, HTTP_TIMEOUT, SINA_KLINE_URL
from base.fetch.sentiment import fetch_turnover_range

TENCENT = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh{code},day,{start},{end},640,"
MARGIN = "https://datacenter-web.eastmoney.com/api/data/v1/get"
CASH = "https://fundf10.eastmoney.com/fhsp_{code}.html"
HISTORY = 120  # 增量只补最近交易日，超过窗口则要求核验历史后补
FIELDS = ("open", "close", "high", "low", "volume")
DATE = r"(\d{4}-\d\d-\d\d)"


def _read(url: str, ref: str = "https://finance.sina.com.cn/") -> bytes:
    time.sleep(FETCH_SLEEP_SEC)
    request = Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": ref})
    with urlopen(request, timeout=HTTP_TIMEOUT) as response:
        return response.read()


def quotes(code: str, start_date: str, end_date: str) -> dict:
    try:
        url = TENCENT.format(code=code, start=start_date, end=end_date)
        rows = json.loads(_read(url))["data"]["sh" + code]["day"]
        other = json.loads(_read(SINA_KLINE_URL.format(symbol="sh" + code, limit=HISTORY)))
        sina = {b["day"]: [float(b[k]) for k in FIELDS] for b in other}
        result = {b[0]: {"q": list(map(float, b[1:6])), "s": sina[b[0]]} for b in rows if b[0] in sina}
        if len(sina) != len(other) or len({b[0] for b in rows}) != len(rows):
            return {}
        return result
    except Exception:
        return {}


def dividends(html: str) -> dict:
    if "暂无分红信息" in html:
        return {}
    result = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", html, re.DOTALL):
        line = re.sub(r"<[^>]*>", " ", tr)
        if "每10份派" not in line:
            continue
        dates = re.findall(DATE, line)
        cash = re.search(r"每10份派现金([\d.]+)元", line)
        if not cash or len(dates) != 3 or not dates[0] < dates[1] <= dates[2] or dates[1] in result:
            raise ValueError("分红记录不完整")
        result[dates[1]] = [float(Decimal(cash[1]) / 10), dates[2]]
    if not result:
        raise ValueError("分红源结构变化")
    return result


def actions(code: str) -> dict | None:
    try:
        return dividends(_read(CASH.format(code=code)).decode("utf8"))
    except Exception:
        return None


def financing() -> dict:
    try:
        query = {
            "reportName": "RPTA_WEB_MARGIN_DAILYTRADE",
            "columns": "ALL",
            "pageNumber": 1,
            "pageSize": HISTORY,
            "sortColumns": "STATISTICS_DATE",
            "sortTypes": "-1",
        }
        raw = _read(MARGIN + "?" + urlencode(query), "https://data.eastmoney.com/")
        rows = json.loads(raw)["result"]["data"]
        return {b["STATISTICS_DATE"][:10]: round(float(b["FIN_BALANCE"]), 4) for b in rows}
    except Exception:
        return {}


def turnover(start_date: str, end_date: str) -> dict:
    try:
        return {r["date"]: r["total_amount_yi"] for r in fetch_turnover_range(start_date, end_date)}
    except Exception:
        return {}


def shares(url: str, day: str, codes: tuple[str, ...]) -> dict:
    try:
        rows = json.loads(_read(url, "https://www.sse.com.cn/"))["result"]
        subset = [t for t in rows if t["SEC_CODE"] in codes]
        if len(subset) != len(codes) or any(t["STAT_DATE"] != day for t in subset):
            return {}
        return {t["SEC_CODE"]: float(t["TOT_VOL"]) / 10000 for t in subset}
    except Exception:
        return {}
