"""ETF 份额逐日数据源：上交所官网(全历史) + 深交所(akshare, 全历史)。

与 Resonance 的区别: 不做在册清单过滤, 返回当日全市场 ETF 份额,
由存储层按清单落库。份额 T+1 发布, 拉当日可能为空, 属正常。
"""

from __future__ import annotations

import os
import time

from pentad.core.config import AKSHARE_TIMEOUT, SHARES_RETRY, SHARES_RETRY_BACKOFF_SEC

_SSE_HEADERS = {
    "Referer": "https://www.sse.com.cn/",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
}
_SSE_CACHE: dict[str, dict[str, float]] = {}
_SZSE_CACHE: dict[str, dict[str, float]] = {}


def _sse_proxies() -> dict[str, str] | None:
    """与主系统一致: 出口 IP 被上交 所 WAF 封锁时走 SSE_PROXY_URL 代理。"""
    proxy = os.environ.get("SSE_PROXY_URL", "").strip()
    return {"http": proxy, "https": proxy} if proxy else None


def fetch_shares_sse(date_str: str) -> dict[str, float]:
    """上交所 ETF 规模公告(亿份), 键为 6 位代码; 支持历史日期。"""
    if date_str in _SSE_CACHE:
        return _SSE_CACHE[date_str]
    try:
        import requests

        url = "https://query.sse.com.cn/commonQuery.do"
        params = {
            "isPagination": "true",
            "pageHelp.pageSize": "10000",
            "pageHelp.pageNo": "1",
            "pageHelp.beginPage": "1",
            "pageHelp.cacheSize": "1",
            "pageHelp.endPage": "1",
            "sqlId": "COMMON_SSE_ZQPZ_ETFZL_XXPL_ETFGM_SEARCH_L",
            "STAT_DATE": date_str,
        }
        r = requests.get(
            url,
            params=params,
            headers=_SSE_HEADERS,
            timeout=AKSHARE_TIMEOUT,
            proxies=_sse_proxies(),
        )
        rows = r.json().get("result") or []
        result = {
            str(row["SEC_CODE"]): float(row["TOT_VOL"]) / 1e4
            for row in rows
            if row.get("SEC_CODE") and row.get("TOT_VOL") is not None
        }
        _SSE_CACHE[date_str] = result
        return result
    except Exception as e:
        print(f"[FETCH] SSE shares {date_str} failed: {e}")
        return {}


def fetch_shares_szse(date_str: str) -> dict[str, float]:
    """深交所 ETF 份额(亿份), 经 akshare fund_scale_daily_szse; 支持历史日期。"""
    if date_str in _SZSE_CACHE:
        return _SZSE_CACHE[date_str]
    try:
        import akshare as ak

        d8 = date_str.replace("-", "")
        df = ak.fund_scale_daily_szse(start_date=d8, end_date=d8, symbol="ETF")
        if df is None or df.empty:
            _SZSE_CACHE[date_str] = {}
            return {}
        result = {
            str(row.get("基金代码")): float(row.get("基金份额")) / 1e8
            for _, row in df.iterrows()
            if row.get("基金代码") and row.get("基金份额") is not None
        }
        _SZSE_CACHE[date_str] = result
        return result
    except Exception as e:
        print(f"[FETCH] SZSE shares {date_str} failed: {e}")
        return {}


def fetch_shares_for_date(date_str: str) -> dict[str, float]:
    """某日沪深两市全部 ETF 份额合并; 整日空结果重试(限流容错)。"""
    for attempt in range(SHARES_RETRY + 1):
        merged = {**fetch_shares_sse(date_str), **fetch_shares_szse(date_str)}
        if merged:
            return merged
        if attempt < SHARES_RETRY:
            wait = SHARES_RETRY_BACKOFF_SEC * (attempt + 1)
            print(f"[FETCH] shares {date_str} 空结果, {wait}s 后重试 ({attempt + 1}/{SHARES_RETRY})")
            time.sleep(wait)
    return {}
