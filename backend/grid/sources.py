"""日K网格工作台数据源层: 沪深 A 股 / 场内 ETF 的不复权日K(腾讯, 多镜像分块)。

为什么要两套复权序列: 网格线必须落在**真实成交价**上(不复权), 但"今天的前收"
是交易所按除权调整后的价格 —— 不复权序列自身看不出基准是否跳过。用
不复权/前复权 的同日收益比反推当日前收:
    f = (raw_close_t / raw_close_{t-1}) ÷ (qfq_close_t / qfq_close_{t-1})
    prev_close_t = raw_close_{t-1} × f      (f≠1 即为已核实的除权/送转事件)
据此可以区分"真实跳空"(f=1, 保留波动)与"除权跳空"(f<1, 折价基准)。

fail-closed: 复权序列缺失时 prev_close 存 NULL(无法核实), 大跳空由引擎拦截,
绝不用"上一交易日收盘"顶替, 否则除权会被当成真实暴跌。
"""

from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta

from base.config import ETFS
from base.store.calendar_repo import get_trade_days
from grid import config, store

_DATE_FMT = "%Y-%m-%d"
_FQ_KEY = {"": "day", "qfq": "qfqday", "hfq": "hfqday"}
_EM_INFO = "https://push2delay.eastmoney.com/api/qt/stock/get"
_EM_UT = "fa5fd1943c7b386f172d6893dbfba10b"


# ---------------------------------------------------------------- 品种判定

def classify(code: str) -> tuple[bool, str, str]:
    """(是否支持, kind, 原因)。只支持符合 100 股/份整手模型的沪深 A 股与场内 ETF。"""
    c = (code or "").strip()
    if len(c) != 6 or not c.isdigit():
        return False, "", "请输入 6 位数字代码(沪深 A 股或场内 ETF)"
    if c.startswith(("11", "12")):
        return False, "", "可转债不在支持范围(整手模型不同)"
    if c.startswith(config.UNSUPPORTED_PREFIX):
        return False, "", "科创板(200 股起)/北交所/老三板不符合当前 100 股整手模型"
    if c[0] == "5" or c[:2] in ("15", "16", "18"):
        return True, "etf", ""
    if c[0] in ("6", "0", "3"):
        return True, "stock", ""
    return False, "", "无法识别的代码段(仅支持沪深 A 股与场内 ETF)"


def tick_of(kind: str) -> float:
    return config.TICK_ETF if kind == "etf" else config.TICK_STOCK


def symbol_of(code: str) -> str:
    """腾讯行情前缀: 6/9/5 开头为沪市, 其余为深市。"""
    return ("sh" if code.startswith(("6", "9", "5")) else "sz") + code


def secid_of(code: str) -> str:
    return ("1." if code.startswith(("6", "9", "5")) else "0.") + code


def _decimals(tick: float) -> int:
    return 3 if tick < 0.01 else 2


# ---------------------------------------------------------------- HTTP

def _get_json(url: str, timeout: int = 20):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_quote_meta(code: str) -> dict:
    """证券信息(名称/昨收); 新浪实时快照优先, 东财延迟行情兜底, 均失败返回空 dict。"""
    name = _name_from_sina(code)
    if name:
        return {"name": name}
    params = urllib.parse.urlencode(
        {"secid": secid_of(code), "ut": _EM_UT, "fields": "f57,f58,f43,f60,f107,f116"}
    )
    try:
        d = _get_json(_EM_INFO + "?" + params, timeout=12)
    except Exception:  # 网络抖动: 名称缺失不影响网格计算
        return {}
    data = (d or {}).get("data") or {}
    return {"name": data.get("f58") or "", "prev_close": data.get("f60"), "mcap": data.get("f116")}


def _name_from_sina(code: str) -> str:
    """新浪实时快照: var hq_str_sh603009="名称,今开,昨收,..."; 失败返回空串。"""
    url = "https://hq.sinajs.cn/list=" + symbol_of(code)
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            text = resp.read().decode("gbk", "ignore")
    except Exception:
        return ""
    body = text.split('="', 1)[-1].rstrip('";\n')
    return (body.split(",", 1)[0] or "").strip()


def _fetch_chunk(symbol: str, start: str, end: str, fq: str) -> dict[str, tuple[float, float, float, float, float]]:
    """单块日K: date → (open, close, high, low, volume); 多镜像轮换, 缺目标口径键即换源。"""
    want = _FQ_KEY[fq]
    param = f"{symbol},day,{start},{end},{config.TENCENT_LIMIT},{fq}"
    for base in config.TENCENT_MIRRORS:
        try:
            d = _get_json(f"{base}?param={param}")
        except Exception:
            time.sleep(0.4)
            continue
        node = (d or {}).get("data", {}).get(symbol) or {}
        rows = node.get(want) or []
        if not rows:
            time.sleep(0.3)
            continue
        out: dict[str, tuple[float, float, float, float, float]] = {}
        for r in rows:
            if len(r) < 5:
                continue
            d0 = str(r[0])
            if not (start <= d0 <= end):  # newfqkline 会多返回窗口前的行
                continue
            try:
                vals = (float(r[1]), float(r[2]), float(r[3]), float(r[4]))
                vol = float(r[5]) if len(r) > 5 else 0.0
            except (TypeError, ValueError):
                continue
            o, c, h, lo = vals
            if min(vals) <= 0 or h < lo:
                continue
            out[d0] = (o, c, h, lo, vol)
        if out:
            time.sleep(config.FETCH_SLEEP_SEC)
            return out
    return {}


def _chunks(start: str, end: str) -> list[tuple[str, str]]:
    ws = datetime.strptime(start, _DATE_FMT)
    we = datetime.strptime(end, _DATE_FMT)
    out = []
    cur = ws
    while cur <= we:
        nxt = min(cur + timedelta(days=config.TENCENT_CHUNK_DAYS - 1), we)
        out.append((cur.strftime(_DATE_FMT), nxt.strftime(_DATE_FMT)))
        cur = nxt + timedelta(days=1)
    return out


def fetch_daily(code: str, start: str, end: str) -> list[dict]:
    """不复权日K + 核实前收; 返回升序行 {date,open,high,low,close,volume,prev_close,adj_factor}。

    前收核实口径(两种品种分开, 都是权威口径而不是猜测):
      - 个股: 东财分红送配表(除权除息日 + 每 10 股派息 + 送转比例) →
              前收 = (上一收盘 − 每股现金分红) ÷ (1 + 送转比例);
      - ETF: 腾讯前复权对 ETF 为减法复权, 差额 D = raw − qfq 在除息日跳变 →
              前收 = 上一收盘 − ΔD。
    任一口径取不到 → prev_close 置 NULL(无法核实), 大跳空由引擎拦截。
    """
    symbol = symbol_of(code)
    tick = config.TICK_ETF if code[0] == "5" or code[:2] in ("15", "16", "18") else config.TICK_STOCK
    nd = _decimals(tick)
    is_etf = tick == config.TICK_ETF
    raw: dict[str, tuple] = {}
    qfq: dict[str, tuple] = {}
    for ws, we in _chunks(start, end):
        for d, v in _fetch_chunk(symbol, ws, we, "").items():
            raw[d] = v
        if is_etf:  # ETF 才能用减法差额法; 个股的腾讯前复权是"乘除+减法"混用, 不可作判据
            for d, v in _fetch_chunk(symbol, ws, we, "qfq").items():
                qfq[d] = v
    dates = sorted(raw)
    if not dates:
        return []

    events: dict[str, dict] | None
    if is_etf:
        events = _etf_events(dates, raw, qfq, tick)
    else:
        events = _stock_events(code)

    rows: list[dict] = []
    prev: str | None = None
    for d in dates:
        o, c, h, lo, vol = raw[d]
        prev_close: float | None = None
        factor = 1.0
        if prev is not None:
            pc = raw[prev][1]
            if events is None or pc <= 0:
                prev_close = None  # 无法核实: 留给引擎在大跳空时拦截
            else:
                ev = events.get(d)
                if ev:
                    if "dps" in ev:  # 个股: 交易所除权价公式
                        factor = (pc - ev["dps"]) / (pc * (1 + ev["share_ratio"]))
                    else:  # ETF: 减法复权差额
                        factor = float(ev["factor"])
                    factor = max(0.2, min(5.0, factor))
                    prev_close = round(pc * factor, nd)
                else:
                    prev_close = round(pc, nd)
        rows.append(
            {"date": d, "open": o, "high": h, "low": lo, "close": c, "volume": vol,
             "prev_close": prev_close, "adj_factor": factor}
        )
        prev = d
    return rows


def _em_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _stock_events(code: str) -> dict[str, dict] | None:
    """个股除权除息事件: {除权除息日: {factor, note}}; 取不到返回 None(不可核实)。"""
    base = "https://datacenter-web.eastmoney.com/api/data/v1/get"
    q = urllib.parse.urlencode({
        "reportName": "RPT_SHAREBONUS_DET",
        "columns": "ALL",
        "filter": f'(SECURITY_CODE="{code}")',
        "pageNumber": 1,
        "pageSize": 200,
        "sortTypes": -1,
        "sortColumns": "EX_DIVIDEND_DATE",
    })
    try:
        d = _em_json(f"{base}?{q}")
    except Exception:
        return None
    data = (d or {}).get("result") or {}
    rows = data.get("data") or []
    if not rows and data.get("pages", 0) == 0:
        return {}  # 无分红送配记录(新股/未分红) → 价格连续
    out: dict[str, dict] = {}
    for r in rows:
        day = str(r.get("EX_DIVIDEND_DATE") or "")[:10]
        if len(day) != 10:
            continue
        bonus = float(r.get("PRETAX_BONUS_RMB") or 0.0) / 10.0  # 每 10 股派 → 每股
        ratio = (float(r.get("BONUS_IT_RATIO") or 0.0) + float(r.get("TRANSFER_IT_RATIO") or 0.0)) / 10.0
        out[day] = {"dps": bonus, "share_ratio": ratio,
                    "note": str(r.get("IMPL_PLAN_PROFILE") or "")}
    return out


def _etf_events(dates: list[str], raw: dict[str, tuple], qfq: dict[str, tuple],
                tick: float) -> dict[str, dict] | None:
    """ETF 除息事件: D = raw − qfq 的跳变即分红(减法复权); 复权序列缺失返回 None。"""
    if not qfq or len(qfq) < len(dates) * 0.9:
        return None
    out: dict[str, dict] = {}
    for i in range(1, len(dates)):
        d0, d1 = dates[i - 1], dates[i]
        if d0 not in qfq or d1 not in qfq:
            continue
        drop = (raw[d0][1] - qfq[d0][1]) - (raw[d1][1] - qfq[d1][1])
        if drop <= max(2 * tick, 0.0005 * raw[d0][1]):
            continue
        pc = raw[d0][1]
        out[d1] = {"factor": (pc - drop) / pc, "note": f"ETF 除息约 {drop:.4f} 元"}
    return out


# ---------------------------------------------------------------- 模糊搜索

_SINA_SUGGEST = "https://suggest3.sinajs.cn/suggest/type=&key="
_SINA_LIST = "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData"
_SEARCH_CACHE: dict[str, tuple[float, list[dict]]] = {}
_SEARCH_TTL = 300.0  # 秒
_KIND_LABEL = {"stock": "A股", "etf": "场内ETF"}
_INDEX_LOCK = threading.Lock()
_INDEX_BUILDING = {"on": False}
_INDEX_TTL_HOURS = 24 * 7  # 标的名单周级刷新(新股/改名容忍一周)
_SINA_TIMEOUT = 4.0  # 在线联想兜底超时: 宁可少结果, 不让搜索挂十几秒


def _py(text: str) -> tuple[str, str]:
    """(首字母串, 全拼)。首字母串保留数字/字母段(沪深300ETF→hs300etfhtbr)。

    pypinyin 缺失时返回空串(退化为按代码/中文名搜)。
    """
    try:
        from pypinyin import Style, lazy_pinyin
    except Exception:
        return "", ""
    try:
        parts = lazy_pinyin(text, style=Style.FIRST_LETTER, errors="default")
        initials = ""
        for p in parts:
            if not p:
                continue
            # 非中文段(数字/字母, 如 300ETF)整段保留; 中文只取首字母
            initials += p if p[0].isascii() else p[0]
        full = "".join(lazy_pinyin(text, errors="ignore"))
        return initials.lower(), "".join(ch for ch in full.lower() if ch.isalnum())
    except Exception:
        return "", ""


def _fetch_node(node: str, page: int = 1, num: int = 80) -> list[dict]:
    q = urllib.parse.urlencode({"page": page, "num": num, "sort": "symbol", "asc": 1,
                                "node": node, "symbol": "", "_s_r_a": "page"})
    req = urllib.request.Request(
        f"{_SINA_LIST}?{q}",
        headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        raw = resp.read().decode("gbk", "ignore")
    data = json.loads(raw) if raw.strip().startswith("[") else []
    return data if isinstance(data, list) else []


def build_symbol_index(progress=None) -> int:
    """用新浪行情列表重建本地标的索引(A股 + 场内ETF), 带拼音首字母/全拼。"""
    rows: dict[str, tuple] = {}
    for node in ("hs_a", "etf_hq_fund"):
        page = 1
        while page <= 90:
            try:
                batch = _fetch_node(node, page)
            except Exception:
                break
            if not batch:
                break
            for it in batch:
                code = str(it.get("code") or "").strip()
                name = str(it.get("name") or "").replace(" ", "").strip()
                if not code or not name:
                    continue
                ok, kind, _ = classify(code)
                if not ok:
                    continue
                py, py_full = _py(name)
                market = "sh" if code.startswith(("6", "9", "5")) else "sz"
                rows[code] = (code, name, py, py_full, kind, market)
            page += 1
            time.sleep(0.12)  # 新浪列表接口限流保守一点
            if progress:
                progress(len(rows))
    if rows:
        store.replace_symbols(list(rows.values()))
    return len(rows)


def refresh_symbols_async() -> bool:
    """后台线程重建索引(不阻塞请求); 已在跑则跳过。"""
    if not _INDEX_LOCK.acquire(blocking=False):
        return False
    if _INDEX_BUILDING["on"]:
        _INDEX_LOCK.release()
        return False

    def _work() -> None:
        _INDEX_BUILDING["on"] = True
        try:
            n = build_symbol_index()
            print(f"[grid] 标的索引重建完成: {n} 条")
        finally:
            _INDEX_BUILDING["on"] = False
            _INDEX_LOCK.release()

    threading.Thread(target=_work, name="grid-symbol-index", daemon=True).start()
    return True


def _parse_suggest(text: str, limit: int) -> list[dict]:
    """新浪联想结果 → [{code,name,kind,supported,reason}]; 去重、过滤指数/场外基金。"""
    body = text.split('="', 1)[-1].rstrip('";\n')
    out: list[dict] = []
    seen: set[str] = set()
    for item in body.split(";"):
        parts = item.split(",")
        if len(parts) < 5:
            continue
        typ, code, mkt = parts[1], parts[2].strip(), parts[3].strip()
        name = (parts[4] or parts[0]).replace(" ", "").strip()  # 新浪会插空格做高亮, 去掉
        if typ not in ("11", "203"):  # 11=A股/指数, 203=场内基金; 其余为场外/期货/港股
            continue
        if not mkt.startswith(("sh", "sz")):
            continue
        if (mkt.startswith("sh") and code.startswith("000")) or (mkt.startswith("sz") and code.startswith("399")):
            continue  # 指数(上证指数/深证成指等), 不是可交易品种
        if code in seen:
            continue
        ok, kind, reason = classify(code)
        seen.add(code)
        out.append({"code": code, "name": name or code, "kind": kind or "stock",
                    "kind_label": _KIND_LABEL.get(kind, "不支持"),
                    "supported": ok, "reason": reason})
        if len(out) >= limit:
            break
    return out


def _sina_search(q: str, limit: int) -> list[dict]:
    url = _SINA_SUGGEST + urllib.parse.quote(q)
    try:
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn"}
        )
        with urllib.request.urlopen(req, timeout=_SINA_TIMEOUT) as resp:
            text = resp.read().decode("gbk", "ignore")
    except Exception:
        return []
    items = _parse_suggest(text, 40)
    items.sort(key=lambda x: (not x["supported"],))
    return items[:limit]


def search_symbols(q: str, limit: int = 12) -> list[dict]:
    """代码/中文名/拼音首字母模糊搜: 本地索引优先(瞬时), 未命中再走新浪联想。

    本地索引由新浪行情列表定期重建(全 A 股 + 场内 ETF, 带拼音), 因此"搜不到/搜得慢"
    只会发生在极冷门的新上市标的上; 未建索引时自动后台建一份, 期间用在线联想兜底。
    """
    key = (q or "").strip()
    if not key:
        return []
    if store.symbol_count() == 0 or store.symbol_age_hours() > _INDEX_TTL_HOURS:
        refresh_symbols_async()  # 后台建/刷新, 本次仍可走在线兜底
    local = store.search_local(key, limit)
    if local:
        return [{"code": x["code"], "name": x["name"], "kind": x["kind"],
                 "kind_label": _KIND_LABEL.get(x["kind"], "不支持"),
                 "supported": x["kind"] in ("stock", "etf"), "reason": ""} for x in local]
    hit = _SEARCH_CACHE.get(key)
    now = time.time()
    if hit and now - hit[0] < _SEARCH_TTL:
        return hit[1][:limit]
    items = _sina_search(key, limit)
    if items:
        for it in items:
            if it["supported"]:
                py, py_full = _py(it["name"])
                market = "sh" if it["code"].startswith(("6", "9", "5")) else "sz"
                store.upsert_symbol(it["code"], it["name"], py, py_full, it["kind"], market)
        _SEARCH_CACHE[key] = (now, items)
    return items


# ---------------------------------------------------------------- 缓存装配

def _last_trade_day() -> str:
    days = get_trade_days(end=datetime.now().strftime(_DATE_FMT))
    return days[-1] if days else datetime.now().strftime(_DATE_FMT)


def ensure_loaded(code: str, force: bool = False) -> dict:
    """按需抓取并落库; 返回 meta(含 rows/first/last)。失败抛 RuntimeError(带可读原因)。"""
    ok, kind, reason = classify(code)
    if not ok:
        raise ValueError(reason)
    meta = store.get_meta(code)
    last_trade = _last_trade_day()
    same_ver = meta is not None and meta.get("schema_ver") == config.SCHEMA_VERSION
    fresh = same_ver and str(meta.get("last_date") or "") >= last_trade  # type: ignore[union-attr]
    if meta is not None and not force and fresh:
        return meta

    today = datetime.now().strftime(_DATE_FMT)
    start = config.DATA_START
    rows = fetch_daily(code, start, today)
    if not rows:
        if meta:
            return meta  # 抓取失败不清空存量(降级用旧数据)
        raise RuntimeError(f"{code} 未取到日K: 代码可能不存在或数据源暂不可用")

    store.replace_kline(
        code,
        [(r["date"], r["open"], r["high"], r["low"], r["close"], r["volume"], r["prev_close"], r["adj_factor"])
         for r in rows],
        config.SOURCE_RAW,
    )
    info = fetch_quote_meta(code)
    name = info.get("name") or (meta or {}).get("name") or (ETFS.get(code) or {}).get("name") or code
    notes = []
    unverified = sum(1 for r in rows if r["prev_close"] is None)
    if unverified > 1:
        notes.append(f"{unverified} 个交易日无法核实前收(复权序列缺失), 遇大跳空将拦截")
    events = [r["date"] for r in rows if abs((r["adj_factor"] or 1.0) - 1.0) >= config.ADJ_EVENT_TOL]
    if events:
        notes.append(f"检出 {len(events)} 次前收基准变化(除权/送转), 最近: {events[-1]}")
    new_meta: dict = {
        "code": code,
        "name": name,
        "kind": kind,
        "tick": tick_of(kind),
        "lot": config.LOT,
        "source": config.SOURCE_RAW,
        "first_date": rows[0]["date"],
        "last_date": rows[-1]["date"],
        "rows": len(rows),
        "notes": "; ".join(notes),
        "schema_ver": config.SCHEMA_VERSION,
    }
    store.upsert_meta(new_meta)
    return store.get_meta(code) or new_meta