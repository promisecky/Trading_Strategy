"""Agent 供应商协议与 DeepSeek 实现（OpenAI 兼容 chat completions）。

密钥优先使用前端本次请求传入的 api_key，其次读取后端环境变量
DEEPSEEK_API_KEY / PENTAD_AGENT_API_KEY；任何日志与错误信息都不会输出密钥。
"""

from __future__ import annotations

import os
from typing import Any, Protocol

import requests

from pentad.application.agent.models import AgentCompletion, AgentCredentials, AgentUsage

DEFAULT_PROVIDER = "deepseek"
DEFAULT_MODEL = "deepseek-chat"
DEFAULT_BASE_URL = "https://api.deepseek.com/chat/completions"
DEFAULT_TIMEOUT = 60


class AgentProvider(Protocol):
    """Agent 模型供应商协议：解析本次请求参数并执行一次补全。"""

    name: str

    def model_for(self, credentials: AgentCredentials) -> str:
        """返回本次请求实际使用的模型名（请求 > 环境变量 > 默认）。"""
        ...

    def base_url_for(self, credentials: AgentCredentials) -> str:
        """返回规范化后的 chat completions 完整 URL。"""
        ...

    def api_key_configured(self, credentials: AgentCredentials) -> bool:
        """判断本次请求是否具备可用密钥（不暴露密钥内容）。"""
        ...

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        credentials: AgentCredentials,
    ) -> AgentCompletion:
        """调用模型返回原始文本与用量；缺密钥抛 ValueError，HTTP/格式错误抛 RuntimeError。"""
        ...


def _resolve_api_key(credentials: AgentCredentials) -> str | None:
    for candidate in (
        credentials.api_key,
        os.environ.get("DEEPSEEK_API_KEY"),
        os.environ.get("PENTAD_AGENT_API_KEY"),
    ):
        if candidate and str(candidate).strip():
            return str(candidate).strip()
    return None


def _int_field(value: Any) -> int:
    if isinstance(value, bool):
        return 0
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def _parse_usage(payload: dict[str, Any]) -> AgentUsage:
    """从 DeepSeek/OpenAI 兼容响应解析 usage，并归一化缓存命中与未命中 token。"""
    usage = payload.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    prompt_tokens = _int_field(usage.get("prompt_tokens"))
    completion_tokens = _int_field(usage.get("completion_tokens"))
    total_tokens = _int_field(usage.get("total_tokens")) or prompt_tokens + completion_tokens
    hit = usage.get("prompt_cache_hit_tokens")
    if hit is None:
        details = usage.get("prompt_tokens_details")
        if isinstance(details, dict):
            hit = details.get("cached_tokens")
    prompt_cache_hit_tokens = _int_field(hit)
    miss = usage.get("prompt_cache_miss_tokens")
    if miss is None:
        prompt_cache_miss_tokens = max(prompt_tokens - prompt_cache_hit_tokens, 0)
    else:
        prompt_cache_miss_tokens = _int_field(miss)
    return AgentUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total_tokens,
        prompt_cache_hit_tokens=prompt_cache_hit_tokens,
        prompt_cache_miss_tokens=prompt_cache_miss_tokens,
    )


def _normalize_base_url(raw: str | None) -> str:
    value = str(raw or os.environ.get("DEEPSEEK_BASE_URL") or DEFAULT_BASE_URL).strip()
    if not value:
        value = DEFAULT_BASE_URL
    if value.endswith("/chat/completions"):
        return value
    return value.rstrip("/") + "/chat/completions"


class DeepSeekProvider:
    name = DEFAULT_PROVIDER

    def model_for(self, credentials: AgentCredentials) -> str:
        """返回请求指定模型，否则读取 DEEPSEEK_MODEL/默认 deepseek-chat。"""
        return (
            credentials.model
            or os.environ.get("DEEPSEEK_MODEL")
            or DEFAULT_MODEL
        ).strip() or DEFAULT_MODEL

    def base_url_for(self, credentials: AgentCredentials) -> str:
        """返回规范化后的 DeepSeek chat completions 地址。"""
        return _normalize_base_url(credentials.base_url)

    def api_key_configured(self, credentials: AgentCredentials) -> bool:
        """判断是否配置了可用密钥（仅返回布尔值）。"""
        return _resolve_api_key(credentials) is not None

    def _call(
        self,
        *,
        url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
    ) -> AgentCompletion:
        body: dict[str, object] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": 0.2,
            "stream": False,
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}
        response = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
            },
            json=body,
            timeout=DEFAULT_TIMEOUT,
        )
        if response.status_code >= 400:
            # 某些兼容网关不支持 response_format：自动去掉后重试一次。
            if json_mode and response.status_code == 400:
                body.pop("response_format", None)
                response = requests.post(
                    url,
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=body,
                    timeout=DEFAULT_TIMEOUT,
                )
        if response.status_code >= 400:
            snippet = response.text[:200].replace(api_key, "***")
            raise RuntimeError(f"DeepSeek 请求失败 HTTP {response.status_code}: {snippet}")
        try:
            payload = response.json()
            content = payload["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise RuntimeError("DeepSeek 返回格式异常") from exc
        if not isinstance(content, str) or not content.strip():
            raise RuntimeError("DeepSeek 返回空内容")
        return AgentCompletion(text=content, usage=_parse_usage(payload))

    def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        credentials: AgentCredentials,
    ) -> AgentCompletion:
        """以 JSON 模式调用 DeepSeek；缺密钥抛 ValueError，异常抛 RuntimeError。"""
        api_key = _resolve_api_key(credentials)
        if api_key is None:
            raise ValueError("缺少 DeepSeek API Key，请在前端配置或设置 DEEPSEEK_API_KEY 环境变量")
        return self._call(
            url=self.base_url_for(credentials),
            api_key=api_key,
            model=self.model_for(credentials),
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            json_mode=True,
        )


PROVIDERS: dict[str, AgentProvider] = {
    DEFAULT_PROVIDER: DeepSeekProvider(),
}


def get_provider(name: str | None) -> AgentProvider:
    key = str(name or DEFAULT_PROVIDER).strip().lower() or DEFAULT_PROVIDER
    provider = PROVIDERS.get(key)
    if provider is None:
        raise ValueError(f"不支持的 Agent 供应商: {name}（当前仅支持 deepseek）")
    return provider
