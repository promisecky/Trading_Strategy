"""全量 ETF 清单源：东财实时列表(akshare) 优先, 天天基金静态清单兜底。

静态清单 fundcode_search.js 在公司网络直连可达(push2delay 行情域不可达),
包含全市场场内 ETF(代码/名称/类型), 但无实时成交额; 快照优先是因为它带
成交额与实时价格。上市日期、跟踪指数等字段本期不取(需逐只访问, 成本高)。
"""

from __future__ import annotations

import json
import urllib.request

from pentad.core.config import HTTP_TIMEOUT

_FUNDCODE_URL = "https://fund.eastmoney.com/js/fundcode_search.js"
_VALID_PREFIXES = ("51", "52", "56", "58", "15", "16")


def parse_fundcode_rows(text: str) -> list[dict]:
    """解析 fundcode_search.js 文本为 [{code, name, fund_type}](纯函数)。"""
    try:
        payload = text[text.index("=") + 1 : text.rindex(";")]
        data = json.loads(payload)
    except (ValueError, json.JSONDecodeError):
        return []
    result = []
    for entry in data:
        if len(entry) < 4:
            continue
        code, name, fund_type = str(entry[0]).strip(), str(entry[2]).strip(), str(entry[3]).strip()
        if code[:2] not in _VALID_PREFIXES or "ETF" not in name.upper() or "联接" in name:
            continue
        result.append({"code": code, "name": name, "fund_type": fund_type, "price": None, "amount_yi": None})
    return result


def _fetch_fundcode_list() -> list[dict]:
    try:
        req = urllib.request.Request(_FUNDCODE_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=HTTP_TIMEOUT) as resp:
            return parse_fundcode_rows(resp.read().decode("utf-8", "ignore"))
    except Exception as e:
        print(f"[FETCH] fundcode_search list failed: {e}")
        return []


def _fetch_spot_list() -> list[dict]:
    try:
        import akshare as ak

        df = ak.fund_etf_spot_em()
        if df is None or df.empty:
            return []
        result = []
        for _, row in df.iterrows():
            code = str(row.get("代码", "")).strip()
            if not code.isdigit() or code[:2] not in _VALID_PREFIXES:
                continue
            result.append(
                {
                    "code": code,
                    "name": str(row.get("名称", "")).strip(),
                    "fund_type": None,
                    "price": _to_float(row.get("最新价")),
                    "amount_yi": _to_float(row.get("成交额")),
                }
            )
        return result
    except Exception as e:
        print(f"[FETCH] etf spot list failed: {e}")
        return []


def fetch_etf_list() -> list[dict]:
    """全量 ETF 清单; 两个源都失败时返回空列表(调用方保留存量不清空)。

    实时快照没有基金类型；用静态清单补 fund_type，避免新 ETF 因类型缺失无法进入核心池。
    静态清单失败时保留实时快照，已有类型由 upsert 的 COALESCE 保留。
    """
    spot = _fetch_spot_list()
    meta = {row["code"]: row for row in _fetch_fundcode_list()}
    if spot:
        for row in spot:
            known = meta.get(row["code"])
            if known and known.get("fund_type"):
                row["fund_type"] = known["fund_type"]
        return spot
    if meta:
        print(f"[FETCH] etf list via fundcode_search fallback: {len(meta)} 只")
    return list(meta.values())


def _to_float(value: object) -> float | None:
    try:
        if value is None:
            return None
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
