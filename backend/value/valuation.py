from __future__ import annotations

from value import store
from value.backtest import run_backtest
from value.config import (
    IDLE_FUND_CODE,
    IDLE_FUND_NAME,
    MAX_SLOTS,
)
from value.engine import activity_series, bias_series, buy_signals, cooldown_active, sell_signals, z_series


def _inputs_from_db() -> dict:
    counts = store.kline_row_counts()
    # 双价口径门禁: 未完成 RAW+HFQ 迁移的个股不入回测宇宙(宁可缺样本, 不用污染口径)
    missing_adj = set(store.codes_missing_adj())
    codes = sorted(c for c in counts if counts[c] > 0 and c not in missing_adj)
    kline = {c: store.get_kline_view(c) for c in codes}  # 紧凑视图(numpy底层), 常驻内存约省 5x
    dates = sorted({d for kl in kline.values() for d in kl})
    snapshots = {}
    pe = {}
    for c in codes:
        snap = store.get_snapshot(c)
        if snap:
            snapshots[c] = snap
        pe[c] = store.get_pe_view(c)  # 紧凑视图(numpy底层), 常驻内存约省 7x
    return {
        "codes": codes,
        "kline": kline,
        "dates": dates,
        "snapshots": snapshots,
        "pe": pe,
        "migration_pending": len(missing_adj & {c for c in counts if counts[c] > 0}),
    }


def evaluate(inp: dict, start: str, idle_yield: float) -> dict:
    dates = inp["dates"]  # 全量日历(含 start 前的指标暖机段), 交易/净值自 start 起
    if len(dates) < 2:
        return {
            "ready": False,
            "metrics": None,
            "history": [],
            "trade_log": [],
            "final": None,
            "signals": None,
            "migration_pending": inp.get("migration_pending", 0),
        }
    # 闲钱货币基金实际日线收益(缺失时回退固定年化)
    fund = inp["kline"].get(IDLE_FUND_CODE, {})
    idle_close = {d: row["aclose"] for d, row in fund.items() if row.get("aclose")} or None
    res = run_backtest(dates, inp["kline"], inp["snapshots"], inp["pe"], idle_yield, idle_close=idle_close, start=start)
    if not res["history"]:
        return {
            "ready": False,
            "metrics": None,
            "history": [],
            "trade_log": [],
            "final": None,
            "signals": None,
            "migration_pending": inp.get("migration_pending", 0),
        }
    last = res["history"][-1]["date"]
    idx = len(dates) - 1 - dates[::-1].index(last)  # 末日在全量日历中的位置(冷却索引同空间)
    final = res["final"]
    pool_codes = {p["code"] for p in final["pool"]}
    quotes = {}
    for c in pool_codes | set(final["positions"]):
        kl = inp["kline"].get(c, {})
        row = kl.get(last)
        if row is None or not row.get("aclose"):
            continue
        quotes[c] = {
            "code": c,
            "close": row["aclose"],  # 信号空间 = HFQ
            "prev_close": None,
            "bias": None,
            "z": None,
            "act": None,
            "pe_ttm": inp["pe"].get(c, {}).get(last),
            "industry": inp["snapshots"].get(c, {}).get("industry", ""),
        }
    # 末日 bias/z/act 从回测内部不可得 → 用引擎序列重算(停牌日前收盘填充, 与回测口径一致)
    for c, quote in quotes.items():
        kl = inp["kline"][c]
        cfa: list[float | None] = []
        rng: list[float | None] = []
        pra: list[float | None] = []
        last_a: float | None = None
        for d in dates:
            r = kl.get(d)
            pra.append(last_a)
            if r is not None and r.get("aclose"):
                last_a = r["aclose"]
                rng.append((r["ahigh"] - r["alow"]) / r["aclose"] if r.get("ahigh") else None)
            else:
                rng.append(None)
            cfa.append(last_a)
        b = bias_series(cfa)
        z = z_series(b)
        act = activity_series(rng)
        quote["prev_close"] = pra[idx]  # 停牌恢复后=停牌前最后收盘(与回测口径一致)
        quote["bias"] = b[idx]
        quote["z"] = z[idx]
        quote["act"] = act[idx]
    sells = sell_signals(final["positions"], quotes)
    free = MAX_SLOTS - len(final["positions"]) + len(sells)
    cd = {c for c in final["cooldown_until"] if cooldown_active(final["cooldown_until"], c, idx)}
    cands = [
        q
        for c, q in quotes.items()
        if c in pool_codes and c not in final["positions"] and q.get("prev_close") is not None
    ]
    buys = buy_signals(cands, free, cd)
    return {
        "ready": True,
        "last_date": last,
        "metrics": res["metrics"],
        "history": res["history"],
        "trade_log": res["trade_log"],
        "pool_rebuilds": res["pool_rebuilds"],
        "blocked": res["blocked"],
        "final": final,
        "signals": {"sells": sells, "buys": buys},
        "migration_pending": inp.get("migration_pending", 0),
        "idle_fund": {
            "code": IDLE_FUND_CODE,
            "name": IDLE_FUND_NAME,
            "mode": "fund" if idle_close else "fixed",
        },
    }
