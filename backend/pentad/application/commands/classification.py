"""ETF 分类管理与元数据维护用例（网页/Agent 共用写入入口）。

写操作统一经 `MarketDataService` 的受控方法落库，派生相关改动自动递增分类版本
并写 `etf_data_change`；Agent 的建议也必须经过这里校验与落库，不能直接写表。
"""

from __future__ import annotations

from typing import Any

from pentad.finance.classification_api import ClassificationWriter


class ManageEtfClassification:
    """ETF 分类管理写用例集合：网页编辑与 Agent 建议应用共用同一入口。

    所有方法都直接委托 `ClassificationWriter` 的受控写入；不提供读模型、不重新计算派生数据，
    影响策略的改动只记录分类版本与 etf_data_change，由重建链路消费。
    """

    def __init__(self, classification: ClassificationWriter) -> None:
        self.classification = classification

    def save_association(self, payload: dict[str, Any]) -> dict[str, Any]:
        """新增或修改单只 ETF 的分类、主行业、板块与多行业暴露。

        `payload` 来自网页表单或 Agent 的 set_classification，必须含 code 与 category；
        行业/板块是否允许、暴露权重合计 100% 且主行业最大由后端校验。有关联变化时
        递增分类版本并写待修复日志；返回规范化后的关联与 changed。校验失败抛 ValueError。
        """
        return self.classification.save_category_association(payload)

    def delete_association(self, code: str) -> dict[str, Any]:
        """移除单只 ETF 的分类关联与行业暴露，使其回到未分类状态。

        关联不存在时抛 ValueError；删除成功会递增分类版本并写待修复日志，
        返回 `{"deleted": code}`，需重建后才影响排名与全天候。
        """
        return self.classification.delete_category_association(code)

    def save_exposures(self, code: str, items: list[dict[str, Any]]) -> dict[str, Any]:
        """整体替换某只行业主题 ETF 的多行业暴露权重。

        `items` 为 industry/weight 数组，权重合计必须 100% 且包含主行业且主行业最大；
        非行业主题 ETF 或主行业缺失抛 ValueError。权重有变化时递增分类版本并写待修复日志；
        返回规范化暴露与 changed。
        """
        return self.classification.save_industry_exposures(code, items)

    def create_option(self, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
        """新增分类/行业/板块下拉元数据选项。

        只写元数据表并立即影响后端校验与页面下拉，不递增派生版本；kind 非法、
        value 格式错误或重复、label 缺失时抛 ValueError。返回新建选项结构。
        """
        return self.classification.create_category_option(kind, payload)

    def update_option(self, kind: str, value: str, payload: dict[str, Any]) -> dict[str, Any]:
        """修改下拉元数据的显示名称、说明、排序或分类的行业/板块开关。

        value 为不可变主键；仅更新传入字段，不触碰派生版本；选项不存在或字段非法时
        抛 ValueError。返回更新后的选项结构。
        """
        return self.classification.update_category_option(kind, value, payload)

    def delete_option(self, kind: str, value: str) -> dict[str, Any]:
        """删除未被任何 ETF 关联/暴露/板块联动引用的下拉选项。

        仍被引用时拒绝删除并抛 ValueError；删除成功只写元数据表，返回
        `{"deleted": value}`。
        """
        return self.classification.delete_category_option(kind, value)

    def set_board_industries(self, board: str, industries: list[str]) -> dict[str, Any]:
        """整体替换某板块（小宽基）的关联行业集合。

        `industries` 必须是当前合法行业；与现状相同返回 changed=False 不写库；
        有变化时在同一事务内替换关联、递增分类版本并写待修复日志，需要重建后生效。
        未知板块/行业抛 ValueError。
        """
        return self.classification.set_board_industries(board, industries)
