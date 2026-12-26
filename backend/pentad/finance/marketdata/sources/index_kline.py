"""中证官方指数日线(CSIndex index-perf), 全历史 + 市盈率/成分数。

腾讯/新浪只能给最近 650~1023 根且不支持中证自编指数, 做长周期截面回测必须用官方源。
接口怪癖: 首行日期被强制改写为请求的 startDate, 数值等于第二行(首个真实交易日);
解析时按"与次行完全同值"识别并剔除, 否则会凭空多出一个 1990-01-01 的假基准点。

单位: tradingValue 为亿元, tradingVol 为股, peg 实测为市盈率(非 PEG)。
"""

from __future__ import annotations

import json
import urllib.request
from datetime import datetime

from pentad.core.config import CSINDEX_PERF_URL, CSINDEX_REFERER, CSINDEX_START_DATE, HTTP_TIMEOUT

_FQ_FIELDS = ("open", "close", "high", "low", "volume")


def _to_iso(value: str) -> str:
    return f"{value[:4]}-{value[4:6]}-{value[6:8]}"


def _num(value: object) -> float | None:
    return float(value) if isinstance(value, (int, float)) else None


def _parse_rows(payload: dict, start_date: str) -> tuple[str | None, list[dict]]:
    """解析响应: 返回 (指数简称, 按日期升序的行)。"""
    raw_rows = payload.get("data") or []
    if not isinstance(raw_rows, list):
        return None, []
    name: str | None = None
    rows: list[dict] = []
    for r in raw_rows:
        if not isinstance(r, dict) or not r.get("tradeDate") or r.get("close") is None:
            continue
        name = name or r.get("indexNameCn")
        rows.append(
            {
                "date": _to_iso(str(r["tradeDate"])),
                "open": _num(r.get("open")),
                "close": _num(r.get("close")),
                "high": _num(r.get("high")),
                "low": _num(r.get("low")),
                "volume": _num(r.get("tradingVol")),
                "amount_yi": _num(r.get("tradingValue")),
                "cons_number": _num(r.get("consNumber")),
                "pe": _num(r.get("peg")),
            }
        )
    rows = [r for r in rows if r["date"] >= start_date]
    if (
        len(rows) >= 2
        and rows[0]["date"] == start_date
        and rows[1]["date"] > start_date
        and all(rows[0][k] == rows[1][k] for k in _FQ_FIELDS)
    ):
        rows.pop(0)  # 接口补的假首行: 日期=请求起点, 数值复制首个真实交易日
    return name, _dedup(rows)


def _dedup(rows: list[dict]) -> list[dict]:
    seen: set[str] = set()
    result: list[dict] = []
    for r in rows:
        if r["date"] in seen:
            continue
        seen.add(r["date"])
        result.append(r)
    return result


def fetch_index_daily(
    code: str, start_date: str = CSINDEX_START_DATE, end_date: str | None = None
) -> tuple[str | None, list[dict]]:
    """拉取指数全历史日线; 失败返回 (None, []), 由调用方决定是否跳过。"""
    end = (end_date or datetime.now().strftime("%Y-%m-%d")).replace("-", "")
    url = CSINDEX_PERF_URL.format(code=code, start=start_date.replace("-", ""), end=end)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": CSINDEX_REFERER})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as e:  # noqa: BLE001 - 单指数失败不应中断整轮回填
        print(f"[FETCH] index {code} failed: {e}")
        return None, []
    if not isinstance(payload, dict):
        print(f"[FETCH] index {code} unexpected payload")
        return None, []
    return _parse_rows(payload, start_date)
