"""寻底策略抓取层: H00300(中证官网, 直连优先/SS代理兜底) + 807240(申万, 单请求全量)。

官网接口两个已验证的坑(见 _tmp_bottom_cross.py 验证记录):
- 区间左闭右开: endDate 当日不返回 → 增量窗口 end 取 today+2 天;
- 假日(元旦/端午等)插入与下一交易日同值的重复行 → 按共享交易日历过滤。
申万接口证书链不全需 verify=False(仅读公开指数点位, 无敏感操作)。
"""

from __future__ import annotations

import json
import os
import time
import urllib.request
from datetime import datetime, timedelta

from base.store.calendar_repo import get_trade_days, is_trading_day
from bottom import store
from bottom.config import BOND_CODE, CS_URL, EQ_CODE, SEED_START_YEAR, SW_URL

_PROXY_ADDR = os.environ.get("SSE_PROXY_ADDR", "127.0.0.1:1089")
_OPENER_PROXY = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": f"http://{_PROXY_ADDR}", "https": f"http://{_PROXY_ADDR}"})
)
_OPENER_DIRECT = urllib.request.build_opener()
_CS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.csindex.com.cn/",
}


def _csindex_range(start: str, end: str, retries: int = 4) -> list[dict]:
    """官网区间查询(左闭右开); 直连失败/403 退避后走代理。"""
    url = f"{CS_URL}?indexCode={EQ_CODE}&startDate={start}&endDate={end}"
    last_err: Exception | None = None
    for attempt in range(retries):
        for opener in (_OPENER_DIRECT, _OPENER_PROXY):
            try:
                req = urllib.request.Request(url, headers=_CS_HEADERS)
                with opener.open(req, timeout=30) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                return data.get("data") or []
            except Exception as e:
                last_err = e
        time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"csindex {EQ_CODE} {start}~{end} failed: {last_err}")


def fetch_eq_rows(start: str, end: str) -> list[tuple[str, float, None]]:
    """[start, end] 权益线增量; 按交易日历过滤假日重复行; 按年分块避限流。"""
    out: list[tuple[str, float, None]] = []
    cal = set(get_trade_days(start, end)) or {d for d in _iter_days(start, end) if is_trading_day(d)}
    cur = datetime.strptime(start, "%Y-%m-%d")
    end_dt = datetime.strptime(end, "%Y-%m-%d")
    while cur <= end_dt:
        chunk_end = min(datetime(cur.year + 1, 1, 2), end_dt + timedelta(days=2))
        rows = _csindex_range(cur.strftime("%Y%m%d"), chunk_end.strftime("%Y%m%d"))
        for r in rows:
            td = r["tradeDate"]
            d = f"{td[:4]}-{td[4:6]}-{td[6:]}"
            if d in cal and r.get("close") is not None:
                out.append((d, float(r["close"]), None))
        cur = chunk_end
        time.sleep(1.0)
    seen: set[str] = set()
    dedup = []
    for item in out:
        if item[0] not in seen:
            seen.add(item[0])
            dedup.append(item)
    return sorted(dedup, key=lambda x: x[0])


def _iter_days(start: str, end: str) -> list[str]:
    cur = datetime.strptime(start, "%Y-%m-%d")
    end_dt = datetime.strptime(end, "%Y-%m-%d")
    out = []
    while cur <= end_dt:
        out.append(cur.strftime("%Y-%m-%d"))
        cur += timedelta(days=1)
    return out


def fetch_bond_rows() -> list[tuple[str, None, float]]:
    """申万 807240 全量日K(单请求); 按交易日历过滤。"""
    import requests
    import urllib3

    urllib3.disable_warnings()
    r = requests.post(
        SW_URL,
        json={"swIndexCode": BOND_CODE, "type": "DAY"},
        headers={"User-Agent": "Mozilla/5.0"},
        verify=False,
        timeout=60,
    )
    cal = set(get_trade_days())
    rows: list[tuple[str, None, float]] = []
    for d in r.json().get("data") or []:
        date = d["bargaindate"][:10]
        if (not cal or date in cal) and d.get("closeindex"):
            rows.append((date, None, float(d["closeindex"])))
    return sorted(rows, key=lambda x: x[0])


def job_bottom_update() -> dict:
    """增量更新双指数(定时/手动共用); 幂等可重入。"""
    today = datetime.now().strftime("%Y-%m-%d")
    eq_last = store.last_date("eq_close")
    eq_start = eq_last or f"{SEED_START_YEAR}-01-01"
    if eq_last:
        # 重叠 5 天: 官网偶发修正/缺日可自愈
        eq_start = (datetime.strptime(eq_last, "%Y-%m-%d") - timedelta(days=5)).strftime("%Y-%m-%d")
    eq_rows = fetch_eq_rows(eq_start, today)
    n_eq = store.upsert_index(eq_rows)
    bond_rows = fetch_bond_rows()
    n_bond = store.upsert_index(bond_rows)
    store.set_meta("last_update", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return {
        "eq_rows": n_eq,
        "bond_rows": n_bond,
        "eq_last": store.last_date("eq_close"),
        "bond_last": store.last_date("bond_close"),
    }


def task_bottom_daily_update() -> dict:
    try:
        res = job_bottom_update()
        print(f"[bottom] daily update: eq {res['eq_rows']} 行, bond {res['bond_rows']} 行, eq_last={res['eq_last']}")
        return {"ok": True, **res}
    except Exception as e:
        print(f"[bottom] daily update failed: {type(e).__name__} {e}")
        return {"ok": False, "error": f"{type(e).__name__} {e}"}


def task_bottom_freshness_guard() -> dict:
    """新鲜度巡检: 落后于最近交易日即追更(16:40 日更失败的兜底)。"""
    today = datetime.now().strftime("%Y-%m-%d")
    trading_days = get_trade_days(None, today)
    if not trading_days:
        return {"fresh": True, "reason": "no calendar"}
    last_td = trading_days[-1]
    eq_last = store.last_date("eq_close")
    if eq_last and eq_last >= last_td:
        return {"fresh": True, "eq_last": eq_last, "last_trading_day": last_td}
    res = task_bottom_daily_update()
    return {"fresh": False, "catchup": res}
