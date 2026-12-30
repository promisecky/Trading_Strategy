"""宏观日度广度快照：权益 ETF 的 MA60 水位、主题聚合与今日实时阈值。

页面读取 fact_macro_breadth，收盘链物化一次；避免每次请求重算 2013 年以来全历史。
ma59 = 最近 59 个收盘均值，是“今日现价高于 MA60”的等价阈值（今日收盘尚未产生）。
"""
from __future__ import annotations

import math
import sqlite3
import statistics
from typing import Any

import pandas as pd

from pentad.core.config import RAW_PRICE_FALLBACK
from pentad.core.contracts import BREADTH_THRESHOLD
from pentad.finance.macro.data import store as analytics_repo
from pentad.finance.marketdata_api import is_equity_etf, load_etf_meta
from pentad.finance.rankings import themes

# 主题归一: themes.theme_of 对认不出的名字会退回 ETF 前缀, 用于表格足够细;
# 热力图只保留可比较的粗分组, 其余并入“其他”。
_BROAD = {"沪深300", "中证A500", "中证A50", "中证500", "中证1000", "中证2000", "上证50", "A100"}
_GROUPS = {
    "科创", "创业板", "北证", "半导体", "医药", "消费", "新能源", "军工", "金融",
    "地产基建", "有色", "周期资源", "TMT", "红利", "风格", "农业", "公用事业", "高端制造",
}


def _group_theme(theme: str) -> str:
    if theme in _BROAD:
        return "宽基"
    return theme if theme in _GROUPS else "其他"


def _round(value: float | None) -> float | None:
    return None if value is None else round(float(value), 6)


def _pct_at(close: pd.Series, n: int) -> float | None:
    if len(close) <= n or close.iloc[-1 - n] is None or close.iloc[-1 - n] <= 0:
        return None
    return float(close.iloc[-1] / close.iloc[-1 - n] - 1)


def _summarize(signal_date: str, macro: dict[str, Any], etfs: list[dict[str, Any]]) -> dict[str, Any]:
    above = sum(1 for row in etfs if row["above"])
    valid_n = len(etfs)
    ret1 = [row["ret1"] for row in etfs if row["ret1"] is not None]
    ret1_up = sum(1 for value in ret1 if value > 0)
    ret1_down = sum(1 for value in ret1 if value < 0)
    ret1_flat = len(ret1) - ret1_up - ret1_down
    ret5 = [row["ret5"] for row in etfs if row["ret5"] is not None]
    ret20 = [row["ret20"] for row in etfs if row["ret20"] is not None]
    theme_map: dict[str, dict[str, Any]] = {}
    for row in etfs:
        item = theme_map.setdefault(
            row["group"],
            {"theme": row["group"], "valid": 0, "above": 0, "deviations": [], "ret5": []},
        )
        item["valid"] += 1
        item["above"] += 1 if row["above"] else 0
        item["deviations"].append(float(row["deviation"]))
        if row["ret5"] is not None:
            item["ret5"].append(float(row["ret5"]))
    theme_rows = []
    for item in theme_map.values():
        theme_rows.append(
            {
                "theme": item["theme"],
                "valid": item["valid"],
                "above": item["above"],
                "ratio": round(item["above"] / item["valid"], 6) if item["valid"] else None,
                "median_deviation": round(statistics.median(item["deviations"]), 6) if item["deviations"] else None,
                "median_ret5": round(statistics.median(item["ret5"]), 6) if item["ret5"] else None,
            }
        )
    theme_rows.sort(key=lambda item: (-item["valid"], item["theme"]))
    return {
        "date": signal_date,
        "value": macro.get("breadth60"),
        "computed_value": round(above / valid_n, 6) if valid_n else None,
        "threshold": macro.get("breadth_threshold", BREADTH_THRESHOLD),
        "valid": valid_n,
        "above": above,
        "below": valid_n - above,
        "ret1_valid": len(ret1),
        "ret1_up": ret1_up,
        "ret1_down": ret1_down,
        "ret1_flat": ret1_flat,
        "ret1_up_ratio": round(ret1_up / len(ret1), 6) if ret1 else None,
        "ret1_down_ratio": round(ret1_down / len(ret1), 6) if ret1 else None,
        "ret1_flat_ratio": round(ret1_flat / len(ret1), 6) if ret1 else None,
        "median_ret1": round(statistics.median(ret1), 6) if ret1 else None,
        "ret5_up_ratio": round(sum(v > 0 for v in ret5) / len(ret5), 6) if ret5 else None,
        "ret20_up_ratio": round(sum(v > 0 for v in ret20) / len(ret20), 6) if ret20 else None,
        "median_ret5": round(statistics.median(ret5), 6) if ret5 else None,
        "median_ret20": round(statistics.median(ret20), 6) if ret20 else None,
        "etfs": etfs,
        "themes": theme_rows,
    }


def _empty(signal_date: str, macro: dict[str, Any]) -> dict[str, Any]:
    return _summarize(signal_date, macro, [])


def equity_codes(conn: sqlite3.Connection) -> set[str]:
    """宏观广度/防御共用的权益 ETF 池：以 etf_category 分类为准的统一口径。"""
    return {
        str(row["code"])
        for row in load_etf_meta(conn)
        if is_equity_etf(row.get("fund_type"), row.get("category"), row.get("name"))
    }


def build_snapshot(conn: sqlite3.Connection, signal_date: str, macro: dict[str, Any] | None) -> dict[str, Any]:
    """从原始日线重算一日快照；只在物化/旧库兜底时调用，单次约 20–30 秒。"""
    macro = macro or {}
    codes = equity_codes(conn)
    meta = pd.read_sql("SELECT code, name FROM etfs", conn)
    names = meta.set_index("code")["name"].to_dict() if not meta.empty else {}

    raw = pd.read_sql(
        "SELECT code, date, close, raw_close, volume FROM etf_daily "
        "WHERE date >= 2013-01-01 AND date <= ? AND close > 0 ORDER BY code, date",
        conn,
        params=(signal_date,),
    )
    if raw.empty:
        return _empty(signal_date, macro)
    raw = raw[raw["code"].isin(codes)].copy()
    raw["date"] = pd.to_datetime(raw["date"])
    close = raw.pivot(index="date", columns="code", values="close").sort_index().ffill()
    volume = raw.pivot(index="date", columns="code", values="volume").sort_index()
    has_bar = (
        raw.assign(_bar=1)
        .pivot(index="date", columns="code", values="_bar")
        .sort_index()
        .reindex(index=close.index, columns=close.columns)
        .fillna(0)
        .astype(bool)
    )
    ma60 = close.rolling(60).mean()
    valid = ma60.iloc[-1].notna() & has_bar.iloc[-1]
    last = close.iloc[-1]
    raw_last = raw.sort_values("date").groupby("code").tail(1).set_index("code")["raw_close"].to_dict()
    ma_last = ma60.iloc[-1]
    vol5 = volume.tail(5).mean()

    shares_start = (pd.Timestamp(signal_date) - pd.Timedelta(days=10)).strftime("%Y-%m-%d")
    shares = pd.read_sql(
        "SELECT code, date, shares_yi FROM etf_shares WHERE date >= ? AND date <= ?",
        conn,
        params=(shares_start, signal_date),
    )
    shares_last: dict[str, float] = {}
    if not shares.empty:
        shares = shares.sort_values("date").groupby("code").tail(1)
        shares_last = {
            str(row.code): float(row.shares_yi)
            for row in shares.itertuples(index=False)
            if pd.notna(row.shares_yi)
        }

    rows: list[dict[str, Any]] = []
    for code in close.columns:
        if not bool(valid.get(code, False)):
            continue
        price = float(last[code])
        raw_value = raw_last.get(code)
        if pd.notna(raw_value):
            raw_price: float | None = float(raw_value)
        elif RAW_PRICE_FALLBACK:
            raw_price = price
        else:
            raw_price = None
        ma = float(ma_last[code])
        if not price or not ma:
            continue
        history = close[code]
        ma59 = float(history.iloc[-59:].mean()) if len(history) >= 59 else None
        if ma59 is not None and not math.isfinite(ma59):
            ma59 = None
        theme = themes.theme_of(names.get(str(code)))
        group = _group_theme(theme)
        amount = vol5.get(code)
        # volume 单位为手(1 手=100 份)，成交额(亿) = 手 × 100 × 未复权价 / 1e8。
        amount_yi = (
            float(amount) * 100 * raw_price / 1e8
            if raw_price is not None and pd.notna(amount)
            else None
        )
        aum_yi = (
            shares_last.get(str(code), 0.0) * raw_price
            if raw_price is not None and str(code) in shares_last
            else None
        )
        rows.append(
            {
                "code": str(code),
                "name": names.get(str(code)),
                "theme": theme,
                "group": group,
                "close": round(price, 4),
                "ma60": round(ma, 4),
                "ma59": None if ma59 is None else round(ma59, 4),
                "deviation": round(price / ma - 1, 6),
                "above": bool(price > ma),
                "ret1": _round(_pct_at(history, 1)),
                "ret5": _round(_pct_at(history, 5)),
                "ret20": _round(_pct_at(history, 20)),
                "amount_yi": round(amount_yi, 3) if amount_yi is not None else None,
                "aum_yi": round(aum_yi, 2) if aum_yi is not None else None,
            }
        )

    rows.sort(key=lambda row: (-float(row["deviation"]), row["code"]))
    return _summarize(signal_date, macro, rows)


def load_snapshot(conn: sqlite3.Connection, signal_date: str, macro: dict[str, Any] | None) -> dict[str, Any] | None:
    """读取物化快照；没有物化行时返回 None，由调用方决定是否现场重算。"""
    rows = analytics_repo.list_macro_breadth(conn, signal_date)
    if not rows:
        return None
    etfs: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item.pop("signal_date", None)
        item["group"] = item.pop("group_name", "其他")
        item["above"] = bool(item["above"])
        etfs.append(item)
    return _summarize(signal_date, macro or {}, etfs)

