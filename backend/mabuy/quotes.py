from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

from mabuy.config import (
    CHUNK_LIMIT,
    CHUNK_NATURAL_DAYS,
    FETCH_SLEEP_SEC,
    FUND_PZ_URL,
    INSTRUMENTS,
    TENCENT_MIRRORS,
)

CST = timezone(timedelta(hours=8))  # 天天基金时间戳为北京时间零点
HTTP_TIMEOUT = 20
_BY_CODE = {i["code"]: i for i in INSTRUMENTS}


# ---------------------------------------------------------------- 通用请求
def _get_json(url: str, referer: str | None = None) -> dict | list | None:
    headers = {"User-Agent": "Mozilla/5.0"}
    if referer:
        headers["Referer"] = referer
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"[MABUY] GET 失败 {url[:90]}...: {type(e).__name__}: {e}")
        return None


def _windows(start: str, end: str) -> list[tuple[str, str]]:
    s = datetime.strptime(start, "%Y-%m-%d")
    e = datetime.strptime(end, "%Y-%m-%d")
    out = []
    while s <= e:
        we = min(s + timedelta(days=CHUNK_NATURAL_DAYS), e)
        out.append((s.strftime("%Y-%m-%d"), we.strftime("%Y-%m-%d")))
        s = we + timedelta(days=1)
    return out


# ---------------------------------------------------------------- 腾讯(ETF)
def fetch_tencent(symbol: str, fq: str, start: str, end: str) -> list[dict]:
    """分块拉取腾讯日K(多镜像轮换); fq: bfq=不复权 / qfq=前复权(减法)。"""
    merged: list[list] = []
    mirror_i = 0
    for ws, we in _windows(start, end):
        rows: list[list] = []
        for attempt in range(len(TENCENT_MIRRORS) * 2):
            url = TENCENT_MIRRORS[mirror_i % len(TENCENT_MIRRORS)].format(
                symbol=symbol, start=ws, end=we, limit=CHUNK_LIMIT, fq=fq
            )
            data = _get_json(url)
            if isinstance(data, dict) and isinstance(data.get("data"), dict):
                node = data.get("data", {}).get(symbol, {})
                if not isinstance(node, dict):
                    node = {}
                key = {"qfq": "qfqday", "bfq": "day"}.get(fq, "day")
                # 严格键匹配, 禁止静默回退到 day 键(raw 冒充复权)
                # 前复权序列不能冒充实际成交价，缺少请求的价格口径时显式留空。
                raw_rows = node.get(key)
                rows = (
                    [
                        r
                        for r in raw_rows
                        if isinstance(r, list) and len(r) >= 6 and isinstance(r[0], str) and ws <= r[0] <= we
                    ]
                    if isinstance(raw_rows, list)
                    else []
                )
                if rows or (data.get("code") == 0 and data.get("data")):
                    break  # 成功或"上市前空窗口"(合法)
            mirror_i += 1
            time.sleep(0.6 * (attempt + 1))
        merged.extend(rows)
        time.sleep(FETCH_SLEEP_SEC)
    seen: set[str] = set()
    out = []
    for r in sorted(merged, key=lambda x: x[0]):
        if len(r) < 6 or r[0] in seen:
            continue
        seen.add(r[0])
        out.append(
            {
                "date": r[0],
                "open": float(r[1]),
                "close": float(r[2]),
                "high": float(r[3]),
                "low": float(r[4]),
                "volume": float(r[5]),
            }
        )
    return out


def fetch_fund_dividends(code: str) -> tuple[dict[str, float], float]:
    """天天基金: 由(累计净值 - 单位净值)跳变反推每份分红(4 位精度)。

    返回 (除息日→dps, 累计差额)。老基金该序列可能不可靠(510880 累计差为负、
    2166 个伪跳变), 由 _pick_dps 用门控决定是否采用。
    """
    url = FUND_PZ_URL.format(code=code)
    src_txt = None
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0", "Referer": f"https://fund.eastmoney.com/{code}.html"}
    )
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            src_txt = resp.read().decode("utf-8", errors="ignore")
    except Exception as e:
        print(f"[MABUY] 天天基金 {code} 不可达: {type(e).__name__}")
        return {}, 0.0
    if not src_txt:
        return {}, 0.0
    try:
        nav_match = re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", src_txt, re.DOTALL)
        cumulative_match = re.search(r"Data_ACWorthTrend\s*=\s*(\[.*?\]);", src_txt, re.DOTALL)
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


def _derive_dividends(
    raw: list[dict], qfq: list[dict], nav_divs: dict[str, float], nav_total: float
) -> tuple[list[dict], list[str]]:
    """由 D = raw - qfq 的阶梯下降反推除息日与 dps; 金额源按门控择优。"""
    notes: list[str] = []
    if len(raw) != len(qfq) or not raw:
        return [], ["qfq/raw 长度不一致, 无法反推分红"]
    D = [r["close"] - q["close"] for r, q in zip(raw, qfq)]
    tx = [(raw[i]["date"], round(D[i - 1] - D[i], 4)) for i in range(1, len(raw)) if D[i - 1] - D[i] > 5e-4]
    tx_total = sum(v for _, v in tx)
    tx_dates = {d for d, _ in tx}
    use_nav = bool(
        tx_total > 0 and nav_total > 0 and abs(nav_total - tx_total) / tx_total < 0.05 and tx_dates <= set(nav_divs)
    )
    notes.append(
        f"分红金额源={'天天基金(4位精度)' if use_nav else '腾讯隐含(3位精度)'}: "
        f"天天基金累计 {nav_total:.4f} vs 腾讯累计 {tx_total:.4f}"
        + ("" if use_nav else "(天天基金累计净值序列不可靠或未覆盖, 回退腾讯值)")
    )
    divs = []
    for d0, dps_tx in tx:
        i = next(k for k, r in enumerate(raw) if r["date"] == d0)
        prev = raw[i - 1]["close"]
        dps = nav_divs.get(d0, dps_tx) if use_nav else dps_tx
        if dps >= prev * 0.5:
            notes.append(f"{d0} dps={dps} 相对前收 {prev} 过大(>50%), 丢弃")
            continue
        divs.append(
            {
                "date": d0,
                "dps": dps,
                "dps_tencent": dps_tx,
                "prev_close": prev,
                "src": "天天基金" if (use_nav and d0 in nav_divs) else "腾讯隐含",
            }
        )
    return divs, notes
