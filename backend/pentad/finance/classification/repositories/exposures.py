"""ETF 静态行业暴露：多行业权重 CSV 的校验、落库同步与读取。

行业暴露独立于单值策略分类：`etf_category.industry` 仍表示主行业，本表记录一只
行业主题 ETF 对多个行业的暴露权重（权重合计 1）。拆分风险按活跃行业中的最大
暴露判断是否命中，同一只 ETF 同一时点最多扣一次；静态文件是唯一事实源。
"""

from __future__ import annotations

import csv
import math
import sqlite3
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.classification.categories import INDUSTRY_THEME, INDUSTRY_VALUES
from pentad.finance.classification.repositories import metadata as metadata_repo

STATIC_EXPOSURES_PATH = Path(__file__).resolve().parents[1] / "etf_industry_exposures_static.csv"


@dataclass(frozen=True)
class StaticExposure:
    """静态行业暴露清单中的一行：ETF 代码、行业与权重。"""

    code: str
    industry: str
    weight: float


@lru_cache(maxsize=1)
def load_static_exposures(path: str | None = None) -> tuple[StaticExposure, ...]:
    """读取并校验静态行业暴露 CSV；权重按代码合计必须为 1。"""
    csv_path = Path(path) if path else STATIC_EXPOSURES_PATH
    result: list[StaticExposure] = []
    seen: set[tuple[str, str]] = set()
    totals: dict[str, float] = defaultdict(float)
    with csv_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            code = str(row.get("code") or "").strip()
            industry = str(row.get("industry") or "").strip()
            try:
                weight = float(str(row.get("weight") or "").strip())
            except ValueError as exc:
                raise ValueError(f"{code}: 非法权重") from exc
            if not code:
                raise ValueError("静态行业暴露清单存在空代码")
            if industry not in INDUSTRY_VALUES:
                raise ValueError(f"{code}: 未知行业 {industry}")
            if not math.isfinite(weight) or weight <= 0 or weight > 1:
                raise ValueError(f"{code}: 权重需在 (0, 1] 之间: {weight}")
            if (code, industry) in seen:
                raise ValueError(f"{code}: 行业重复 {industry}")
            seen.add((code, industry))
            totals[code] += weight
            result.append(StaticExposure(code=code, industry=industry, weight=weight))
    for code, total in totals.items():
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"{code}: 行业暴露权重合计为 {total:.6f}，必须等于 1")
    return tuple(result)


def static_exposures_by_code(path: str | None = None) -> dict[str, dict[str, float]]:
    """按代码聚合静态行业暴露：{code: {industry: weight}}。"""
    grouped: dict[str, dict[str, float]] = defaultdict(dict)
    for item in load_static_exposures(path):
        grouped[item.code][item.industry] = item.weight
    return dict(grouped)


def ensure_exposure_schema(conn: sqlite3.Connection) -> None:
    """创建行业暴露表与行业索引；不改变已有数据。"""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS etf_industry_exposure (
            code TEXT NOT NULL,
            industry TEXT NOT NULL,
            weight REAL NOT NULL,
            PRIMARY KEY (code, industry)
        );
        CREATE INDEX IF NOT EXISTS idx_etf_industry_exposure_industry
            ON etf_industry_exposure (industry);
        """
    )


def sync_static_exposures(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """仅为尚无暴露记录的行业主题 ETF 播种默认暴露；不改写已有暴露。

    暴露现在支持网页/Agent 手工维护，静态 CSV 仅作首次默认值；已有记录保持，
    新代码若未出现在静态清单中，则由读取层按主行业 100% 兜底。
    """
    conn = conn or get_conn()
    ensure_exposure_schema(conn)
    category_rows = conn.execute(
        "SELECT code, industry FROM etf_category WHERE category=?",
        (INDUSTRY_THEME,),
    ).fetchall()
    primary_by_code = {
        str(row[0]): str(row[1]) for row in category_rows if row[1] not in (None, "")
    }
    static = static_exposures_by_code()
    existing_codes = {
        str(row[0])
        for row in conn.execute("SELECT DISTINCT code FROM etf_industry_exposure")
    }
    inserted_codes: list[str] = []
    upserts: list[tuple[str, str, float]] = []
    for code, exposure in static.items():
        primary = primary_by_code.get(code)
        if primary is None or code in existing_codes:
            continue
        if primary not in exposure:
            raise ValueError(f"{code}: 静态行业暴露缺少主行业 {primary}")
        inserted_codes.append(code)
        for industry, weight in exposure.items():
            upserts.append((code, industry, weight))
    if upserts:
        with conn:
            conn.executemany(
                "INSERT INTO etf_industry_exposure (code, industry, weight) VALUES (?, ?, ?)",
                upserts,
            )
    return {
        "synced": len(primary_by_code),
        "inserted": len(inserted_codes),
        "updated": 0,
        "removed": 0,
        "changed": len(inserted_codes),
        "sample_codes": inserted_codes[:10],
    }


def _collect_exposure_rows(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """收集全部行业主题 ETF 的暴露明细（静态表优先，缺行时按主行业 1.0 兜底）。"""
    categories: dict[str, dict[str, Any]] = {}
    for row in conn.execute(
        "SELECT e.code, e.name, e.fund_type, e.status, c.industry "
        "FROM etfs e JOIN etf_category c ON c.code=e.code "
        "WHERE c.category=? ORDER BY e.code",
        (INDUSTRY_THEME,),
    ):
        categories[str(row[0])] = {
            "code": str(row[0]),
            "name": str(row[1]) if row[1] is not None else "",
            "fund_type": row[2],
            "status": str(row[3]),
            "primary_industry": str(row[4]) if row[4] is not None else None,
        }
    exposure_by_code: dict[str, dict[str, float]] = defaultdict(dict)
    try:
        for row in conn.execute(
            "SELECT code, industry, weight FROM etf_industry_exposure"
        ):
            code = str(row[0])
            if code in categories and float(row[2] or 0) > 0:
                exposure_by_code[code][str(row[1])] = float(row[2])
    except sqlite3.Error:
        pass
    industry_labels = {
        item.value: item.label for item in metadata_repo.list_industries(conn)
    }
    rows: list[dict[str, Any]] = []
    for code, meta in categories.items():
        primary = meta["primary_industry"]
        weights = exposure_by_code.get(code) or ({primary: 1.0} if primary else {})
        exposures = [
            {
                "industry": industry,
                "label": industry_labels.get(industry, industry),
                "weight": round(weight, 6),
                "is_primary": industry == primary,
            }
            for industry, weight in sorted(
                weights.items(), key=lambda item: (-item[1], item[0])
            )
        ]
        rows.append(
            {
                **meta,
                "primary_label": industry_labels.get(primary, primary) if primary else None,
                "exposures": exposures,
                "multi": len(exposures) > 1,
            }
        )
    return rows


def exposure_summary(conn: sqlite3.Connection | None = None) -> dict[str, Any]:
    """返回行业暴露总览统计（覆盖代码数、多行业/单行业、暴露记录数）。"""
    conn = conn or get_conn()
    rows = _collect_exposure_rows(conn)
    multi = sum(1 for row in rows if row["multi"])
    covered_industries = {
        item["industry"] for row in rows for item in row["exposures"] if item["weight"] > 0
    }
    return {
        "total": len(rows),
        "multi": multi,
        "single": len(rows) - multi,
        "exposure_rows": sum(len(row["exposures"]) for row in rows),
        "industries_covered": len(covered_industries),
    }


def list_industry_exposures(
    q: str | None = None,
    industry: str | None = None,
    multi_only: bool = False,
    page: int = 1,
    page_size: int = 50,
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """行业暴露分页读模型：支持搜索、行业/多行业过滤，多行业产品优先展示。"""
    valid_industries = {item.value for item in metadata_repo.list_industries(conn or get_conn())}
    if industry is not None and industry not in valid_industries:
        raise ValueError(f"未知行业: {industry}")
    if page < 1:
        raise ValueError("page 必须大于等于 1")
    if page_size < 1 or page_size > 200:
        raise ValueError("page_size 需在 1-200 之间")
    conn = conn or get_conn()
    rows = _collect_exposure_rows(conn)
    summary = {
        "total": len(rows),
        "multi": sum(1 for row in rows if row["multi"]),
        "single": sum(1 for row in rows if not row["multi"]),
        "exposure_rows": sum(len(row["exposures"]) for row in rows),
        "industries_covered": len(
            {item["industry"] for row in rows for item in row["exposures"]}
        ),
    }
    filtered: list[dict[str, Any]] = []
    for row in rows:
        if multi_only and not row["multi"]:
            continue
        if industry and not any(item["industry"] == industry for item in row["exposures"]):
            continue
        if q:
            needle = q.strip().lower()
            if needle and needle not in row["code"].lower() and needle not in row["name"].lower():
                continue
        filtered.append(row)
    filtered.sort(key=lambda row: (0 if row["multi"] else 1, row["code"]))
    total = len(filtered)
    start = (page - 1) * page_size
    return {
        "summary": summary,
        "rows": filtered[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
    }
