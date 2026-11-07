"""破线买入策略数据层: 腾讯行情(ETF) + 中证官网(指数) + 天天基金(分红交叉验证)。

三种入库路径:
  1. seed_from_cache() — 首次建库直接吃实验期已双源验证过的 /tmp/ma250/canonical.json,
     秒级完成且不重复打 200+ 次外部请求;
  2. refresh_all() / refresh_one() — 从源重拉并重建(全量), 用于日常更新;
  3. 每次重拉后都做数据体检(脏点剔除、分红双源比对、跟踪相关性), 结果写入 meta。

关键实现约束(踩过的坑, 不可回退):
  - ETF 的全收益必须自建: TR = raw × Π[前收/(前收-dps)], dps 由腾讯 (raw-qfq) 阶梯差
    反推(腾讯 qfq 对多数 ETF 是减法复权, 直接用其百分比收益会系统性夸大);
  - 天天基金时间戳是北京时间零点, 必须按 UTC+8 解析(否则分红日与折溢价整体错位一天);
  - 脏数据判据 = raw 与跟踪指数同区间涨跌偏离 >15pp, 且与"上一根有效K线"比较;
    禁止用 qfq≤0 判脏(减法复权在深跌期产生合法负值, 曾误删 510880 在 2008 暴跌期
    42 根正常K线);
  - 全收益指数只有收盘价, 需用同日价格指数的日内形态按 f=TR_close/PX_close 重建 OHLC,
    否则"成交时点/盘中止损"类回测会静默退化成收盘口径;
  - 腾讯接口风控敏感: 多镜像轮换 + ≥0.35s 限流; 中证官网连续约 40 次请求会 IP 级 403,
    单次刷新只打 8~10 次即可。
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from mabuy import store
from mabuy.config import (
    CHUNK_LIMIT,
    CHUNK_NATURAL_DAYS,
    CS_URL,
    FETCH_SLEEP_SEC,
    FUND_PZ_URL,
    INSTRUMENTS,
    OUTLIER_PP,
    SEED_CACHE,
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
    except Exception as e:  # noqa: BLE001 - 网络源异常一律降级为空, 由上层记录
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
            if data is not None:
                node = data.get("data", {}).get(symbol, {})
                key = {"qfq": "qfqday", "bfq": "day"}.get(fq, "day")
                # 严格键匹配, 禁止静默回退到 day 键(raw 冒充复权)
                rows = (node.get("day") or node.get("qfqday") or []) if fq == "bfq" else (node.get(key) or [])
                rows = [r for r in rows if r and ws <= r[0] <= we]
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
        out.append({"date": r[0], "open": float(r[1]), "close": float(r[2]),
                    "high": float(r[3]), "low": float(r[4]), "volume": float(r[5])})
    return out


def fetch_fund_dividends(code: str) -> tuple[dict[str, float], float]:
    """天天基金: 由(累计净值 - 单位净值)跳变反推每份分红(4 位精度)。

    返回 (除息日→dps, 累计差额)。老基金该序列可能不可靠(510880 累计差为负、
    2166 个伪跳变), 由 _pick_dps 用门控决定是否采用。
    """
    url = FUND_PZ_URL.format(code=code)
    src_txt = None
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": f"https://fund.eastmoney.com/{code}.html"})
    try:
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            src_txt = resp.read().decode("utf-8", errors="ignore")
    except Exception as e:  # noqa: BLE001
        print(f"[MABUY] 天天基金 {code} 不可达: {type(e).__name__}")
        return {}, 0.0
    if not src_txt:
        return {}, 0.0
    try:
        nw = json.loads(re.search(r"Data_netWorthTrend\s*=\s*(\[.*?\]);", src_txt, re.S).group(1))
        ac = json.loads(re.search(r"Data_ACWorthTrend\s*=\s*(\[.*?\]);", src_txt, re.S).group(1))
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


def _derive_dividends(raw: list[dict], qfq: list[dict], nav_divs: dict[str, float], nav_total: float) -> tuple[list[dict], list[str]]:
    """由 D = raw - qfq 的阶梯下降反推除息日与 dps; 金额源按门控择优。"""
    notes: list[str] = []
    if len(raw) != len(qfq) or not raw:
        return [], ["qfq/raw 长度不一致, 无法反推分红"]
    D = [r["close"] - q["close"] for r, q in zip(raw, qfq)]
    tx = [(raw[i]["date"], round(D[i - 1] - D[i], 4)) for i in range(1, len(raw)) if D[i - 1] - D[i] > 5e-4]
    tx_total = sum(v for _, v in tx)
    tx_dates = {d for d, _ in tx}
    use_nav = bool(tx_total > 0 and nav_total > 0 and abs(nav_total - tx_total) / tx_total < 0.05 and tx_dates <= set(nav_divs))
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
        divs.append({"date": d0, "dps": dps, "dps_tencent": dps_tx, "prev_close": prev,
                     "src": "天天基金" if (use_nav and d0 in nav_divs) else "腾讯隐含"})
    return divs, notes


def _sanitize(raw: list[dict], qfq: list[dict], px_close: dict[str, float]) -> tuple[set[int], list[str]]:
    """剔除脏K线: 非法价, 或与跟踪指数同区间涨跌偏离 >15pp(与上一根有效K线比)。"""
    drop: set[int] = set()
    why: list[str] = []
    qmap = {q["date"]: q["close"] for q in qfq}
    last_good: int | None = None
    for i, r in enumerate(raw):
        if r["close"] <= 0 or r["open"] <= 0 or r["high"] < r["low"] or r["high"] <= 0:
            drop.add(i)
            why.append(f"{r['date']} 非法价格 close={r['close']} high={r['high']} low={r['low']}")
            continue
        if last_good is None:
            last_good = i
            continue
        g = raw[last_good]
        r_etf = r["close"] / g["close"] - 1
        pe, pp = px_close.get(r["date"]), px_close.get(g["date"])
        if pe and pp and abs(r_etf - (pe / pp - 1)) > OUTLIER_PP:
            drop.add(i)
            why.append(f"{r['date']} raw {g['close']}({g['date']})→{r['close']} ({r_etf * 100:+.1f}%) "
                       f"但跟踪指数同期 {((pe / pp - 1) * 100):+.1f}% → 源数据错误, 剔除")
            continue
        last_good = i
    neg_qfq = sum(1 for d, q in qmap.items() if q <= 0)
    if neg_qfq:
        why.append(f"提示: {neg_qfq} 个交易日腾讯 qfq 为负 — 减法复权在深跌期的合法产物, 不剔除")
    return drop, why


def _build_tr(raw: list[dict], divs: list[dict], drop: set[int]) -> list[dict]:
    """等比后复权(锚定首日 factor=1): TR = raw × 累积分红再投资因子。"""
    dps_by_date = {d["date"]: d["dps"] for d in divs}
    factor, prev_close, out = 1.0, None, []
    for i, r in enumerate(raw):
        if i in drop:
            continue
        dps = dps_by_date.get(r["date"])
        if dps and prev_close and prev_close > dps:
            factor *= prev_close / (prev_close - dps)
        out.append({
            "date": r["date"],
            "open": r["open"] * factor, "high": r["high"] * factor,
            "low": r["low"] * factor, "close": r["close"] * factor,
            "raw_open": r["open"], "raw_high": r["high"], "raw_low": r["low"], "raw_close": r["close"],
            "factor": factor, "volume": r["volume"], "dps": dps,
        })
        prev_close = r["close"]
    return out


# ---------------------------------------------------------------- 中证官网(指数)
def fetch_csindex(cs_code: str, start: str, end: str, trade_cal: set[str] | None = None) -> tuple[list[dict], list[str]]:
    """拉取指数日线(含 PE 与全收益); 用交易日历过滤假日重复行。"""
    notes: list[str] = []
    q = urllib.parse.urlencode({"indexCode": cs_code, "startDate": start.replace("-", ""), "endDate": end.replace("-", "")})
    data = _get_json(f"{CS_URL}?{q}")
    rows = (data or {}).get("data") or []
    if not rows:
        return [], [f"{cs_code}: 中证官网无数据返回"]
    seen, out, off_cal = set(), [], 0
    for r in rows:
        d = r["tradeDate"]
        ds = f"{d[:4]}-{d[4:6]}-{d[6:]}"
        if ds in seen:
            continue
        if trade_cal and ds not in trade_cal:
            off_cal += 1
            continue
        if not r.get("close"):
            continue
        seen.add(ds)
        out.append({
            "date": ds,
            "open": float(r["open"] or r["close"]), "high": float(r["high"] or r["close"]),
            "low": float(r["low"] or r["close"]), "close": float(r["close"]),
            "raw_open": float(r["open"] or r["close"]), "raw_high": float(r["high"] or r["close"]),
            "raw_low": float(r["low"] or r["close"]), "raw_close": float(r["close"]),
            "factor": 1.0, "volume": float(r.get("tradingVol") or 0),
            "pe": float(r["peg"]) if r.get("peg") else None,  # peg 字段实为 PE-TTM
            "dps": None,
        })
    out.sort(key=lambda x: x["date"])
    if off_cal:
        notes.append(f"{cs_code}: 剔除假日重复/非交易日历行 {off_cal} 条")
    return out, notes


def _rebuild_tr_ohlc(tr_bars: list[dict], px_bars: list[dict]) -> int:
    """全收益指数只有收盘价 → 用同日价格指数日内形态等比重建 OHLC(收盘不变)。"""
    pxm = {b["date"]: b for b in px_bars}
    fixed = 0
    for b in tr_bars:
        p = pxm.get(b["date"])
        if p and p.get("pe"):
            b["pe"] = p["pe"]
        degen = abs(b["high"] - b["low"]) < 1e-9 and abs(b["open"] - b["close"]) < 1e-9
        if not degen or not p or p["close"] <= 0 or p["high"] <= 0:
            continue
        f = b["close"] / p["close"]
        b["open"], b["high"], b["low"] = p["open"] * f, p["high"] * f, p["low"] * f
        for k in ("raw_open", "raw_high", "raw_low"):
            b[k] = b[k.replace("raw_", "")]
        b["ohlc_synthetic"] = 1
        fixed += 1
    return fixed


# ---------------------------------------------------------------- 入库编排
def _trade_cal() -> set[str]:
    """交易日历(用于过滤中证官网假日行); 库不可用时退化为空集(不过滤)。"""
    try:
        from base.store.calendar_repo import get_trade_days

        return set(get_trade_days())
    except Exception:  # noqa: BLE001
        return set()


def refresh_one(code: str, cal: set[str] | None = None, px_cache: dict[str, list[dict]] | None = None) -> dict:
    """重拉并重建单个标的; 返回体检结果。"""
    inst = _BY_CODE.get(code)
    if not inst:
        raise ValueError(f"未知标的 {code}")
    cal = cal if cal is not None else _trade_cal()
    px_cache = px_cache if px_cache is not None else {}
    end = datetime.now().strftime("%Y-%m-%d")
    notes: list[str] = []
    report: dict = {"code": code, "name": inst["name"], "kind": inst["kind"]}

    if inst["kind"] == "etf":
        raw = fetch_tencent(inst["symbol"], "bfq", inst["seed_start"], end)
        qfq = fetch_tencent(inst["symbol"], "qfq", inst["seed_start"], end)
        if not raw:
            raise RuntimeError(f"{code} 腾讯行情为空")
        px_peer = inst.get("px_peer")
        px_bars = px_cache.get(px_peer) or []
        if not px_bars and px_peer:
            px_bars, n2 = fetch_csindex(px_peer, inst["seed_start"], end, cal)
            px_cache[px_peer] = px_bars
            notes.extend(n2)
        px_close = {b["date"]: b["close"] for b in px_bars}
        drop, why = _sanitize(raw, qfq, px_close)
        notes.extend(why)
        nav_divs, nav_total = fetch_fund_dividends(code)
        divs, dnotes = _derive_dividends(raw, qfq, nav_divs, nav_total)
        notes.extend(dnotes)
        bars = _build_tr(raw, divs, drop)
        if cal:
            before = len(bars)
            bars = [b for b in bars if b["date"] in cal]
            if len(bars) != before:
                notes.append(f"按交易日历剔除 {before - len(bars)} 行")
        n = store.upsert_kline(code, bars, "腾讯行情+天天基金")
        store.upsert_dividends(code, divs)
        report.update(rows=n, first=bars[0]["date"] if bars else None, last=bars[-1]["date"] if bars else None,
                      dropped=sorted(raw[i]["date"] for i in drop), dividends=len(divs),
                      dps_total=round(sum(d["dps"] for d in divs), 4), notes=notes)
    else:
        bars, n2 = fetch_csindex(inst["cs"], inst["seed_start"], end, cal)
        notes.extend(n2)
        if not bars:
            raise RuntimeError(f"{code} 中证官网无数据")
        synth = 0
        if inst["kind"] == "index_tr" and inst.get("px_peer"):
            peer = inst["px_peer"]
            px_bars = px_cache.get(peer)
            if not px_bars:
                px_bars, n3 = fetch_csindex(peer, inst["seed_start"], end, cal)
                px_cache[peer] = px_bars
                notes.extend(n3)
            synth = _rebuild_tr_ohlc(bars, px_bars)
            notes.append(f"由价格指数 {peer} 重建日内 OHLC {synth} 根(收盘未变)")
        n = store.upsert_kline(code, bars, "中证指数官网")
        report.update(rows=n, first=bars[0]["date"], last=bars[-1]["date"], dropped=[], dividends=0,
                      ohlc_rebuilt=synth, notes=notes)
    return report


def refresh_all() -> dict:
    """全量刷新(先指数后 ETF, 复用价格指数缓存); 汇总体检结论写入 meta。"""
    store.init_tables()
    cal = _trade_cal()
    px_cache: dict[str, list[dict]] = {}
    results, errors = [], []
    order = sorted(INSTRUMENTS, key=lambda i: (i["kind"] != "index_px", i["kind"] != "index_tr", i["kind"] != "etf"))
    for inst in order:
        try:
            results.append(refresh_one(inst["code"], cal, px_cache))
        except Exception as e:  # noqa: BLE001 - 单标的失败不阻断其余
            errors.append(f"{inst['code']}: {type(e).__name__}: {e}")
            print(f"[MABUY] {inst['code']} 刷新失败: {e}")
    summary = {
        "refreshed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "ok": [r["code"] for r in results],
        "errors": errors,
        "dropped": {r["code"]: r["dropped"] for r in results if r.get("dropped")},
    }
    store.set_meta("last_refresh", json.dumps(summary, ensure_ascii=False))
    return {"summary": summary, "reports": results}


def seed_from_cache(path: str = SEED_CACHE) -> dict:
    """首次建库: 直接吃实验期已双源验证过的规范数据(避免重复打 200+ 次外部请求)。

    canonical.json 的 bars 为 TR 口径且只存了 raw_close, 故 raw_open/high/low 由
    TR / factor 精确还原(factor 为常数缩放, 无信息损失)。
    """
    p = Path(path)
    if not p.exists():
        return {"seeded": 0, "hint": f"本地缓存 {path} 不存在, 请改用 refresh_all() 从源拉取"}
    canon = json.loads(p.read_text())
    store.init_tables()
    seeded, skipped = [], []
    for inst in INSTRUMENTS:
        code = inst["code"]
        src = canon.get(code)
        if not src or not src.get("bars"):
            skipped.append(code)
            continue
        bars = []
        for b in src["bars"]:
            f = b.get("factor") or 1.0
            bars.append({
                "date": b["date"], "open": b["open"], "high": b["high"], "low": b["low"], "close": b["close"],
                "raw_open": (b.get("raw_open") if b.get("raw_open") is not None else b["open"] / f),
                "raw_high": b["high"] / f, "raw_low": b["low"] / f,
                "raw_close": b.get("raw_close") if b.get("raw_close") is not None else b["close"] / f,
                "factor": f, "volume": b.get("volume"), "pe": b.get("pe"), "dps": None,
                "ohlc_synthetic": 1 if b.get("ohlc_synthetic") else 0,
            })
        dps_by_date = {d["date"]: d["dps"] for d in src.get("divs", [])}
        for bb in bars:
            bb["dps"] = dps_by_date.get(bb["date"])
        store.upsert_kline(code, bars, "实验期已验证缓存")
        store.upsert_dividends(code, src.get("divs", []))
        seeded.append({"code": code, "rows": len(bars), "first": bars[0]["date"], "last": bars[-1]["date"],
                       "dividends": len(src.get("divs", []))})
    store.set_meta("seeded_at", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    return {"seeded": len(seeded), "detail": seeded, "skipped": skipped}
