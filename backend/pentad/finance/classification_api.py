"""ETF 分类域对外接口（finance/classification_api.py 门面）。

分层位置：本文件是 classification 域的唯一对外边界；上层只依赖这里的 Protocol、
工厂、常量与纯函数 re-export，不得 import `classification.*` 内部实现。
实现由 `classification/service.py::ClassificationService` 提供，薄委托
`classification/repositories/*`；表实体：`etf_category`、`etf_industry_exposure`、
`etf_category_option`、`etf_industry_option`、`etf_board_option`、`etf_board_industry_link`
（表名字典见 `classification/schema.py`）。

读写拆分：
- `ClassificationReader`：分类清单/暴露列表分页、汇总统计、元数据快照、自动分类筛选；
- `ClassificationWriter`：分类关联、暴露、下拉元数据与板块联动行业的唯一写入口
  （网页 `ManageEtfClassification` 与 Agent `apply_changes` 共用同一组方法）；
- 不提供读写合并别名。

常量与股票池谓词 re-export（上层不得再 import `classification.categories|universe` 内部）：
`INDUSTRY_THEME` / `BROAD` / `BOARD_LINKED_INDUSTRIES` /
`is_equity_etf` / `load_etf_meta` / `EQUITY_FUND_TYPE` / `NON_EQUITY_CATEGORIES`。
"""

from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any, Protocol

from pentad.finance.classification.categories import (
    BOARD_LINKED_INDUSTRIES,
    BROAD,
    INDUSTRY_THEME,
)
from pentad.finance.classification.universe import (  # noqa: F401 — 股票池共享谓词的对外 re-export
    EQUITY_FUND_TYPE,
    NON_EQUITY_CATEGORIES,
    is_equity_etf,
    load_etf_meta,
)

__all__ = [
    "BOARD_LINKED_INDUSTRIES",
    "BROAD",
    "ClassificationReader",
    "ClassificationWriter",
    "EQUITY_FUND_TYPE",
    "INDUSTRY_THEME",
    "NON_EQUITY_CATEGORIES",
    "get_classification_reader",
    "get_classification_writer",
    "is_equity_etf",
    "load_etf_meta",
]


class ClassificationReader(Protocol):
    """ETF 分类只读接口：页面聚合与 Agent 范围数据；不写任何表。"""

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
        ...

    def list_industry_exposures(
        self,
        q: str | None = None,
        industry: str | None = None,
        multi_only: bool = False,
        page: int = 1,
        page_size: int = 50,
    ) -> dict[str, Any]:
        """行业主题 ETF 多行业暴露分页读模型；只读。"""
        ...

    def classification_summary(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        """分类分布汇总（category/industry/board 计数）；只读 `etf_category`。"""
        ...

    def exposure_summary(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        """暴露覆盖汇总（total/exposure_rows/multi/single）；只读。"""
        ...

    def static_category_rows(self) -> list[Any]:
        """代码库静态分类种子行（仅数量核对；不读库、不覆盖 DB）。"""
        ...

    def category_revision(self, conn: sqlite3.Connection | None = None) -> str:
        """当前分类版本标记；只读。"""
        ...

    def broad_board_counts(
        self, conn: sqlite3.Connection | None = None
    ) -> tuple[dict[str, int], int]:
        """宽基板块归属统计 `({board: 只数}, 大宽基只数)`；只读。"""
        ...

    def unclassified_active_rows(
        self, conn: sqlite3.Connection | None = None
    ) -> list[dict[str, Any]]:
        """在册且尚无有效分类的 ETF 行（自动分类任务目标集）；只读。"""
        ...

    def is_unclassified_active(self, code: str, conn: sqlite3.Connection | None = None) -> bool:
        """该代码是否仍为“在册且未分类”（自动分类应用前置校验）；只读。"""
        ...

    def category_of(self, code: str, conn: sqlite3.Connection | None = None) -> str | None:
        """某 ETF 当前分类（未分类返回 None）；只读。"""
        ...

    def metadata_snapshot(self, conn: sqlite3.Connection | None = None) -> dict[str, Any]:
        """分类/行业/板块元数据快照（含 allow 开关与板块关联行业）；只读、幂等建表。"""
        ...

    def metadata_labels(self, conn: sqlite3.Connection | None = None) -> dict[str, dict[str, str]]:
        """三类元数据 value→label 映射 `{category|industry|board: {...}}`；只读。"""
        ...

    def classification_rows(self, conn: sqlite3.Connection | None = None) -> list[dict[str, Any]]:
        """全部 ETF × 分类关联扁平行（code 升序，含 status）；供 Agent 范围快照过滤；只读。"""
        ...

    def industry_exposure_map(
        self, conn: sqlite3.Connection | None = None
    ) -> dict[str, dict[str, float]]:
        """code -> {industry: weight} 全量暴露映射；只读。"""
        ...

    def industry_theme_category(self) -> str:
        """行业主题分类常量；等价于模块级 `INDUSTRY_THEME` re-export。"""
        ...


class ClassificationWriter(Protocol):
    """ETF 分类唯一写入口：网页编辑与 Agent 应用共用；均伴随版本递增与修复日志。"""

    def sync_static_etf_categories(self) -> dict[str, Any]:
        """为缺失分类/暴露的 ETF 播种代码库默认值；不覆盖已有编辑；有补入时递增分类版本。"""
        ...

    def save_category_association(
        self, payload: dict[str, Any], conn: sqlite3.Connection | None = None
    ) -> dict[str, Any]:
        """新增/修改单只 ETF 的分类、主行业、板块与暴露；非法输入抛 ValueError。

        `conn` 缺省用全局连接；Agent 注入专用连接时透传给同一 repository 写入口。
        """
        ...

    def delete_category_association(self, code: str) -> dict[str, Any]:
        """移除单只 ETF 的分类与暴露关联；不存在抛 ValueError。"""
        ...

    def save_industry_exposures(
        self, code: str, items: list[dict[str, Any]], conn: sqlite3.Connection | None = None
    ) -> dict[str, Any]:
        """整体替换行业主题 ETF 的多行业暴露（合计 100%，主行业最大）；违反约束抛 ValueError。"""
        ...

    def create_category_option(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """新增分类/行业/板块下拉元数据选项；非法或重复抛 ValueError。"""
        ...

    def update_category_option(
        self, kind: str, value: str, payload: dict[str, Any]
    ) -> dict[str, Any]:
        """修改下拉选项标签/描述/排序/分类开关；value 不可改名；不存在抛 ValueError。"""
        ...

    def delete_category_option(self, kind: str, value: str) -> dict[str, Any]:
        """删除未被引用的下拉选项；仍被引用时抛 ValueError。"""
        ...

    def set_board_industries(
        self, board: str, industries: list[str], conn: sqlite3.Connection | None = None
    ) -> dict[str, Any]:
        """替换板块关联行业；有变化时递增分类版本并写派生修复日志。"""
        ...


if TYPE_CHECKING:
    from pentad.finance.classification.service import ClassificationService

_SERVICE: ClassificationService | None = None


def _service() -> ClassificationService:
    global _SERVICE
    if _SERVICE is None:
        from pentad.finance.classification.service import ClassificationService

        _SERVICE = ClassificationService()
    return _SERVICE


def get_classification_reader() -> ClassificationReader:
    """返回分类只读接口（进程内单例）。"""
    return _service()


def get_classification_writer() -> ClassificationWriter:
    """返回分类写入口（与 Reader 同一单例）；仅分类管理/Agent 应用用例使用。"""
    return _service()
