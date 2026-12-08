"""四标的刷新编排: 原始价 + 事件因子 → 全收益入库; 全量刷新时顺带跑价格体检。

必须绕开的三个坑(详见各函数 docstring):
  1. 腾讯 qfq 对 ETF 是减法复权(出现负价), 其百分比收益会把 14 年 +144% 夸大成 +686%;
  2. 腾讯 hfq 对 ETF 是仿射复权 hfq = a·raw + b, 日收益 ≠ 真实全收益, 不能当净值;
  3. 510500 在 2015-04(2.243→7.818)、2022-08(7.303→6.31) 两次份额折算,
     原始价含 3.5 倍跳空, 不切段估 a 会把事件误判成"巨额分红", 污染全部均线。
做法: 用 hfq−a·raw 的台阶差反推 dps, 再按 TR_t = TR_{t-1}×(raw_t+dps_t)/raw_{t-1}
重建等比全收益; 折算日用后复权收益直接作为当日收益。
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta

from base.store.calendar_repo import get_trade_days
from quad import store
from quad.audit import audit_payload, cross_check_events, fund_events
from quad.config import INSTRUMENTS, SPLIT_MIN_PP
from quad.pb import fetch_pb_monthly
from quad.sources import fetch_alt_closes, fetch_cs_closes, fetch_index_closes, fetch_tencent

DIV_MIN_PCT = 0.15  # b 台阶 / 前收 >0.15% 判为除息(3 位小数舍入噪声 <0.1%)
SPLIT_PP = SPLIT_MIN_PP  # 原始价与后复权收益差 >5pp 且指数证明原始价异常 → 份额折算


def _ret(a: float, b: float) -> float:
    return a / b - 1 if b else 0.0


def build_rows(
    raw: dict[str, list[float]],
    hfq: dict[str, list[float]],
    idx: dict[str, float],
    base: tuple[str, float] | None = None,
) -> tuple[list[dict], list[dict]]:
    """原始价 + 事件因子 → 全收益行; 返回 (bars, events)。

    base=(锚定日, 锚定因子): 增量刷新时把窗口内因子按锚定点重新标定, 保证与库内历史连续;
    此时只返回锚定日之后的行与事件。

    三个嵌套坑:
      - 份额折算日: TR 收益 = 后复权收益(当日无分红), 因子 jump = (1+r_hfq)/(1+r_raw);
      - 除息日: dps 由 hfq−a·raw 的台阶差反推(需切段估计 a, 否则折算会把 a 拉偏),
        jump = (raw_prev+dps)/raw_prev;
      - 因子必须跨段连续累乘; 早期版本按段重置为 1.0, 使 510500 的 3.5 倍折算跳空
        直接变成 +248% 收益(TR 年化被吹到 15%), 必须用 cum[prev]×jump。
    """
    dates = sorted(set(raw) & set(hfq))
    if len(dates) < 3:
        return [], []
    r_raw = {d: _ret(raw[d][1], raw[dates[k - 1]][1]) for k, d in enumerate(dates) if k}
    r_hfq = {d: _ret(hfq[d][1], hfq[dates[k - 1]][1]) for k, d in enumerate(dates) if k}
    r_idx = {d: _ret(idx[d], idx[dates[k - 1]]) for k, d in enumerate(dates) if k and d in idx and dates[k - 1] in idx}
    splits = [
        d
        for d in dates[1:]
        if abs(r_raw[d]) > 0.08  # 折算必然伴隨原始价大幅跳空; 分红只会跌一个股息率(≤~5%)
        and abs(r_raw[d] - r_hfq[d]) > SPLIT_PP
        and (d not in r_idx or abs(r_raw[d] - r_idx[d]) > SPLIT_PP)
    ]
    split_set = set(splits)
    bounds = [dates[0]] + splits + [""]
    dps_by_day: dict[str, float] = {}
    for si in range(len(bounds) - 1):
        lo, hi = bounds[si], bounds[si + 1]
        seg = [d for d in dates if d >= lo and (not hi or d < hi)]
        pairs = [
            (hfq[d][1] - hfq[seg[k - 1]][1], raw[d][1] - raw[seg[k - 1]][1])
            for k, d in enumerate(seg)
            if k
            and d not in split_set
            and abs(raw[d][1] / raw[seg[k - 1]][1] - 1) > 0.01
            and abs(r_raw[d] - r_hfq[d]) < 0.005
            and (d not in r_idx or abs(r_raw[d] - r_idx[d]) < 0.05)
        ]
        a = sum(x * y for x, y in pairs) / sum(y * y for _, y in pairs) if pairs else 1.0
        b = [hfq[d][1] - a * raw[d][1] for d in seg]
        for k in range(1, len(seg)):
            d, prev = seg[k], seg[k - 1]
            if d in split_set:
                continue
            db = b[k] - b[k - 1]
            if abs(db) / raw[prev][1] > DIV_MIN_PCT / 100:
                dps_by_day[d] = db / a
    cum: dict[str, float] = {dates[0]: 1.0}
    events: list[dict] = []
    for k in range(1, len(dates)):
        d, prev = dates[k], dates[k - 1]
        jump = 1.0
        if d in split_set:
            jump = (1 + r_hfq[d]) / (1 + r_raw[d])
            events.append(
                {"date": d, "factor": round(jump, 6), "kind": "split", "note": f"raw跳空{r_raw[d] * 100:+.0f}%"}
            )
        elif d in dps_by_day and 0 < dps_by_day[d] < raw[prev][1]:
            dps = dps_by_day[d]
            # 因子乘在 raw 上: TR_t/TR_{t-1} = (raw_t+dps)/raw_{t-1} ⇒ jump = (raw_t+dps)/raw_t
            jump = (raw[d][1] + dps) / raw[d][1]
            events.append({"date": d, "factor": round(jump, 6), "kind": "div", "note": f"dps={dps:.4f}"})
        cum[d] = cum[prev] * jump
    anchor = cum.get(base[0]) if base and base[0] in cum else None
    scale = (base[1] / anchor) if base and anchor else 1.0
    rows: list[dict] = []
    for d in dates:
        if base and d <= base[0]:
            continue
        f = cum.get(d, 1.0) * scale
        o, c, h, low, v = raw[d]
        rows.append(
            {
                "date": d,
                "open": o * f,
                "high": h * f,
                "low": low * f,
                "close": c * f,
                "raw_open": o,
                "raw_high": h,
                "raw_low": low,
                "raw_close": c,
                "factor": f,
                "volume": v,
            }
        )
    if base:
        events = [e for e in events if e["date"] > base[0]]
    return rows, events


def refresh_instrument(inst: dict, full: bool) -> dict:
    """单标的刷新: 增量默认从库内末日回看 30 天(重标定因子), full 从 seed_start 全量。"""
    code = inst["code"]
    today = datetime.now().strftime("%Y-%m-%d")
    last = None if full else store.last_date(code)
    base = None
    if last:
        row = next((b for b in store.get_bars(code) if b["date"] == last), None)
        if row:
            base = (last, row["factor"])
    if base:
        start = (datetime.strptime(base[0], "%Y-%m-%d") - timedelta(days=30)).strftime("%Y-%m-%d")
    else:
        start = inst["seed_start"]
    raw = fetch_tencent(inst["symbol"], start, today, "")
    hfq = fetch_tencent(inst["symbol"], start, today, "hfq")
    idx, idx_source = fetch_index_closes(inst, start, today)
    rows, events = build_rows(raw, hfq, idx, base)
    n = store.upsert_kline(code, rows, "腾讯行情 + " + idx_source + " 指数校验")
    store.upsert_events(code, events)
    out: dict = {"code": code, "rows": n, "events": len(events), "last": store.last_date(code)}
    if full:
        out["audit"] = _full_audit(inst, idx, idx_source)
    return out


def _full_audit(inst: dict, idx: dict[str, float], idx_source: str) -> dict:
    """全量体检: 双源价格 + 指数一致性 + 缺口 + 分红事件交叉核对。只在全量刷新时跑。"""
    code = inst["code"]
    today = datetime.now().strftime("%Y-%m-%d")
    alt, alt_source = fetch_alt_closes(inst["symbol"], inst["seed_start"], today)
    tr_idx: dict[str, float] = {}
    if code in ("510300", "510500"):
        tr_idx = fetch_cs_closes("H00300" if code == "510300" else "H00905", inst["seed_start"], today)
    bars, events = store.get_bars(code), store.get_events(code)
    payload = audit_payload(bars, events, alt, idx, tr_idx)
    payload["alt_source"] = alt_source
    payload["idx_source"] = idx_source
    payload["events_vs_fund"] = cross_check_events(events, fund_events(code), listing=bars[0]["date"])
    store.set_audit(code, "payload", json.dumps(payload, ensure_ascii=False))
    return {
        "em_mismatch": payload["em_mismatch"],
        "idx_big_days": payload["idx_big_days"],
        "gap_days": payload["gap_days"],
    }


def refresh_all(full: bool = False, progress=None) -> dict:
    """四标的刷新 + 月频 PB 刷新; 单标的失败不影响其他标(错误逐条上报)。"""
    ok, errors = [], []
    for k, inst in enumerate(INSTRUMENTS):
        if progress:
            progress(k, len(INSTRUMENTS), f"{inst['code']} {inst['name']} 抓取中")
        try:
            ok.append(refresh_instrument(inst, full))
        except Exception as e:
            errors.append({"code": inst["code"], "error": f"{type(e).__name__}: {e}"})
    pb_n = fetch_pb_monthly()
    store.set_meta(
        "last_refresh",
        json.dumps(
            {
                "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "full": full,
                "ok": ok,
                "errors": errors,
                "pb_rows": pb_n,
            },
            ensure_ascii=False,
        ),
    )
    return {"ok": ok, "errors": errors, "pb_rows": pb_n}


def job_quad_update(progress=None, full: bool = False) -> dict:
    return refresh_all(full=full, progress=progress)


def task_quad_daily_update() -> dict:
    """定时任务(工作日 16:20): 增量拉 4 个 ETF + 月频 PB(每 20 天一次, 源本身是月频)。"""
    try:
        res = refresh_all(full=False)
        print(f"[quad] daily update: ok={len(res['ok'])} errors={len(res['errors'])} pb={res['pb_rows']}")
        return {"ok": True, **res}
    except Exception as e:
        print(f"[quad] daily update failed: {type(e).__name__} {e}")
        return {"ok": False, "error": f"{type(e).__name__} {e}"}


def task_quad_freshness_guard() -> dict:
    """新鲜度巡检: 任一标的落后最近交易日即补跑(16:20 失败/停机错过的兜底)。"""
    today = datetime.now().strftime("%Y-%m-%d")
    days = get_trade_days(None, today)
    if not days:
        return {"fresh": True, "reason": "no calendar"}
    last_td = days[-1]
    lag = [i["code"] for i in INSTRUMENTS if (store.last_date(i["code"]) or "") < last_td]
    if not lag:
        return {"fresh": True, "last_trading_day": last_td}
    return {"fresh": False, "lag": lag, "catchup": task_quad_daily_update()}
