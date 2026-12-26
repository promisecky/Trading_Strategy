"""ETF 分类内嵌 Agent：提示词、DeepSeek 协议与受控变更应用。

导出 `CategoryAgentService` 供路由与测试使用；模型只做分析与建议，变更必须经
`apply_changes` 走分类管理写入口（页面需用户确认，定时自动分类另有目标/动作硬限制），不在本包直接写业务表。
"""

from pentad.application.agent.service import CategoryAgentService, get_category_agent_service

__all__ = ["CategoryAgentService", "get_category_agent_service"]
