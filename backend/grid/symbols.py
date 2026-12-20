from __future__ import annotations

import json
import threading
import time
import urllib.parse
import urllib.request

from grid import store
from grid.market_data import classify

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
    q = urllib.parse.urlencode(
        {"page": page, "num": num, "sort": "symbol", "asc": 1, "node": node, "symbol": "", "_s_r_a": "page"}
    )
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
        out.append(
            {
                "code": code,
                "name": name or code,
                "kind": kind or "stock",
                "kind_label": _KIND_LABEL.get(kind, "不支持"),
                "supported": ok,
                "reason": reason,
            }
        )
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
        return [
            {
                "code": x["code"],
                "name": x["name"],
                "kind": x["kind"],
                "kind_label": _KIND_LABEL.get(x["kind"], "不支持"),
                "supported": x["kind"] in ("stock", "etf"),
                "reason": "",
            }
            for x in local
        ]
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
