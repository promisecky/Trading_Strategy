"""ETF 分类关联、行业暴露与选项的网页/Agent 写入入口。

所有派生相关变更统一通过 `changes.bump_category_revision` 递增分类版本并写
`etf_data_change`（category，repair_from=2015-01-01），由既有修复链路重算历史。
只改标签/描述/排序的元数据编辑不触碰派生版本。
"""

from __future__ import annotations

import math
import sqlite3
from collections.abc import Iterable, Mapping
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.classification.categories import INDUSTRY_THEME
from pentad.finance.classification.repositories import metadata as metadata_repo
from pentad.finance.quality.changes import bump_category_revision


def _require_etf(conn: sqlite3.Connection, code: str) -> dict[str, Any]:
    row = conn.execute("SELECT code, name, status FROM etfs WHERE code=?", (code,)).fetchone()
    if row is None:
        raise ValueError(f"未知 ETF 代码: {code}")
    return {"code": str(row[0]), "name": str(row[1] or ""), "status": str(row[2])}


def _normalize_exposures(
    conn: sqlite3.Connection, raw: Iterable[Mapping[str, Any]]
) -> dict[str, float]:
    valid = metadata_repo.industry_map(conn)
    result: dict[str, float] = {}
    for item in raw:
        industry = str(item.get("industry") or "").strip()
        try:
            weight = float(item.get("weight"))
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{industry}: 非法暴露权重") from exc
        if industry not in valid:
            raise ValueError(f"未知行业: {industry}")
        if not math.isfinite(weight) or weight <= 0 or weight > 1:
            raise ValueError(f"{industry}: 暴露权重需在 (0, 1] 之间")
        if industry in result:
            raise ValueError(f"行业暴露重复: {industry}")
        result[industry] = round(weight, 6)
    if not result:
        raise ValueError("行业暴露不能为空")
    total = sum(result.values())
    if abs(total - 1.0) > 1e-4:
        raise ValueError(f"行业暴露权重合计必须为 100%，当前 {total * 100:.2f}%")
    return result


def _validate_primary_exposure(primary: str, exposures: Mapping[str, float]) -> None:
    if primary not in exposures:
        raise ValueError(f"行业暴露必须包含主行业 {primary}")
    max_weight = max(exposures.values())
    if exposures[primary] + 1e-9 < max_weight:
        raise ValueError(f"主行业 {primary} 的暴露权重必须是最大权重")


def _existing_exposures(conn: sqlite3.Connection, code: str) -> dict[str, float]:
    rows = conn.execute(
        "SELECT industry, weight FROM etf_industry_exposure WHERE code=?", (code,)
    ).fetchall()
    return {str(row[0]): float(row[1]) for row in rows}


def _replace_exposures(conn: sqlite3.Connection, code: str, exposures: Mapping[str, float]) -> None:
    conn.execute("DELETE FROM etf_industry_exposure WHERE code=?", (code,))
    conn.executemany(
        "INSERT INTO etf_industry_exposure (code, industry, weight) VALUES (?, ?, ?)",
        [(code, industry, weight) for industry, weight in exposures.items()],
    )


def save_category_association(
    payload: Mapping[str, Any], conn: sqlite3.Connection | None = None
) -> dict[str, Any]:
    """新增/修改单只 ETF 的分类、主行业、板块与可选多行业暴露。"""
    conn = conn or get_conn()
    metadata_repo.ensure_metadata_schema(conn)
    code = str(payload.get("code") or "").strip()
    category = str(payload.get("category") or "").strip()
    if not code:
        raise ValueError("code 不能为空")
    _require_etf(conn, code)
    categories = metadata_repo.category_map(conn)
    if category not in categories:
        raise ValueError(f"未知分类: {category}")
    category_option = categories[category]
    industries = metadata_repo.industry_map(conn)
    boards = metadata_repo.board_map(conn)

    raw_industry = payload.get("industry")
    if category_option.allow_industry:
        industry = str(raw_industry or "").strip() or None
        if industry is None:
            raise ValueError(f"分类 {category} 需要主行业")
        if industry not in industries:
            raise ValueError(f"未知行业: {industry}")
    else:
        if raw_industry not in (None, ""):
            raise ValueError(f"分类 {category} 不允许设置行业")
        industry = None

    raw_board = payload.get("board")
    if category_option.allow_board:
        board = str(raw_board or "").strip() or None
        if board is not None and board not in boards:
            raise ValueError(f"未知板块: {board}")
    else:
        if raw_board not in (None, ""):
            raise ValueError(f"分类 {category} 不允许设置板块")
        board = None

    old_row = conn.execute(
        "SELECT category, industry, board FROM etf_category WHERE code=?", (code,)
    ).fetchone()
    old = (
        (str(old_row[0]), old_row[1] or None, old_row[2] or None)
        if old_row is not None
        else None
    )
    old_exposures = _existing_exposures(conn, code)

    exposures_to_save: dict[str, float] | None = None
    if category == INDUSTRY_THEME:
        raw_exposures = payload.get("exposures")
        if raw_exposures is not None:
            exposures_to_save = _normalize_exposures(conn, raw_exposures)
        elif old is not None and old[0] == INDUSTRY_THEME and old_exposures:
            exposures_to_save = old_exposures
        elif old_exposures:
            exposures_to_save = old_exposures
        else:
            assert industry is not None
            exposures_to_save = {industry: 1.0}
        _validate_primary_exposure(industry, exposures_to_save)
    else:
        exposures_to_save = {}

    new_key = (category, industry, board, tuple(sorted((exposures_to_save or {}).items())))
    old_key = (
        (old[0], old[1], old[2], tuple(sorted(old_exposures.items())))
        if old is not None
        else None
    )
    changed = new_key != old_key
    if changed:
        with conn:
            conn.execute(
                "INSERT INTO etf_category (code, category, industry, board) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(code) DO UPDATE SET category=excluded.category, "
                "industry=excluded.industry, board=excluded.board",
                (code, category, industry, board),
            )
            if category == INDUSTRY_THEME and exposures_to_save:
                _replace_exposures(conn, code, exposures_to_save)
            else:
                conn.execute("DELETE FROM etf_industry_exposure WHERE code=?", (code,))
            parts = []
            if old is None:
                parts.append(f"新增分类关联 {code}: {category}")
            else:
                if old[0] != category:
                    parts.append(f"分类 {old[0]}->{category}")
                if old[1] != industry:
                    parts.append(f"行业 {old[1] or '-'}->{industry or '-'}")
                if old[2] != board:
                    parts.append(f"板块 {old[2] or '-'}->{board or '-'}")
                if old_exposures != (exposures_to_save or {}):
                    parts.append("更新行业暴露")
            if not parts:
                parts.append(f"更新分类关联 {code}")
            bump_category_revision(conn, code=code, detail=f"ETF 分类管理: {code} " + "；".join(parts))
    return {
        "code": code,
        "category": category,
        "industry": industry,
        "board": board,
        "exposures": [
            {"industry": ind, "weight": round(w, 6)}
            for ind, w in sorted((exposures_to_save or {}).items(), key=lambda x: (-x[1], x[0]))
        ],
        "changed": changed,
    }


def delete_category_association(
    code: str, conn: sqlite3.Connection | None = None
) -> dict[str, Any]:
    """删除 ETF 分类关联与暴露（该 ETF 变为未分类，不再进入任何分类池）。"""
    conn = conn or get_conn()
    metadata_repo.ensure_metadata_schema(conn)
    code = str(code or "").strip()
    exists = conn.execute("SELECT 1 FROM etf_category WHERE code=?", (code,)).fetchone()
    if exists is None:
        raise ValueError(f"分类关联不存在: {code}")
    with conn:
        conn.execute("DELETE FROM etf_category WHERE code=?", (code,))
        conn.execute("DELETE FROM etf_industry_exposure WHERE code=?", (code,))
        bump_category_revision(conn, code=code, detail=f"ETF 分类管理: 移除 {code} 分类关联")
    return {"deleted": code}


def save_industry_exposures(
    code: str,
    exposures: Iterable[Mapping[str, Any]],
    conn: sqlite3.Connection | None = None,
) -> dict[str, Any]:
    """整体替换某只行业主题 ETF 的多行业暴露；主行业必须存在且权重最大。"""
    conn = conn or get_conn()
    metadata_repo.ensure_metadata_schema(conn)
    code = str(code or "").strip()
    row = conn.execute(
        "SELECT c.category, c.industry FROM etf_category c WHERE c.code=?", (code,)
    ).fetchone()
    if row is None or str(row[0]) != INDUSTRY_THEME:
        raise ValueError(f"{code} 不是行业主题 ETF，无法设置行业暴露")
    primary = str(row[1]) if row[1] is not None else None
    if not primary:
        raise ValueError(f"{code} 缺少主行业")
    normalized = _normalize_exposures(conn, exposures)
    _validate_primary_exposure(primary, normalized)
    old = _existing_exposures(conn, code)
    changed = old != normalized
    if changed:
        with conn:
            _replace_exposures(conn, code, normalized)
            bump_category_revision(
                conn,
                code=code,
                detail=f"ETF 行业暴露变更: {code} " + ", ".join(
                    f"{ind}={weight:.2f}"
                    for ind, weight in sorted(normalized.items(), key=lambda x: (-x[1], x[0]))
                ),
            )
    return {
        "code": code,
        "changed": changed,
        "exposures": [
            {"industry": ind, "weight": round(w, 6)}
            for ind, w in sorted(normalized.items(), key=lambda x: (-x[1], x[0]))
        ],
    }
