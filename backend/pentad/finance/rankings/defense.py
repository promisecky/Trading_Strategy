"""动态防御篮子选择（防御排名与全天候防御共用）。

不是自动交易；`build_at(as_of)` 只用 <= as_of 的数据计算：
- breadth60 < 30% 且沪深300 < MA250 风险状态；
- 候选 ETF 的下跌捕获率/beta/波动/回撤；
- 通过硬底线后按防御分数排序；选 top3 时跳过 MA60 水下标的（不改其他标分数）；
- 40% 动态权益 + 60% 国债，inverse-vol 权重。
  （40/60 是 Phase C 回测后的经验折中，不是理论最优；修改 EQUITY_WEIGHT 后需重跑回测/验收。）
"""
from __future__ import annotations

import math
import re
import sqlite3
from typing import Any

import pandas as pd

from pentad.core.config import RAW_PRICE_FALLBACK
from pentad.core.contracts import BREADTH_THRESHOLD, CORR_CAP, EQUITY_WEIGHT, TREASURY_CODE
from pentad.finance.macro.data import store as analytics_repo
from pentad.finance.marketdata_api import is_equity_etf, load_etf_meta
from pentad.finance.rankings.targets import weights_from_selection as _weights

# 防御期配置：40% 动态权益 + 60% 国债。
# 依据：Phase C 同一动态 top3 下，40/60 的全区间/训练期 MDD 最好（约 -19.2% / -17.4%），
# 收益低于 60/40 与 80/20；这是“回撤优先”的经验选择，不是理论最优。
# 若要调整，只改这里，然后重跑防御参数 overlay 回测与前端验收，不能直接上线。
# 防御相对流动性（v6）：单只取 20 日成交额中位数，当日门槛取防御候选池的截面中位数；
# 0.005 亿（500,000 元）是 25 万子仓位、3 天退出、10% 参与、50% 压力折扣的 2 倍安全缓冲。
LIQUIDITY_AMOUNT_WINDOW = 20
LIQUIDITY_QUANTILE = 0.50
LIQUIDITY_MIN_AMOUNT = 500_000.0

BROAD = re.compile(r"沪深300|中证500|中证1000|中证2000|上证50|中证800|全指|A500|MSCI|中证A")
THEME_PATTERNS = [
    ("金融", re.compile(r"银行|证券|保险|金融")),
    ("红利", re.compile(r"红利|低波")),
    ("公用绿电", re.compile(r"电力|公用|绿电|环保")),
    ("医药", re.compile(r"医药|医疗|生物")),
    ("消费", re.compile(r"消费|食品|白酒|家电")),
    ("科技成长", re.compile(r"科技|人工智能|AI|半导体|芯片|计算机|通信|电子|软件|创业板|科创")),
    ("军工", re.compile(r"军工|国防")),
    ("周期", re.compile(r"有色|煤炭|钢铁|化工|建材|地产|基建")),
]


def _theme(name: str | None) -> str:
    text = name or ""
    for label, pattern in THEME_PATTERNS:
        if pattern.search(text):
            return label
    return "其他"


def _breadth(
    close: pd.DataFrame,
    ma60: pd.DataFrame,
    codes: set[str],
    has_bar: pd.DataFrame | None = None,
) -> pd.Series:
    """市场广度只统计权益候选；国债 511010 只用于防御组合，不能进 breadth60 分母。"""
    columns = [code for code in close.columns if code in codes]
    valid = ma60[columns].notna()
    if has_bar is not None:
        valid = valid & has_bar[columns].astype(bool)
    return ((close[columns] > ma60[columns]) & valid).sum(axis=1) / valid.sum(axis=1).replace(0, math.nan)


def _z(series: pd.Series) -> pd.Series:
    n = int(series.notna().sum())
    if n < 2:
        return pd.Series(0.0, index=series.index)
    return ((series.rank() / (n + 1) - 0.5) * 2).fillna(0.0)


def _max_corr_with(
    history: pd.DataFrame, code: str, selected: list[str]
) -> tuple[float, str | None]:
    """与已选标的的最大正相关及对应代码；负相关是分散，不应按“重复”跳过。"""
    best_value = 0.0
    best_code: str | None = None
    for other in selected:
        pair = history[[code, other]].dropna()
        if len(pair) < 60:
            continue
        value = float(pair[code].corr(pair[other]))
        if math.isfinite(value) and value > best_value:
            best_value = value
            best_code = other
    return best_value, best_code


def _empty_build(latest: str | None, with_ma60: bool, reason: str) -> dict[str, Any]:
    """行情不足/标的不存在时的安全空结果：100% 国债，不伪造候选。"""
    return {
        "as_of": latest,
        "risk": False,
        "breadth60": None,
        "threshold": BREADTH_THRESHOLD,
        "entry": "(breadth60 < 30% 且沪深300 < MA250)",
        "exit": "(breadth60 >= 30% 或沪深300 >= MA250)",
        "hs300_below_ma250": False,
        "corr_cap": CORR_CAP,
        "equity_weight": EQUITY_WEIGHT,
        "treasury": {"code": TREASURY_CODE, "name": "国债ETF国泰", "weight": 1.0},
        "picks": [],
        "candidate_count": 0,
        "ranking": [],
        "ma60_filter": with_ma60,
        "ma60_above": 0,
        "note": reason,
    }


def _liquidity_cutoff(values: list[float], quantile: float) -> float:
    """候选成交额分位（0=最小，0.5=较低一侧中位数，1=最大）。"""
    ordered = sorted(values)
    if not ordered:
        return 0.0
    index = min(len(ordered) - 1, max(0, int((len(ordered) - 1) * quantile)))
    return ordered[index]


def build_at(
    conn: sqlite3.Connection,
    as_of: str | None = None,
    with_ma60: bool = False,
    min_amount: float = LIQUIDITY_MIN_AMOUNT,
    amount_window: int = LIQUIDITY_AMOUNT_WINDOW,
    liquidity_quantile: float | None = LIQUIDITY_QUANTILE,
    today_bars: dict[str, dict[str, Any]] | None = None,
    today_index: dict[str, Any] | None = None,
    macro_override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """按指定日期重建防御篮子；只使用 <= as_of 的数据。

    候选必须在 as_of 当天有真实 K 线；ffill 出的停牌/退市陈旧收盘不参与候选和 breadth。
    with_ma60=True 时，评分仍用全部通过硬底线的候选，只在选 top3 时跳过
    自身收盘价低于 MA60 的标的（不改变其他标的的分数）。
    min_amount/amount_window 供资金量敏感的流动性研究使用；默认按 v6 相对口径：
    单只 20 日成交额中位数，防御候选池截面中位数（liquidity_quantile）与
    资金容量下限 min_amount 取高。传 liquidity_quantile=None 可退回固定绝对门槛。
    """
    max_date = conn.execute("SELECT MAX(date) FROM etf_daily").fetchone()[0]
    target = str(as_of)[:10] if as_of else (str(max_date)[:10] if max_date else None)
    if target is None:
        return _empty_build(None, with_ma60, "暂无行情")
    if today_bars:
        # 盘中：允许 as_of 比库内最后一天新，用实时合成 bar 补今天。
        latest_ts = pd.Timestamp(target)
    else:
        latest_ts = pd.Timestamp(min(target, str(max_date)[:10])) if max_date else pd.Timestamp(target)
    latest = latest_ts.strftime("%Y-%m-%d")
    meta = pd.DataFrame(load_etf_meta(conn))
    equity = meta[
        [
            is_equity_etf(row.fund_type, row.category, row.name)
            for row in meta.itertuples(index=False)
        ]
    ].copy()
    all_codes = set(equity.code)

    start = (latest_ts - pd.Timedelta(days=260)).strftime("%Y-%m-%d")
    raw = pd.read_sql(
        "SELECT code, date, close, raw_close, volume FROM etf_daily "
        "WHERE date >= ? AND date <= ? AND close > 0 AND volume IS NOT NULL",
        conn,
        params=(start, latest),
    )
    if raw.empty:
        return _empty_build(latest, with_ma60, "行情不足")
    raw["date"] = pd.to_datetime(raw.date)
    if today_bars:
        extra = pd.DataFrame(
            [
                {
                    "code": code,
                    "date": latest_ts,
                    "close": bar.get("close"),
                    "raw_close": bar.get("raw_close", bar.get("close")),
                    "volume": bar.get("volume"),
                }
                for code, bar in today_bars.items()
                if bar.get("close") is not None
            ]
        )
        if not extra.empty:
            raw = pd.concat([raw, extra], ignore_index=True)
            raw = raw.drop_duplicates(subset=["code", "date"], keep="last")
    raw = raw[raw.code.isin(all_codes | {TREASURY_CODE})]
    if raw.empty:
        return _empty_build(latest, with_ma60, "行情不足")
    close = raw.pivot(index="date", columns="code", values="close").sort_index().ffill()
    if close.empty or latest_ts not in close.index:
        return _empty_build(latest, with_ma60, "行情不足")
    bar_mask = (
        raw.assign(_bar=1)
        .pivot(index="date", columns="code", values="_bar")
        .sort_index()
        .reindex(index=close.index, columns=close.columns)
        .fillna(0)
        .astype(bool)
    )
    # 成交额用未复权收盘；qfq close 仍用于收益/MA。窗口内 all-or-none, 缺 raw 的 code
    # 整段回退 qfq（迁移期），避免逐 bar 混基。
    raw_close_series = pd.to_numeric(raw["raw_close"], errors="coerce")
    close_series = pd.to_numeric(raw["close"], errors="coerce")
    if RAW_PRICE_FALLBACK:
        missing_codes = set(raw.loc[raw_close_series.isna(), "code"])
        amount_close = raw_close_series.where(~raw["code"].isin(missing_codes), close_series)
    else:
        amount_close = raw_close_series
    raw["amount_close"] = amount_close
    amount_price = raw.pivot(index="date", columns="code", values="amount_close").sort_index().ffill()
    amount = raw.pivot(index="date", columns="code", values="volume").sort_index().ffill() * amount_price * 100
    returns = close.pct_change(fill_method=None)

    ma60 = close.rolling(60).mean()
    breadth = _breadth(close, ma60, all_codes, bar_mask)
    breadth_now = float(breadth.get(latest_ts, math.nan))
    index = pd.read_sql(
        "SELECT date, close FROM index_daily WHERE code = '000300' AND date >= '2013-01-01' ORDER BY date",
        conn,
    )
    index["date"] = pd.to_datetime(index.date)
    if today_index and today_index.get("close") is not None:
        index = pd.concat(
            [index, pd.DataFrame([{"date": latest_ts, "close": today_index["close"]}])],
            ignore_index=True,
        ).drop_duplicates(subset=["date"], keep="last")
    hs = index.set_index("date").close.sort_index()
    hs_ma250 = hs.rolling(250).mean()
    hs_close = hs.get(latest_ts)
    hs_ma = hs_ma250.get(latest_ts, math.nan)
    hs300_below = bool(pd.notna(hs_close) and pd.notna(hs_ma) and float(hs_close) < float(hs_ma))
    # 市场状态以 fact_macro_daily 为唯一事实源；防御模块只在缺 L2 快照时回退自算。
    macro = macro_override if macro_override is not None else analytics_repo.get_macro(conn, latest)
    if macro is None:
        row = conn.execute(
            "SELECT * FROM fact_macro_daily WHERE signal_date<=? ORDER BY signal_date DESC LIMIT 1",
            (latest,),
        ).fetchone()
        macro = dict(row) if row else None
    if macro:
        if macro.get("breadth60") is not None:
            breadth_now = float(macro["breadth60"])
        hs300_below = bool(macro.get("hs300_below_ma250"))
        risk = bool(macro.get("risk_condition"))
    else:
        risk = bool(math.isfinite(breadth_now) and breadth_now < BREADTH_THRESHOLD and hs300_below)

    market = pd.read_sql(
        "SELECT date, close FROM index_daily WHERE code = '000300' AND date >= ? AND date <= ? ORDER BY date",
        conn,
        params=(start, latest),
    )
    market["date"] = pd.to_datetime(market.date)
    if today_index and today_index.get("close") is not None:
        market = pd.concat(
            [market, pd.DataFrame([{"date": latest_ts, "close": today_index["close"]}])],
            ignore_index=True,
        ).drop_duplicates(subset=["date"], keep="last")
    market = market.set_index("date").close.sort_index().pct_change(fill_method=None).dropna()
    hist = returns.loc[: latest_ts].tail(61)
    common = hist.index.intersection(market.index)
    hist = hist.loc[common]
    market = market.loc[common]
    mkt = market.iloc[1:]
    latest_codes = set(raw.loc[raw["date"] == latest_ts, "code"])

    candidates: list[dict[str, Any]] = []
    for code in hist.columns:
        if code == TREASURY_CODE or code not in all_codes:
            continue
        if code not in latest_codes:
            # 停牌/退市没有 as_of 当天真实 K 线，不能用陈旧收盘进入防御候选。
            continue
        rr = hist[code].iloc[1:].dropna()
        idx = rr.index.intersection(mkt.dropna().index)
        rr, mm = rr.loc[idx], mkt.loc[idx]
        dn = mm < 0
        if len(rr) < 50 or int(dn.sum()) < 8:
            continue
        down_mean = float(mm[dn].mean())
        if down_mean == 0:
            continue
        down_capture = float(rr[dn].mean() / down_mean)
        down_excess = float((rr[dn] - mm[dn]).mean())
        var = float(mm.var())
        beta = float(rr.cov(mm) / var) if var > 0 else math.nan
        vol = float(rr.std() * math.sqrt(252))
        dd = float(close.at[latest_ts, code] / close[code].loc[: latest_ts].tail(120).max() - 1)
        if amount_window > 1:
            series = amount[code].loc[:latest_ts].tail(amount_window).dropna()
            liq = float(series.median()) if not series.empty else math.nan
        else:
            liq = float(amount.at[latest_ts, code])
        valid_close = close[code].loc[: latest_ts].dropna()
        last_pct = (
            float(valid_close.iloc[-1] / valid_close.iloc[-2] - 1)
            if len(valid_close) >= 2 and valid_close.iloc[-2]
            else None
        )
        if not all(math.isfinite(x) for x in (down_capture, down_excess, beta, vol, dd, liq)):
            continue
        if down_capture >= 1.0 or beta >= 1.0:
            continue
        ma = ma60.at[latest_ts, code] if code in ma60.columns else math.nan
        ma60_ok = bool(
            pd.notna(ma)
            and pd.notna(close.at[latest_ts, code])
            and float(close.at[latest_ts, code]) >= float(ma)
        )
        candidates.append(
            {
                "code": code,
                "name": meta.set_index("code").name.get(code),
                "theme": _theme(meta.set_index("code").name.get(code)),
                "last_pct": round(last_pct, 6) if last_pct is not None else None,
                "down_capture": round(down_capture, 4),
                "down_excess": round(down_excess, 5),
                "beta": round(beta, 3),
                "vol": round(vol, 4),
                "dd120": round(dd, 4),
                "amount_yi": round(liq / 1e8, 2),
                "ma60_ok": ma60_ok,
                "liq_value": liq,
            }
        )
    cutoff = float(min_amount)
    if liquidity_quantile is not None and candidates:
        cutoff = max(cutoff, _liquidity_cutoff([float(c["liq_value"]) for c in candidates], liquidity_quantile))
    if cutoff > 0:
        candidates = [c for c in candidates if float(c["liq_value"]) >= cutoff]
    for candidate in candidates:
        candidate.pop("liq_value", None)
    frame = pd.DataFrame(candidates).set_index("code") if candidates else pd.DataFrame()
    if frame.empty:
        picks: list[dict[str, Any]] = []
        vol_map: dict[str, float] = {}
        corr_values: dict[str, float] = {}
        corr_with_values: dict[str, str | None] = {}
        ranking: list[dict[str, Any]] = []
    else:
        frame["z_down_capture"] = _z(-frame["down_capture"])
        frame["z_down_excess"] = _z(frame["down_excess"])
        frame["z_beta"] = _z(-frame["beta"])
        frame["z_vol"] = _z(-frame["vol"])
        frame["z_dd120"] = _z(frame["dd120"])
        frame["score"] = (
            frame["z_down_capture"]
            + frame["z_down_excess"]
            + frame["z_beta"]
            + frame["z_vol"]
            + frame["z_dd120"]
        ) / 5
        frame = frame.sort_values("score", ascending=False)
        history = returns.loc[: latest_ts].tail(120)
        selected: list[str] = []
        corr_values: dict[str, float] = {}
        corr_with_values: dict[str, str | None] = {}
        ranking: list[dict[str, Any]] = []
        for code in frame.index:
            corr, corr_with = _max_corr_with(history, code, selected) if selected else (0.0, None)
            row = frame.loc[code]
            if with_ma60 and not bool(row["ma60_ok"]):
                status, status_kind = "MA60 水下", "ma60_below"
            elif len(selected) >= 3:
                status, status_kind = "top3 已满", "top3_full"
            elif not selected or corr <= CORR_CAP:
                selected.append(code)
                corr_values[code] = round(float(corr), 3)
                corr_with_values[code] = corr_with
                status, status_kind = "入选", "selected"
            else:
                status, status_kind = f"相关性 {corr:.2f} > {CORR_CAP:.2f}", "corr"
            ranking.append(
                {
                    "rank": len(ranking) + 1,
                    "code": code,
                    "name": row["name"],
                    "theme": row["theme"],
                    "last_pct": row["last_pct"],
                    "score": round(float(row["score"]), 4),
                    "score_parts": {
                        "down_capture": round(float(row["z_down_capture"]), 4),
                        "down_excess": round(float(row["z_down_excess"]), 4),
                        "beta": round(float(row["z_beta"]), 4),
                        "vol": round(float(row["z_vol"]), 4),
                        "dd120": round(float(row["z_dd120"]), 4),
                    },
                    "down_capture": row["down_capture"],
                    "down_excess": row["down_excess"],
                    "beta": row["beta"],
                    "vol": row["vol"],
                    "dd120": row["dd120"],
                    "amount_yi": row["amount_yi"],
                    "ma60_ok": bool(row["ma60_ok"]),
                    "corr_max": round(float(corr), 3),
                    "corr_with": corr_with,
                    "selected": code in selected,
                    "status": status,
                    "status_kind": status_kind,
                }
            )
        vol_map = {c: float(frame.loc[c, "vol"]) for c in selected}
        weights = _weights(selected, vol_map)
        picks = [
            {
                **frame.loc[c].to_dict(),
                "code": c,
                "name": frame.loc[c, "name"],
                "score": round(float(frame.loc[c, "score"]), 4),
                "weight": weights.get(c, 0.0),
                "corr_max": corr_values.get(c, 0.0),
                "corr_with": corr_with_values.get(c),
            }
            for c in selected
        ]
    treasury = {"code": TREASURY_CODE, "name": "国债ETF国泰", "weight": round(1 - sum(p["weight"] for p in picks), 6)}
    return {
        "as_of": latest,
        "risk": risk,
        "breadth60": round(breadth_now, 4) if math.isfinite(breadth_now) else None,
        "threshold": BREADTH_THRESHOLD,
        "entry": "(breadth60 < 30% 且沪深300 < MA250)",
        "exit": "(breadth60 >= 30% 或沪深300 >= MA250)",
        "hs300_below_ma250": hs300_below,
        "corr_cap": CORR_CAP,
        "equity_weight": EQUITY_WEIGHT,
        "treasury": treasury,
        "picks": picks,
        "candidate_count": len(candidates),
        "liquidity_cutoff_yi": round(cutoff / 1e8, 4) if cutoff else None,
        "ma60_filter": with_ma60,
        "ma60_above": int(frame["ma60_ok"].sum()) if not frame.empty else 0,
        "ranking": ranking,
        "note": (
            "防御篮子计算（防御排名与全天候防御共用），不自动交易；40% 动态权益 + 60% 国债（回测经验参数），"
            "相关性 <= 0.8；防御条件为 breadth60<30% 且沪深300<MA250；MA60 水下标的只在评分后跳过。"
        ),
    }
