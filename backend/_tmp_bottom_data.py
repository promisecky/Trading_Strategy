from __future__ import annotations

import json
import os
import time
import urllib.request

CACHE = "/tmp/bottom_cross_cache.json"
CACHE_DIR = "/tmp/bottom_cross_parts"
CS_URL = "https://www.csindex.com.cn/csindex-home/perf/index-perf"
CS_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.csindex.com.cn/",
}
SW_URL = "https://www.swsresearch.com/insWechatSw/fundIndex/getFundKChartData"
# 出口策略: 直连优先(官网限流解封后直连最稳), 403/网络失败时走 SS 代理换出口
PROXY_ADDR = os.environ.get("SSE_PROXY_ADDR", "127.0.0.1:1089")
_opener_proxy = urllib.request.build_opener(
    urllib.request.ProxyHandler({"http": f"http://{PROXY_ADDR}", "https": f"http://{PROXY_ADDR}"})
)
_opener_direct = urllib.request.build_opener()


# ---------------------------------------------------------------- fetch
def _csindex(code: str, start: str, end: str) -> list[dict]:
    url = f"{CS_URL}?indexCode={code}&startDate={start}&endDate={end}"
    req = urllib.request.Request(url, headers=CS_HEADERS)
    last_err = None
    for opener in (_opener_direct, _opener_proxy):
        try:
            with opener.open(req, timeout=30) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as ex:
            last_err = ex
    else:
        if last_err is None:
            raise RuntimeError("没有可用的行情源")
        raise last_err
    rows = []
    for r in data.get("data") or []:
        td = r["tradeDate"]
        rows.append(
            {
                "date": f"{td[:4]}-{td[4:6]}-{td[6:]}",
                "close": r.get("close"),
                "chg_pct": r.get("changePct"),
            }
        )
    return rows


def fetch_csindex_full(code: str, start_year: int = 2005) -> list[dict]:
    """按年分块拉取, 单年结果即时落盘(限流后可续传); 403 退避重试。

    官网接口区间为左闭右开: endDate 当日不返回, 故每块取到次年 01-02
    (多出的次年元旦重复行后续按交易日历过滤), 保证 12-31 交易日不丢。
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    out: list[dict] = []
    y = start_year
    now_y = time.localtime().tm_year
    while y <= now_y:
        pf = f"{CACHE_DIR}/{code}_{y}_v2.json"
        if os.path.exists(pf):
            with open(pf, encoding="utf-8") as f:
                rows = json.load(f)
        else:
            s, e = f"{y}0101", f"{y + 1}0102"
            rows = None
            for attempt in range(6):
                try:
                    rows = _csindex(code, s, e)
                    break
                except Exception as ex:
                    wait = 8 * (attempt + 1)
                    print(f"  retry {code} {y} ({attempt + 1}/6, sleep {wait}s): {ex}")
                    time.sleep(wait)
            if rows is None:
                raise RuntimeError(f"csindex {code} {y} failed")
            with open(pf, "w", encoding="utf-8") as f:
                json.dump(rows, f)
            time.sleep(1.5)
        out.extend(rows)
        print(f"  [csindex] {code} {y}: {len(rows)} 行", flush=True)
        y += 1
    seen = set()
    dedup = []
    for row in out:
        if row["date"] not in seen:
            seen.add(row["date"])
            dedup.append(row)
    return sorted(dedup, key=lambda x: x["date"])


def fetch_sw_fund_index(code: str = "807240") -> list[dict]:
    """申万基金指数日K(证书链不全, 需跳过校验; 仅读公开指数点位)。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    pf = f"{CACHE_DIR}/sw_{code}.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return json.load(f)
    import requests
    import urllib3

    urllib3.disable_warnings()
    r = requests.post(
        SW_URL,
        json={"swIndexCode": code, "type": "DAY"},
        headers={"User-Agent": "Mozilla/5.0"},
        verify=False,
        timeout=60,
    )
    rows = []
    for d in r.json().get("data") or []:
        rows.append(
            {
                "date": d["bargaindate"][:10],
                "close": float(d["closeindex"]),
                "chg_pct": float(d.get("markup") or 0.0),
            }
        )
    rows = sorted(rows, key=lambda x: x["date"])
    with open(pf, "w", encoding="utf-8") as f:
        json.dump(rows, f)
    return rows


def fetch_cbond_wealth() -> list[dict] | None:
    """中债-综合指数(财富): 纯债下界代理。akshare 慢, 失败返回 None。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    pf = f"{CACHE_DIR}/cbond_wealth.json"
    if os.path.exists(pf):
        with open(pf, encoding="utf-8") as f:
            return json.load(f)
    try:
        import akshare as ak

        df = ak.bond_composite_index_cbond(indicator="财富", period="总值")
        rows: list[dict] = []
        for _, r in df.iterrows():
            dt = str(r.iloc[0])[:10]
            v = r.iloc[1]
            try:
                rows.append({"date": dt, "close": float(v)})
            except (TypeError, ValueError):
                continue
        rows.sort(key=lambda x: x["date"])
        if rows:
            with open(pf, "w", encoding="utf-8") as f:
                json.dump(rows, f)
        return rows or None
    except Exception as ex:
        print(f"  [cbond] 失败: {ex}")
        return None


def load() -> dict:
    if os.path.exists(CACHE):
        with open(CACHE, encoding="utf-8") as f:
            return json.load(f)
    print("== 拉取 H00300 (中证官网, 代理出口) ==")
    tr = fetch_csindex_full("H00300", 2005)
    # 价格指数走腾讯K线(独立源, 与官网 TR 形成双源交叉验证; 代理节点不稳时不受阻)
    print("== 拉取 000300 价格指数 (腾讯) ==")
    from base.fetch.kline import fetch_kline

    today = time.strftime("%Y-%m-%d")
    px = fetch_kline("000300", start_date="2005-01-01", end_date=today, fq="bfq")
    print(f"  [tencent] 000300: {len(px)} 行")
    print("== 拉取 申万807240(二级债基类别) ==")
    sw = fetch_sw_fund_index("807240")
    print("== 拉取 中债综合财富(可选) ==")
    cb = fetch_cbond_wealth()
    # 交易日历以腾讯 000300 为基准(独立源): 过滤官网假日重复行(元旦/端午等)
    cal = {r["date"] for r in px}
    n_tr0, n_sw0 = len(tr), len(sw)
    tr = [r for r in tr if r["date"] in cal]
    sw = [r for r in sw if r["date"] in cal]
    print(f"[过滤] H00300 {n_tr0}->{len(tr)} 行, SW807240 {n_sw0}->{len(sw)} 行 (非交易日剔除)")
    data = {"h00300": tr, "px000300": px, "sw807240": sw, "cbond": cb}
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(data, f)
    print(f"缓存写入 {CACHE}")
    return data


# ---------------------------------------------------------------- validate
