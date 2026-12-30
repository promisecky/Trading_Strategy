"""ETF 分类域服务：分类/暴露/元数据的页面级只读聚合与受控写入。

分层位置：classification 域实现（`classification_api` 的 ClassificationReader/Writer）。
写入全部薄委托 `repositories/classification_admin|metadata|categories`，是分类表
唯一写入口；读方法严格只读。原属 marketdata 的 `EtfCatalogReader` 分类部分与
`MarketDataWriter` 分类方法迁移至此（2026-12-29 域拆分）。
"""

from __future__ import annotations

import sqlite3
from typing import Any

from pentad.core.db import get_conn
from pentad.finance.classification.categories import INDUSTRY_THEME
from pentad.finance.classification.repositories import categories as category_repo
from pentad.finance.classification.repositories import classification_admin as admin
from pentad.finance.classification.repositories import exposures as exposure_repo
from pentad.finance.classification.repositories import metadata as metadata_repo


def _conn(conn: sqlite3.Connection | None) -> sqlite3.Connection:
    return conn or get_conn()


class ClassificationService:
    """实现 ClassificationReader / ClassificationWriter；进程内单例。"""

    # ---- Reader（只读） ----

    def list_categories(
        self,
        category: str | None = None,
        industry: str | None = None,
        board: str | None = None,
        q: str | None = None,
        unclassified: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        """分类清单分页读模型（汇总+元数据+当前页）；非法参数抛 ValueError；只读。"""
        return category_repo.list_categories(
            category=category,
            industry=industry,
            board=board,
            q=q,
            unclassified=unclassified,
            page=page,
            page_size=page_size,
        )

    def list_industry_exposures(
        self,
        q: str | None = None,
        industry: str | None = None,
        multi_only: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        """行业主题 ETF 多行业暴露分页读模型；只读。"""
        return exposure_repo.list_industry_exposures(
            q=q, industry=industry, multi_only=multi_only, page=page, page_size=page_size
        )

    def classification_summary(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        """分类分布汇总（category/industry/board 计数）；只读 `etf_category`。"""
        return category_repo.summary(_conn(conn))

    def exposure_summary(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        """暴露覆盖汇总（total/exposure_rows/multi/single）；只读 `etf_industry_exposure`。"""
        return exposure_repo.exposure_summary(_conn(conn))

    def static_category_rows(self) -> list[Any]:
        """代码库静态分类种子行（仅数量核对；不读库、不覆盖 DB）。"""
        return list(category_repo.load_static_categories())

    def category_revision(self, conn: sqlite3.Connection | None = None) -> str:
        """当前分类版本标记；只读。"""
        return category_repo.category_revision(_conn(conn))

    def broad_board_counts(
        self, conn: sqlite3.Connection | None = None
    ) -> tuple[dict[str, int], int]:
        """宽基板块归属统计：返回 `({board: 只数}, 大宽基只数)`；只读 `etf_category`。"""
        counts: dict[str, int] = {}
        large = 0
        for row in _conn(conn).execute(
            "SELECT board, COUNT(*) FROM etf_category WHERE category='broad' GROUP BY board"
        ):
            board = str(row[0]) if row[0] not in (None, "") else None
            if board is None:
                large += int(row[1] or 0)
            else:
                counts[board] = int(row[1] or 0)
        return counts, large

    def unclassified_active_rows(
        self, conn: sqlite3.Connection | None = None
    ) -> list[dict[str, Any]]:
        """在册且尚无有效分类的 ETF 行（自动分类任务目标集）；只读。"""
        return category_repo.list_unclassified_active(_conn(conn))

    def is_unclassified_active(self, code: str, conn: sqlite3.Connection | None = None) -> bool:
        """该代码是否仍为“在册且未分类”（自动分类应用前置校验）；只读。"""
        row = _conn(conn).execute(
            "SELECT 1 FROM etfs e LEFT JOIN etf_category c ON c.code=e.code "
            "WHERE e.code=? AND e.status='active' AND c.code IS NULL",
            (code,),
        ).fetchone()
        return row is not None

    def category_of(self, code: str, conn: sqlite3.Connection | None = None) -> str | None:
        """某 ETF 当前分类（未分类返回 None）；只读。"""
        row = _conn(conn).execute(
            "SELECT category FROM etf_category WHERE code=?", (code,)
        ).fetchone()
        return str(row[0]) if row is not None and row[0] is not None else None

    def metadata_snapshot(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        """分类/行业/板块元数据快照（含 allow 开关与板块关联行业）；只读、幂等建表。

        返回 `{categories:[to_dict...], industries:[to_dict...], boards:[dict...]}`，
        与 Agent 提示词的元数据快照形状一致。
        """
        connection = _conn(conn)
        metadata_repo.ensure_metadata_schema(connection)
        return {
            "categories": [item.to_dict() for item in metadata_repo.list_categories(connection)],
            "industries": [item.to_dict() for item in metadata_repo.list_industries(connection)],
            "boards": metadata_repo.board_definitions(connection),
        }

    def metadata_labels(self, conn: sqlite3.Connection | None = None) -> dict[str, dict[str, str]]:
        """三类元数据的 value→label 映射 `{category|industry|board: {...}}`；只读。"""
        connection = _conn(conn)
        metadata_repo.ensure_metadata_schema(connection)
        return {
            "industry": {item.value: item.label for item in metadata_repo.list_industries(connection)},
            "category": {item.value: item.label for item in metadata_repo.list_categories(connection)},
            "board": {item.value: item.label for item in metadata_repo.list_boards(connection)},
        }

    def classification_rows(self, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
        """全部 ETF × 分类关联的扁平行（code/name/fund_type/list_date/track_index/
        status/category/industry/board，按 code 升序）；供 Agent 范围快照在应用层过滤；只读。"""
        rows = _conn(conn).execute(
            "SELECT e.code, e.name, e.fund_type, e.list_date, e.track_index, e.status, "
            "c.category, c.industry, c.board "
            "FROM etfs e LEFT JOIN etf_category c ON c.code=e.code ORDER BY e.code"
        ).fetchall()
        return [dict(row) for row in rows]

    def industry_exposure_map(self, conn: sqlite3.Connection | None = None) -> dict[str, dict[str, float]]:
        """code -> {industry: weight} 全量暴露映射；只读 `etf_industry_exposure`。"""
        out: dict[str, dict[str, float]] = {}
        for row in _conn(conn).execute("SELECT code, industry, weight FROM etf_industry_exposure"):
            out.setdefault(str(row[0]), {})[str(row[1])] = float(row[2])
        return out

    def industry_theme_category(self) -> str:
        """行业主题分类常量（`INDUSTRY_THEME`）。"""
        return INDUSTRY_THEME

    # ---- Writer（唯一写入口） ----

    def sync_static_etf_categories(self) -> dict[str, Any]:
        """为缺失分类/暴露的 ETF 播种代码库默认值；不覆盖已有编辑；有补入时递增分类版本。"""
        return category_repo.sync_static_categories(get_conn())

    def save_category_association(
        self, payload: dict[str, Any], conn: sqlite3.Connection | None = None
    ) -> dict[str, Any]:
        """新增/修改单只 ETF 的分类、主行业、板块与多行业暴露关联。

        校验分类/行业/板块元数据允许项及暴露权重约束；有变化时在一个事务内写
        etf_category/etf_industry_exposure、递增分类版本并记录待修复日志；
        返回规范化结果与 changed，输入非法抛 ValueError。`conn` 仅透传给同一
        repository 写入口（Agent 编排注入专用连接），不产生第二条写入路径。
        """
        return admin.save_category_association(payload, conn)

    def delete_category_association(self, code: str) -> dict[str, Any]:
        """移除 ETF 分类与行业暴露关联并使其回到未分类；不存在抛 ValueError。"""
        return admin.delete_category_association(code)

    def save_industry_exposures(
        self, code: str, items: list[dict[str, Any]], conn: sqlite3.Connection | None = None
    ) -> dict[str, Any]:
        """整体替换行业主题 ETF 的多行业暴露权重（合计 100%，主行业最大）；违反约束抛 ValueError。"""
        return admin.save_industry_exposures(code, items, conn)

    def create_category_option(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """新增分类/行业/板块下拉元数据选项（只写元数据表，不触碰派生版本）。"""
        return metadata_repo.create_option(kind, payload)

    def update_category_option(
        self, kind: str, value: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """修改下拉选项的标签、描述、排序或分类的行业/板块开关；value 不可改名。"""
        return metadata_repo.update_option(kind, value, payload)

    def delete_category_option(self, kind: str, value: str) -> dict[str, Any]:
        """删除未被引用的下拉选项；仍被关联/暴露/板块联动使用时抛 ValueError。"""
        return metadata_repo.delete_option(kind, value)

    def set_board_industries(
        self, board: str, industries: list[str], conn: sqlite3.Connection | None = None
    ) -> dict[str, Any]:
        """整体替换板块关联行业；有变化时递增分类版本并写派生修复日志。"""
        return metadata_repo.set_board_industries(board, industries, conn)
