"""外部数据源访问(纯 HTTP, 无业务判断): 腾讯日K / 东财日K / 中证指数。

腾讯坑位记录:
  - 单次 limit 上限约 640 根, 更早历史必须带 start/end 区间 → 按 800 自然日分块;
  - 日K行格式 [date, open, close, high, low, volume]; hfq 序列在 'hfqday' 键下;
  - 源对 UA 敏感, 且三个镜像域名可用性会漂移 → 依次尝试, 失败换下一个。
东财: push2his kline, fqt=0 不复权, 按年分块避免单次返回过大。
中证: index-perf 区间左闭右开(endDate 当日不返回) → 调用方顺延 2 天。
"""

from __future__ import annotations

import json
import time
import urllib.request
from datetime import datetime, timedelta
from typing import Any

from quad.config import (
    CHUNK_LIMIT,
    CHUNK_NATURAL_DAYS,
    CS_INDEX_URL,
    EM_KLINE_URL,
    FETCH_SLEEP_SEC,
    HTTP_TIMEOUT_SEC,
    TENCENT_URLS,
)


def get_json(url: str, retries: int = 3) -> Any:
    last: Exception | None = None
    for i in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT_SEC) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as e:
            last = e
            time.sleep(0.8 + i)
    raise RuntimeError(f"GET failed {url[:90]}: {last}")


def chunks(start: str, end: str) -> list[tuple[str, str]]:
    cur, stop = datetime.strptime(start, "%Y-%m-%d"), datetime.strptime(end, "%Y-%m-%d")
    out = []
    while cur <= stop:
        hi = min(cur + timedelta(days=CHUNK_NATURAL_DAYS), stop)
        out.append((cur.strftime("%Y-%m-%d"), hi.strftime("%Y-%m-%d")))
        cur = hi + timedelta(days=1)
    return out


def fetch_tencent(symbol: str, start: str, end: str, fq: str) -> dict[str, list[float]]:
    """腾讯日K: {date: [open, close, high, low, volume]}; fq='' 原始价 / 'hfq' 后复权。"""
    rows: dict[str, list[float]] = {}
    for a, b in chunks(start, end):
        for tpl in TENCENT_URLS:
            url = tpl.format(symbol=symbol, start=a, end=b, limit=CHUNK_LIMIT, fq=fq)
            try:
                data = get_json(url).get("data", {}).get(symbol, {})
                seq = data.get(f"{fq}day") or data.get("day") or []
            except Exception:  # noqa: S112 - 镜像源失败直接换下一个, 无需日志噪声
                continue
            for r in seq:
                try:
                    rows[r[0]] = [
                        float(r[1]),
                        float(r[2]),
                        float(r[3]),
                        float(r[4]),
                        float(r[5]) if len(r) > 5 and r[5] else 0.0,
                    ]
                except (TypeError, ValueError):
                    continue
            break
        time.sleep(FETCH_SLEEP_SEC)
    return rows


def _em_secid(symbol: str) -> str:
    """腾讯代码/纯代码 → 东财 secid: 沪市(6/9/5)→1., 深市→0., 已带前缀则原样返回。"""
    if "." in symbol:
        return symbol
    code = symbol[2:] if symbol[:2] in ("sh", "sz") else symbol
    return ("1." if code.startswith(("6", "9", "5")) else "0.") + code


def fetch_em_closes(secid: str, start: str, end: str) -> dict[str, float]:
    """东财日K收盘(不复权): 用于与腾讯交叉校验, 也用于 399673(创业板50, 非中证指数)。"""
    out: dict[str, float] = {}
    sec = _em_secid(secid)
    for a, b in chunks(start, end):
        url = EM_KLINE_URL.format(secid=sec, beg=a.replace("-", ""), end=b.replace("-", ""))
        try:
            klines = (get_json(url).get("data") or {}).get("klines") or []
        except Exception:
            klines = []
        for line in klines:
            parts = line.split(",")
            if len(parts) >= 2:
                try:
                    out[parts[0]] = float(parts[1])
                except ValueError:
                    continue
        time.sleep(FETCH_SLEEP_SEC)
    return out


def fetch_cs_closes(code: str, start: str, end: str) -> dict[str, float]:
    """中证官网指数收盘(按块查询, end 顺延 2 天规避左闭右开)。"""
    out: dict[str, float] = {}
    for a, b in chunks(start, end):
        hi = (datetime.strptime(b, "%Y-%m-%d") + timedelta(days=2)).strftime("%Y%m%d")
        url = f"{CS_INDEX_URL}?indexCode={code}&startDate={a.replace('-', '')}&endDate={hi}"
        try:
            data = get_json(url).get("data") or []
        except Exception:
            data = []
        for r in data:
            td = r.get("tradeDate") or ""
            if len(td) == 8 and r.get("close") is not None:
                out[f"{td[:4]}-{td[4:6]}-{td[6:]}"] = float(r["close"])
        time.sleep(FETCH_SLEEP_SEC)
    return out


def fetch_sina_closes(symbol: str, datalen: int = 1023) -> dict[str, float]:
    """新浪日K收盘(仅最近 datalen 根, 上限 ~1023): 东财限流时的备用比价源。"""
    url = (
        "https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/CN_MarketData.getKLineData"
        f"?symbol={symbol}&scale=240&ma=no&datalen={datalen}"
    )
    try:
        rows = get_json(url)
    except Exception:
        return {}
    out: dict[str, float] = {}
    for r in rows or []:
        try:
            out[str(r["day"])[:10]] = float(r["close"])
        except (KeyError, TypeError, ValueError):
            continue
    return out


def fetch_alt_closes(symbol: str, start: str, end: str) -> tuple[dict[str, float], str]:
    """第二价格源(用于与腾讯交叉校验): 东财优先, 并与新浪近 ~1023 日合并补覆盖。

    东财常限流/部分失败(只给近几个月), 单用会造成审计覆盖不足; 合并后同日以东财为准。
    源名只写用到的源, 具体覆盖面由审计表的 em_compared 字段如实展示。
    """
    em = fetch_em_closes(symbol, start, end)
    sina = fetch_sina_closes(symbol)
    merged: dict[str, float] = {**sina, **em}
    if len(merged) >= 500:
        return merged, "东财+新浪" if (em and sina) else ("东财" if em else "新浪")
    return merged, "未取到" if not merged else "东财+新浪"


def fetch_index_closes(inst: dict, start: str, end: str) -> tuple[dict[str, float], str]:
    """按标的取跟踪指数: 中证指数走官网; 创业板50(399673, 国证)按 东财→新浪→腾讯 退级。"""
    if not inst["index_code"].startswith("399"):
        return fetch_cs_closes(inst["index_code"], start, end), "中证官网"
    em = fetch_em_closes("0." + inst["index_code"], start, end)
    if len(em) >= 500:
        return em, "东财"
    sina = fetch_sina_closes(("sz" if inst["symbol"].startswith("sz") else "sh") + inst["index_code"])
    if len(sina) >= 500:
        return sina, "新浪(近约4年)"
    tx = fetch_tencent("sz" + inst["index_code"], start, end, "")
    return {k: v[1] for k, v in tx.items()}, "腾讯指数(备用)"
