"""ETF 分类 Agent 的内部协议对象与边界转换。

协议在后端与前端保持一致：请求 = provider/apiKey/model/baseUrl/message/context；
响应 = reply + 受控 changes（set_classification / set_exposures / set_board_industries）+ usage
（含 DeepSeek 前缀缓存命中统计，供页面观察成本）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

ALLOWED_ACTIONS = ("set_classification", "set_exposures", "set_board_industries")


@dataclass(frozen=True)
class AgentCredentials:
    provider: str = "deepseek"
    api_key: str | None = None
    model: str | None = None
    base_url: str | None = None


@dataclass(frozen=True)
class AgentContext:
    active_tab: str | None = None
    filters: dict[str, Any] = field(default_factory=dict)
    visible_codes: tuple[str, ...] = ()
    selected_codes: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "active_tab": self.active_tab,
            "filters": self.filters,
            "visible_codes": list(self.visible_codes),
            "selected_codes": list(self.selected_codes),
        }


@dataclass(frozen=True)
class AgentChange:
    action: str
    payload: dict[str, Any]
    reason: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {"action": self.action, "payload": self.payload, "reason": self.reason}


@dataclass(frozen=True)
class AgentChatRequest:
    message: str
    credentials: AgentCredentials = field(default_factory=AgentCredentials)
    context: AgentContext = field(default_factory=AgentContext)


@dataclass(frozen=True)
class AgentUsage:
    """供应商返回的 token 用量；DeepSeek 前缀缓存命中单独计量。"""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    prompt_cache_hit_tokens: int = 0
    prompt_cache_miss_tokens: int = 0

    def to_dict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "prompt_cache_hit_tokens": self.prompt_cache_hit_tokens,
            "prompt_cache_miss_tokens": self.prompt_cache_miss_tokens,
        }


@dataclass(frozen=True)
class AgentCompletion:
    """一次模型补全的原始文本与用量；不包含密钥。"""

    text: str
    usage: AgentUsage = field(default_factory=AgentUsage)


@dataclass(frozen=True)
class AgentChatResult:
    provider: str
    model: str
    reply: str
    changes: tuple[AgentChange, ...] = ()
    warnings: tuple[str, ...] = ()
    usage: AgentUsage = field(default_factory=AgentUsage)

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "model": self.model,
            "reply": self.reply,
            "changes": [item.to_dict() for item in self.changes],
            "warnings": list(self.warnings),
            "usage": self.usage.to_dict(),
        }
