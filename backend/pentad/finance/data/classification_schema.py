"""classification 域 schema：分类/暴露/元数据表（统一模板：表名字典 + ensure 聚合）。

建表 DDL 与旧库列迁移实现按仓储就近放在 `classification/repositories/*` 的
`ensure_*_schema`（含首次播种逻辑）；本文件持有表名字典并提供 composition 聚合入口。
"""

from __future__ import annotations

import sqlite3

T_ETF_CATEGORY = "etf_category"
T_ETF_INDUSTRY_EXPOSURE = "etf_industry_exposure"
T_ETF_CATEGORY_OPTION = "etf_category_option"
T_ETF_INDUSTRY_OPTION = "etf_industry_option"
T_ETF_BOARD_OPTION = "etf_board_option"
T_ETF_BOARD_INDUSTRY_LINK = "etf_board_industry_link"


def ensure_schema(conn: sqlite3.Connection) -> None:
    """建立分类/暴露/元数据表（幂等，含播种与旧库列迁移）。"""
    from pentad.finance.classification.repositories import categories as category_repo
    from pentad.finance.classification.repositories import exposures as exposure_repo
    from pentad.finance.classification.repositories import metadata as metadata_repo

    category_repo.ensure_category_schema(conn)
    exposure_repo.ensure_exposure_schema(conn)
    metadata_repo.ensure_metadata_schema(conn)
