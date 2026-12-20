from __future__ import annotations

from value import adjust, store
from value.fundamentals import _fetch_dividends, _fetch_pe, _fetch_roes, _https_json, _symbol
from value.quotes import _fetch_kline_tr, _kline_rows, _merge_pair, _tencent_kline


def fetch_stock(code: str, with_fundamentals: bool = True) -> dict:
    """逐只全量拉取并落库, 返回各表行数。
    顺序: 分红先行(K线不变量校验需除权日清单) → 双价K线 → ROE/PE。
    fail-closed: 任一环节失败/校验不过 → 不覆盖该项存量(绝不清空)。"""
    divs = _fetch_dividends(code)
    if divs is not None:
        store.replace_dividends(code, divs)
    if divs is None:  # 分红拉取失败: 用库存除权日做重建(降级不中断)
        snap = store.get_snapshot(code)
        divs = (snap or {}).get("dividends", [])
    kline = _fetch_kline_tr(code, divs)
    n_kl = store.replace_kline(code, kline) if kline else 0
    n_roe = n_pe = 0
    if with_fundamentals:
        roes = _fetch_roes(code)
        if roes is not None:
            store.replace_roes(code, roes)
            n_roe = len(roes)
        pe = _fetch_pe(code)
        if pe is not None:
            store.replace_pe(code, pe)
            n_pe = len(pe)
    return {"kline": n_kl, "dividends": len(divs), "roes": n_roe, "pe": n_pe}


def _fetch_pe_since(code: str, since: str) -> list[tuple[str, float]]:
    """PE-TTM 增量: 仅拉取 since 之后的新行(东财估值明细, 按日降序)。"""
    d = _https_json(
        "https://datacenter.eastmoney.com/securities/api/data/v1/get",
        {
            "reportName": "RPT_VALUEANALYSIS_DET",
            "columns": "TRADE_DATE,PE_TTM",
            "filter": f"(SECURITY_CODE=\"{code}\")(TRADE_DATE>'{since}')",
            "pageNumber": 1,
            "pageSize": 500,
            "sortColumns": "TRADE_DATE",
            "sortTypes": -1,
            "source": "SECURITIES",
            "client": "PC",
        },
    )
    out: list[tuple[str, float]] = []
    for r in ((d or {}).get("result") or {}).get("data") or []:
        pe = r.get("PE_TTM")
        if pe is None:
            continue
        try:
            out.append((str(r["TRADE_DATE"])[:10], float(pe)))
        except (TypeError, ValueError, KeyError):
            continue
    return out


def _incremental_dual(code: str, since: str, today: str, last: tuple) -> int:
    """日更增量: RAW+HFQ 双序列追加(两序列锚点各自稳定, 纯追加安全)。
    复权比连续性守卫: 新行首 ratio ≥ 库内末行 ratio(HFQ 因子单调不减);
    违反 → 混合锚点/库内口径变更嫌疑 → 该股全量重拉(自愈)。返回新增行数。"""
    symbol = _symbol(code)
    dr = _tencent_kline(symbol, since, today, fq="")
    dh = _tencent_kline(symbol, since, today, fq="hfq")
    if dr is None or dh is None:
        return 0
    raw_new = [r for r in _kline_rows(dr, symbol, "", since, today) if r[0] > since]
    hfq_new = [r for r in _kline_rows(dh, symbol, "hfq", since, today) if r[0] > since]
    if not raw_new and not hfq_new:
        return 0  # 已是最新, 无新行
    new, err = _merge_pair(raw_new, hfq_new, None)
    if new:
        # 衔接守卫: hfq 锚点已实证跨窗口稳定, 合法日间变化仅来自除权因子(向上)与
        # 仿射回拉(随 raw 涨跌小幅双向); 跳出宽松带 = 口径损坏嫌疑 → 全量重拉自愈。
        # 不用绝对 ratio≥1 判定: 基金份额折算等恒定尺度因子(511880≈0.0113)同样合法
        r_last = last[2] / last[1]
        r_new = new[0][6] / new[0][2]
        if not (0.5 * r_last <= r_new <= 2.5 * r_last):
            err = f"复权比跳变 {r_last:.4f}->{r_new:.4f}(口径损坏嫌疑)"
            new = []
    if new:
        return store.upsert_kline(code, new)
    print(f"[value-daily] {code} 增量守卫触发({err}) → 全量重拉自愈")
    n = fetch_stock(code, with_fundamentals=False)
    return n["kline"]


def _rebuild_tr_local(code: str, div_rows: list[dict]) -> int:
    """本地全量 TR 重建(无网络): 表内事件 + 已存 TR 的 F 台阶日(合成送转行,
    保留配股等表外事件烙印)。分红刷新/口径迁移后的自愈入口。"""
    rows9 = store.get_kline_rows9(code)
    if not rows9:
        return 0
    implied = adjust.extract_implied_from_tr(rows9, div_rows)
    rebuilt, _rep = adjust.rebuild_tr_rows(rows9, div_rows + implied, None)
    return store.replace_kline(code, rebuilt)


def _incremental_tr(code: str, since: str, today: str, last: tuple) -> tuple[int, bool]:
    """日更增量(个股): RAW 必拉, hfq 可选。新行以 adjust.extend_tr_rows 延伸 TR
    (F 锚定库内末行, 单调不减 → 衔接守卫沿用)。返回 (新增行数, 是否需分红刷新+重建)。
    hfq 交叉验证自愈: 新日 raw 跌≥0.5% 而 hfq 几乎持平(|hfq_ret|≤0.25|raw_ret|,
    除权除息签名)且该日不在表内 → 分红表落后于除权日 → 调用方刷新分红并全量重建。"""
    symbol = _symbol(code)
    dr = _tencent_kline(symbol, since, today, fq="")
    if dr is None:
        return 0, False
    raw_new = [r for r in _kline_rows(dr, symbol, "", since, today) if r[0] > since]
    if not raw_new:
        return 0, False  # 已是最新, 无新行
    snap = store.get_snapshot(code) or {}
    divs = snap.get("dividends", [])
    ev = adjust.consolidate_events(divs)
    need_refresh = False
    dh = _tencent_kline(symbol, since, today, fq="hfq")
    if dh is not None:
        hfq_new = {r[0]: r[2] for r in _kline_rows(dh, symbol, "hfq", since, today)}
        prev_c, prev_h = last[1], last[2]
        for d, _o, c, _h, _l in raw_new:
            h1 = hfq_new.get(d)
            if (
                h1
                and prev_h
                and prev_c
                and c / prev_c - 1 <= -0.005
                and abs(h1 / prev_h - 1) <= 0.25 * abs(c / prev_c - 1)
                and d not in ev
            ):
                need_refresh = True
            prev_c = c
            prev_h = h1 or prev_h
    prev_row = (last[0], 0.0, last[1], 0.0, 0.0, 0.0, last[2], 0.0, 0.0)
    new9 = adjust.extend_tr_rows(prev_row, raw_new, divs)
    r_last = last[2] / last[1] if last[1] else 1.0
    r_new = new9[0][6] / new9[0][2]
    if not (0.5 * r_last <= r_new <= 2.5 * r_last):
        print(f"[value-daily] {code} TR 衔接守卫触发({r_last:.4f}->{r_new:.4f}) → 全量重拉自愈")
        n = fetch_stock(code, with_fundamentals=False)
        return n["kline"], False
    return store.upsert_kline(code, new9), need_refresh
