# mypy: ignore-errors
"""寻底策略验证实验: 沪深300全收益(H00300) 跌破 二级债基指数 → 买点。

独立实验脚本(不碰生产代码)。流程:
  1) 拉数: H00300/000300 中证官网; 二级债基代理=申万宏源债券增强基金指数 807240
     (二级债基类别指数, 2006-12-29 起, 与万得 885007.WI 同口径类别);
     备选代理: 中债-综合指数(财富) 纯债下界。
  2) 数据验证: 交易日对齐/涨跌幅自洽/全收益-价格指数比平滑性/缺口检查。
  3) 信号: 归一化(同基日)后 eq < bond 状态翻转(跌破)为事件; 防 whipsaw 确认天数可选。
  4) 事件研究: 各事件前瞻 20/60/120/250/500 日收益、250 日内最大不利偏移。
用法: .venv/bin/python backend/_tmp_bottom_cross.py [stage]
  stage: fetch / validate / events (默认全跑)
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
import ssl

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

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
        except Exception as ex:  # noqa: BLE001
            last_err = ex
    else:
        raise last_err
    rows = []
    for r in (data.get("data") or []):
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
                except Exception as ex:  # noqa: BLE001
                    wait = 8 * (attempt + 1)
                    print(f"  retry {code} {y} ({attempt+1}/6, sleep {wait}s): {ex}")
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
    dedup = [r for r in out if not (r["date"] in seen or seen.add(r["date"]))]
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
        SW_URL, json={"swIndexCode": code, "type": "DAY"},
        headers={"User-Agent": "Mozilla/5.0"}, verify=False, timeout=60,
    )
    rows = []
    for d in (r.json().get("data") or []):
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
        rows = []
        for _, r in df.iterrows():
            dt = str(r.iloc[0])[:10]
            v = r.iloc[1]
            try:
                rows.append({"date": dt, "close": float(v)})
            except (TypeError, ValueError):
                continue
        rows = sorted(rows, key=lambda x: x["date"]) or None
        if rows:
            with open(pf, "w", encoding="utf-8") as f:
                json.dump(rows, f)
        return rows
    except Exception as ex:  # noqa: BLE001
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
def validate(data: dict) -> None:
    tr, px, sw = data["h00300"], data["px000300"], data["sw807240"]
    print("\n== 数据验证 ==")
    print(f"H00300: {tr[0]['date']} ~ {tr[-1]['date']}  {len(tr)} 行")
    print(f"000300: {px[0]['date']} ~ {px[-1]['date']}  {len(px)} 行")
    print(f"SW807240: {sw[0]['date']} ~ {sw[-1]['date']}  {len(sw)} 行")

    # 1) 日期集合一致: H00300(官网) vs 000300(腾讯) 双源交叉
    d_tr = [r["date"] for r in tr]
    d_px = [r["date"] for r in px]
    print(f"[V1] H00300(官网)/000300(腾讯) 日期集合一致: {d_tr == d_px} "
          f"(差集 {len(set(d_tr) ^ set(d_px))} 天: {sorted(set(d_tr) ^ set(d_px))[:6]})")

    # 2) 年度行数(交易日 240~245)
    from collections import Counter
    cy = Counter(d[:4] for d in d_tr)
    bad_y = {y: n for y, n in sorted(cy.items()) if not (235 <= n <= 245)}
    print(f"[V2] 年度交易日数异常(235~245外): {bad_y or '无'}")

    # 3) changePct 与 close 比值自洽(容差 0.02pp, 官方四舍五入2位)
    bad = 0
    for i in range(1, len(tr)):
        if tr[i]["close"] and tr[i - 1]["close"] and tr[i]["chg_pct"] is not None:
            calc = (tr[i]["close"] / tr[i - 1]["close"] - 1) * 100
            if abs(calc - tr[i]["chg_pct"]) > 0.02:
                bad += 1
                if bad <= 5:
                    print(f"    chg不一致 {tr[i]['date']} calc={calc:.3f} api={tr[i]['chg_pct']}")
    print(f"[V3] H00300 涨跌幅自洽: 不一致 {bad} 行")

    # 4) 全收益/价格指数比: 应单调不减(日增=当日分红再投资);
    #    双源价格有舍入/早期重建噪声, 故区分 >0.05% 的真实违反与噪声
    m = {r["date"]: r["close"] for r in px if r["close"]}
    ratio_prev, jumps, drops, hard = None, 0, 0, 0
    for r in tr:
        p = m.get(r["date"])
        if not p or not r["close"]:
            continue
        ratio = r["close"] / p
        if ratio_prev is not None:
            d = ratio / ratio_prev - 1
            if d < -1e-9:
                drops += 1
                if d < -0.0005:
                    hard += 1
                    print(f"    比率真实回落>0.05%: {r['date']} {d*100:.3f}%")
            if d > 0.01:
                jumps += 1
                print(f"    分红尖峰>1%: {r['date']} {d*100:.2f}%")
        ratio_prev = ratio
    print(f"[V4] TR/腾讯价格比: 噪声回落 {drops} 次(其中>0.05% 真实违反 {hard} 次), "
          f">1%尖峰 {jumps} 次, 累计比 {ratio_prev:.4f}")
    # 4b) 2005-2006 用官网价格严格对照(缓存件 000300_2005/2006_v2 若存在)
    off = []
    for yy in (2005, 2006):
        pf = f"{CACHE_DIR}/000300_{yy}_v2.json"
        if os.path.exists(pf):
            with open(pf, encoding="utf-8") as f:
                off.extend(json.load(f))
    if off:
        om = {r["date"]: r["close"] for r in off if r.get("close")}
        rp, viol = None, 0
        for r in tr:
            p = om.get(r["date"])
            if not p or not r["close"]:
                continue
            ratio = r["close"] / p
            if rp is not None and ratio < rp - 1e-12:
                viol += 1
            rp = ratio
        print(f"[V4b] TR/官网价格比(2005-2006): 回落 {viol} 次 (应=0)")

    # 5) SW807240: 日期⊆官方日历; 缺口; markup 自洽
    cal = set(d_tr)
    outside = [r["date"] for r in sw if r["date"] not in cal]
    print(f"[V5] SW807240 非交易日行数: {len(outside)} {outside[:5]}")
    sw_idx = [r for r in sw if r["date"] in cal]
    posmap = {d: i for i, d in enumerate(d_tr)}
    order = [posmap[r["date"]] for r in sw_idx]
    gaps = [b - a for a, b in zip(order, order[1:]) if b - a > 1]
    from collections import Counter as C2
    gc = C2(gaps)
    print(f"[V6] SW807240 相对官方日历缺口(交易日): {dict(gc) or '无'}")
    badm = 0
    for i in range(1, len(sw)):
        calc = (sw[i]["close"] / sw[i - 1]["close"] - 1) * 100
        if abs(calc - sw[i]["chg_pct"]) > 0.02:
            badm += 1
    print(f"[V7] SW807240 markup自洽: 不一致 {badm} 行")

    # 6) 年度收益对照表(与公开二级债基均值 eyeball)
    print("[V8] 年度收益%:  H00300TR   SW807240")
    years = sorted({d[:4] for d in d_tr} | {r["date"][:4] for r in sw})
    trm = {r["date"]: r["close"] for r in tr}
    swm = {r["date"]: r["close"] for r in sw}
    for y in years:
        def yr_ret(m_: dict, yy: str) -> float | None:
            ds = sorted(d for d in m_ if d[:4] == yy)
            prev = sorted(d for d in m_ if d < f"{yy}-01-01")
            if not ds or not prev:
                return None
            return (m_[ds[-1]] / m_[prev[-1]] - 1) * 100
        a, b = yr_ret(trm, y), yr_ret(swm, y)
        sa = "     n/a" if a is None else f"{a:8.2f}"
        sb = "     n/a" if b is None else f"{b:8.2f}"
        print(f"     {y}: {sa} {sb}")


# ---------------------------------------------------------------- signal & backtest
TRADING_DAYS_PER_YEAR = 243.5
IDLE_YIELD = 0.02  # 空仓现金年化(货代代理)


def build_norm(data: dict, base: str, bond_key: str = "sw807240", drift: float = 0.0):
    """同基日归一化: eq=H00300, bond=代理线(可选年化漂移 drift 做敏感性)。
    返回 (dates, eq, bond) 仅含共同交易日且 >= base。"""
    trm = {r["date"]: r["close"] for r in data["h00300"]}
    bm = {r["date"]: r["close"] for r in data[bond_key]}
    dates = sorted(set(trm) & set(bm))
    dates = [d for d in dates if d >= base]
    i0 = dates.index(base) if base in dates else 0
    eb, bb = trm[dates[i0]], bm[dates[i0]]
    eq, bond = [], []
    for k, d in enumerate(dates):
        eq.append(trm[d] / eb)
        # 漂移敏感性: 给债线叠加 (1+drift)^(k/243.5)
        bond.append(bm[d] / bb * (1 + drift) ** (k / TRADING_DAYS_PER_YEAR))
    return dates, eq, bond


def detect_events(dates, eq, bond, confirm: int = 1):
    """跌破事件: below 状态由 False 翻 True 且持续 confirm 天;
    信号日=确认窗口末日(收盘可知), 返回信号日下标列表。"""
    below = [e < b for e, b in zip(eq, bond)]
    events = []
    i = 0
    n = len(dates)
    while i < n:
        if below[i]:
            j = i
            while j < n and below[j] and j - i < confirm:
                j += 1
            if j - i >= confirm:
                events.append(j - 1)
            # 跳过本次 below 区间, 避免重复计数
            while i < n and below[i]:
                i += 1
        else:
            i += 1
    return events, below


def detect_episodes(dates, eq, bond, confirm: int = 3, gap: int = 20):
    """底部区(episode): below 持续 confirm 天开启; 区内允许 ≤gap 天的
    短暂反弹(above 间隔)合并为同一区; above 连续 >gap 天则区结束。
    返回 (episodes, below, tranches): episodes=[(start_i, end_i, [tranche_sig_i...])],
    tranches=区内每次重新跌破的信号日(含区首, confirm 后)。"""
    below = [e < b for e, b in zip(eq, bond)]
    n = len(dates)
    episodes = []
    tranches = []
    i = 0
    while i < n:
        if below[i]:
            j = i
            while j < n and below[j] and j - i < confirm:
                j += 1
            if j - i < confirm:
                i = j
                continue
            start = i
            seg_end = j - 1
            tr = [j - 1]
            k = j
            above_run = 0
            while k < n:
                if below[k]:
                    above_run = 0
                    if not tr or tr[-1] != k:
                        # 重新跌破(确认1天: 当日 below 且前日 above)才计 tranche
                        if k > 0 and not below[k - 1]:
                            tr.append(k)
                    seg_end = k
                else:
                    above_run += 1
                    if above_run > gap:
                        break
                k += 1
            episodes.append((start, seg_end, tr))
            tranches.extend(tr)
            i = k + 1
        else:
            i += 1
    return episodes, below, tranches


def fwd_stats(dates, eq, bond, below, sig_i, horizons=(20, 60, 120, 250, 500)):
    """单个事件的前瞻统计(以信号日收盘为基准, 未扣成本)。"""
    out = {}
    e0 = eq[sig_i]
    for h in horizons:
        k = sig_i + h
        out[f"f{h}"] = (eq[k] / e0 - 1) * 100 if k < len(eq) else None
    # 250 日内最大回撤(从信号日)
    peak, mdd = e0, 0.0
    for k in range(sig_i, min(sig_i + 250, len(eq))):
        peak = max(peak, eq[k])
        mdd = min(mdd, eq[k] / peak - 1)
    out["mdd250"] = mdd * 100
    # 恢复至债线上方所需交易日
    rec = None
    for k in range(sig_i + 1, len(eq)):
        if not below[k]:
            rec = k - sig_i
            break
    out["days_above"] = rec
    # 同期债基前瞻收益(250)
    k = sig_i + 250
    out["bond_f250"] = (bond[k] / bond[sig_i] - 1) * 100 if k < len(bond) else None
    return out


def run_portfolio(dates, eq, bond, below, events, rule: str, lag: int = 1,
                  start: str | None = None, alloc: float = 1 / 3,
                  above_run: list[int] | None = None, gap: int = 20,
                  idle: str = "cash"):
    """组合回测: 每事件投入当前权益的 alloc(上限可用现金)。
    idle="cash": 空仓现金吃 IDLE_YIELD; idle="bond": 底仓二级债基(吃债线日收益)。
    rule: HOLD250 / HOLD500 / EXIT_ABOVE / EXIT_EPISODE / TARGET30。
    返回 (metrics, trades, equity_curve)。"""
    n = len(dates)
    idx0 = 0
    if start:
        idx0 = next(i for i, d in enumerate(dates) if d >= start)
    cash = 1.0
    positions: list[dict] = []  # {units, entry, sig_i, entry_i}
    trades: list[dict] = []
    curve = []
    daily_r = IDLE_YIELD / TRADING_DAYS_PER_YEAR

    def equity_at(i):
        return cash + sum(p["units"] * eq[i] for p in positions)

    pending = []  # (entry_i, sig_i)
    for si in events:
        ei = si + lag
        if ei < n:
            pending.append((ei, si))
    pending.sort()
    pending = [p for p in pending if p[0] >= idx0]

    for i in range(idx0, n):
        # 1) 先结算当日到期的卖出(收盘价成交)
        keep = []
        for p in positions:
            sell_i = None
            if rule == "HOLD250" and i >= p["entry_i"] + 250:
                sell_i = i
            elif rule == "HOLD500" and i >= p["entry_i"] + 500:
                sell_i = i
            elif rule == "EXIT_ABOVE" and i > p["entry_i"] and not below[i]:
                sell_i = i
            elif (rule == "EXIT_EPISODE" and above_run is not None
                  and i > p["entry_i"] and above_run[i] >= gap):
                sell_i = i
            elif rule == "TARGET30" and eq[i] >= p["entry"] * 1.3:
                sell_i = i
            elif rule == "TARGET30" and i >= p["entry_i"] + 500:
                sell_i = i
            if sell_i is not None:
                cash += p["units"] * eq[i]
                trades.append({**p, "sell_date": dates[i], "sell": eq[i],
                               "ret_pct": (eq[i] / p["entry"] - 1) * 100})
            else:
                keep.append(p)
        positions = keep
        # 2) 当日入场(信号日+lag 收盘成交)
        while pending and pending[0][0] == i:
            ei, si = pending.pop(0)
            eqv = equity_at(i)
            invest = min(eqv * alloc, cash)
            if invest > 1e-9:
                units = invest / eq[i]
                cash -= invest
                positions.append({"units": units, "entry": eq[i], "sig_i": si,
                                  "entry_i": i, "sig_date": dates[si],
                                  "entry_date": dates[i]})
        # 3) 闲置资金计息(现金或债基底仓) + 记录
        cash *= (bond[i] / bond[i - 1]) if (idle == "bond" and i > 0) else (1 + daily_r)
        curve.append((dates[i], equity_at(i)))
    # 期末未平仓按最后收盘计浮盈
    final = curve[-1][1] if curve else 1.0
    yrs = (len(curve) / TRADING_DAYS_PER_YEAR) if curve else 1.0
    total = final - 1
    cagr = (final ** (1 / yrs) - 1) * 100 if yrs > 0 and final > 0 else 0.0
    rets = []
    for k in range(1, len(curve)):
        rets.append(curve[k][1] / curve[k - 1][1] - 1)
    import statistics as st

    vol = st.pstdev(rets) * (TRADING_DAYS_PER_YEAR ** 0.5) * 100 if rets else 0.0
    sharpe = ((sum(rets) / len(rets) - daily_r) / st.pstdev(rets) * (TRADING_DAYS_PER_YEAR ** 0.5)) if rets and st.pstdev(rets) > 0 else 0.0
    peak, mdd = curve[0][1], 0.0
    for _, v in curve:
        peak = max(peak, v)
        mdd = min(mdd, v / peak - 1)
    closed = [t for t in trades if "ret_pct" in t]
    wins = sum(1 for t in closed if t["ret_pct"] > 0)
    metrics = {
        "total_pct": total * 100,
        "cagr_pct": cagr,
        "vol_pct": vol,
        "sharpe": sharpe,
        "maxdd_pct": mdd * 100,
        "calmar": cagr / abs(mdd * 100) if mdd < 0 else 0.0,
        "rounds": len(closed),
        "win_pct": wins / len(closed) * 100 if closed else 0.0,
        "open": len(positions),
    }
    return metrics, trades, curve


def bh_metrics(dates, series, start: str) -> dict:
    idx0 = next(i for i, d in enumerate(dates) if d >= start)
    v = series[-1] / series[idx0]
    yrs = (len(dates) - idx0) / TRADING_DAYS_PER_YEAR
    rets = [series[k] / series[k - 1] - 1 for k in range(idx0 + 1, len(series))]
    import statistics as st

    peak, mdd = series[idx0], 0.0
    for k in range(idx0, len(series)):
        peak = max(peak, series[k])
        mdd = min(mdd, series[k] / peak - 1)
    return {
        "total_pct": (v - 1) * 100,
        "cagr_pct": (v ** (1 / yrs) - 1) * 100,
        "vol_pct": st.pstdev(rets) * (TRADING_DAYS_PER_YEAR ** 0.5) * 100,
        "sharpe": (st.mean(rets) / st.pstdev(rets)) * (TRADING_DAYS_PER_YEAR ** 0.5) if st.pstdev(rets) > 0 else 0,
        "maxdd_pct": mdd * 100,
    }


def show_m(tag: str, m: dict) -> None:
    print(f"  {tag:<26} 累计{m['total_pct']:>8.1f}% 年化{m['cagr_pct']:>6.2f}% 波动{m.get('vol_pct', 0):>6.2f}% "
          f"夏普{m['sharpe']:>5.2f} 回撤{m['maxdd_pct']:>7.2f}% 卡玛{m.get('calmar', 0):>5.2f} "
          f"往返{m.get('rounds', '-'):>3} 胜率{m.get('win_pct', 0):>5.1f}%")


BASE_DEFAULT = "2006-12-29"  # 申万债线首日=两线共同起点(对应用户图表的同基归一)


def run_analysis(data: dict, stage: str) -> None:
    last = min(data["h00300"][-1]["date"], data["sw807240"][-1]["date"])
    win_start = f"{int(last[:4]) - 10}{last[4:]}"  # 近10年窗口
    print(f"\n== 信号与回测 (最后共同日 {last}, 近10年窗口 {win_start} 起) ==")
    dates, eq, bond = build_norm(data, BASE_DEFAULT)
    episodes, below, tranches = detect_episodes(dates, eq, bond, confirm=3, gap=20)
    above_run = []
    run = 0
    for b in below:
        run = 0 if b else run + 1
        above_run.append(run)
    print(f"基日 {BASE_DEFAULT}: 底部区 {len(episodes)} 个 (confirm=3, gap=20), 区内加仓点共 {len(tranches)} 个")
    print("  区起        区终        交易日  加仓  区起ratio  f250    f500   mdd250")
    for st_i, en_i, tr in episodes:
        s = fwd_stats(dates, eq, bond, below, st_i, horizons=(250, 500))
        def f(x):
            return "   n/a" if x is None else f"{x:7.1f}"
        print(f"  {dates[st_i]}  {dates[en_i]}  {en_i - st_i + 1:>5}  {len(tr):>4}  "
              f"{eq[st_i]/bond[st_i]:8.3f}  {f(s['f250'])} {f(s['f500'])} {f(s['mdd250'])}")
    ep_starts = [tr[0] for _, _, tr in episodes]
    in_win = [i for i in ep_starts if dates[i] >= win_start]
    print(f"  近10年窗口内底部区 {len(in_win)} 个: {[dates[i] for i in in_win]}")

    if stage == "events":
        return
    print("\n== 组合回测 (近10年窗口, 每区投入1/3权益, 空仓现金2%年化, 未扣成本) ==")
    for rule in ("HOLD250", "HOLD500", "EXIT_EPISODE", "TARGET30"):
        m, trades, _ = run_portfolio(dates, eq, bond, below, ep_starts, rule, lag=1,
                                     start=win_start, above_run=above_run)
        show_m(f"区首买入 {rule}", m)
        for t in trades:
            print(f"      入 {t['entry_date']}  出 {t['sell_date']}  收益 {t['ret_pct']:+7.1f}%")
    m, trades, _ = run_portfolio(dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1,
                                 start=win_start, above_run=above_run)
    show_m("区内加仓(每跌破点1/3)", m)
    for t in trades:
        print(f"      入 {t['entry_date']}  出 {t['sell_date']}  收益 {t['ret_pct']:+7.1f}%")
    m, _, _ = run_portfolio(dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1,
                            start=win_start, above_run=above_run, idle="bond")
    show_m("区内加仓+二级债基底仓", m)
    print("  基线:")
    show_m("H00300TR 买入持有", bh_metrics(dates, eq, win_start))
    show_m("二级债基 买入持有", bh_metrics(dates, bond, win_start))
    show_m("60/40 静态(日再平衡)", bh_metrics(dates, [0.6 * a + 0.4 * b for a, b in zip(eq, bond)], win_start))

    print("\n== 全期(2007起, 上下文参考) ==")
    for rule in ("HOLD250", "EXIT_EPISODE"):
        m, _, _ = run_portfolio(dates, eq, bond, below, ep_starts, rule, lag=1,
                                start="2007-01-01", above_run=above_run)
        show_m(f"区首买入 {rule}", m)
    m, _, _ = run_portfolio(dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1,
                            start="2007-01-01", above_run=above_run)
    show_m("区内加仓", m)
    m, _, _ = run_portfolio(dates, eq, bond, below, tranches, "EXIT_EPISODE", lag=1,
                            start="2007-01-01", above_run=above_run, idle="bond")
    show_m("区内加仓+二级债基底仓", m)
    show_m("H00300TR 买入持有", bh_metrics(dates, eq, "2007-01-01"))

    print("\n== 对抗性敏感性 (近10年窗口, CAGR%) ==")
    print("  配置                                    区数  HOLD250  EXIT_EPISODE")

    def grid_row(tag, d2, e2, b2, confirm, gap, lag, entries="zone"):
        eps2, bl2, tr2 = detect_episodes(d2, e2, b2, confirm=confirm, gap=gap)
        ar2 = []
        r = 0
        for b in bl2:
            r = 0 if b else r + 1
            ar2.append(r)
        ent = [t[0] for _, _, t in eps2] if entries == "zone" else tr2
        r1 = run_portfolio(d2, e2, b2, bl2, ent, "HOLD250", lag=lag, start=win_start, above_run=ar2, gap=gap)[0]
        r2 = run_portfolio(d2, e2, b2, bl2, ent, "EXIT_EPISODE", lag=lag, start=win_start, above_run=ar2, gap=gap)[0]
        nw = sum(1 for i in ent if d2[i] >= win_start)
        print(f"  {tag:<38}  {nw:>4}  {r1['cagr_pct']:>7.2f}  {r2['cagr_pct']:>12.2f}")

    for base in (BASE_DEFAULT, "2009-12-31", "2012-12-31", "2015-12-31"):
        d2, e2, b2 = build_norm(data, base)
        grid_row(f"基日{base}", d2, e2, b2, 3, 20, 1)
    for drift in (-0.01, 0.0, 0.01):
        d2, e2, b2 = build_norm(data, BASE_DEFAULT, drift=drift)
        grid_row(f"债线漂移{drift:+.0%}/年", d2, e2, b2, 3, 20, 1)
    for confirm, gap in ((1, 20), (3, 20), (5, 20), (3, 10), (3, 40)):
        grid_row(f"confirm={confirm} gap={gap}", dates, eq, bond, confirm, gap, 1)
    for lag in (0, 1, 2):
        grid_row(f"执行滞后{lag}天", dates, eq, bond, 3, 20, lag)
    grid_row("区内加仓(每跌破点)", dates, eq, bond, 3, 20, 1, entries="tranche")
    for base in (BASE_DEFAULT, "2012-12-31", "2015-12-31"):
        d2, e2, b2 = build_norm(data, base)
        grid_row(f"区内加仓 基日{base}", d2, e2, b2, 3, 20, 1, entries="tranche")
    for drift in (-0.01, 0.01):
        d2, e2, b2 = build_norm(data, BASE_DEFAULT, drift=drift)
        grid_row(f"区内加仓 债线漂移{drift:+.0%}", d2, e2, b2, 3, 20, 1, entries="tranche")
    if data.get("cbond"):
        d2, e2, b2 = build_norm(data, BASE_DEFAULT, bond_key="cbond")
        grid_row("债线=中债综合财富(纯债下界)", d2, e2, b2, 3, 20, 1)
    else:
        print("  债线=中债综合财富: 无数据(跳过)")


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else "all"
    data = load()
    if stage in ("all", "validate"):
        validate(data)
    if stage in ("all", "events", "backtest"):
        run_analysis(data, stage)
