"""ETF 分类元数据 CRUD、关联/暴露写入与内嵌 Agent 协议测试。"""

from __future__ import annotations

import json
import sqlite3

import pytest

from pentad.application.agent.models import (
    AgentChatRequest,
    AgentCompletion,
    AgentContext,
    AgentCredentials,
    AgentUsage,
)
from pentad.application.agent.service import CategoryAgentService
from pentad.application.queries.etf_category_config import category_config
from pentad.composition import build_readers, ensure_schemas
from pentad.finance.classification.repositories import categories as category_repo
from pentad.finance.classification.repositories import classification_admin as admin
from pentad.finance.classification.repositories import exposures as exposure_repo
from pentad.finance.classification.repositories import metadata as metadata_repo
from pentad.finance.classification_api import get_classification_writer


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, status) VALUES (?, ?, '指数型-股票', 'active')",
            [
                ("512480", "半导体ETF"),
                ("588010", "科创新材料ETF博时"),
                ("510300", "沪深300ETF"),
                ("159915", "创业板ETF"),
            ],
        )
    category_repo.sync_static_categories(conn)
    return conn


def test_metadata_options_crud_and_usage_guards() -> None:
    conn = _conn()
    assert [item.value for item in metadata_repo.list_categories(conn)] == [
        "industry_theme",
        "broad",
        "style",
        "cross_border",
        "bond",
        "other",
    ]
    created = metadata_repo.create_option(
        "industry",
        {"value": "space", "label": "商业航天", "description": "卫星与火箭", "sort_order": 25},
        conn,
    )
    assert created["label"] == "商业航天"
    updated = metadata_repo.update_option("industry", "space", {"label": "商业航天/卫星"}, conn)
    assert updated["label"] == "商业航天/卫星"

    category = metadata_repo.create_option(
        "category",
        {"value": "special", "label": "特殊", "description": "测试", "allow_industry": True, "allow_board": False},
        conn,
    )
    assert category["allow_industry"] is True
    category = metadata_repo.update_option("category", "special", {"allow_board": True}, conn)
    assert category["allow_board"] is True
    metadata_repo.delete_option("category", "special", conn)

    with pytest.raises(ValueError, match="不能删除"):
        metadata_repo.delete_option("category", "industry_theme", conn)
    with pytest.raises(ValueError, match="不能删除"):
        metadata_repo.delete_option("industry", "semiconductor", conn)
    metadata_repo.delete_option("industry", "space", conn)
    conn.close()


def test_category_association_and_exposure_crud_logs_repair() -> None:
    conn = _conn()
    with conn:
        conn.execute("DELETE FROM etf_data_change")
    rev_before = category_repo.category_revision(conn)
    result = admin.save_category_association(
        {
            "code": "588010",
            "category": "industry_theme",
            "industry": "resources",
            "exposures": [
                {"industry": "resources", "weight": 0.5},
                {"industry": "semiconductor", "weight": 0.3},
                {"industry": "new_energy", "weight": 0.2},
            ],
        },
        conn,
    )
    assert result["changed"] is True
    assert category_repo.category_revision(conn) != rev_before
    change = conn.execute(
        "SELECT source, detail FROM etf_data_change ORDER BY id DESC LIMIT 1"
    ).fetchone()
    assert change["source"] == "category"

    exposures = exposure_repo.list_industry_exposures(q="588010", conn=conn)
    assert exposures["rows"][0]["exposures"][0] == {
        "industry": "resources",
        "label": "有色/周期",
        "weight": 0.5,
        "is_primary": True,
    }
    with pytest.raises(ValueError, match="合计"):
        admin.save_industry_exposures(
            "588010",
            [{"industry": "resources", "weight": 0.5}, {"industry": "semiconductor", "weight": 0.3}],
            conn,
        )
    with pytest.raises(ValueError, match="主行业"):
        admin.save_industry_exposures(
            "588010",
            [{"industry": "resources", "weight": 0.4}, {"industry": "semiconductor", "weight": 0.6}],
            conn,
        )
    # 宽基不允许设置行业；borad 允许
    with pytest.raises(ValueError, match="不允许设置行业"):
        admin.save_category_association(
            {"code": "510300", "category": "broad", "industry": "finance"}, conn
        )
    broad = admin.save_category_association(
        {"code": "510300", "category": "broad", "board": "star"}, conn
    )
    assert broad["board"] == "star"
    deleted = admin.delete_category_association("510300", conn)
    assert deleted["deleted"] == "510300"
    assert conn.execute("SELECT COUNT(*) FROM etf_category WHERE code='510300'").fetchone()[0] == 0
    conn.close()


def test_board_links_crud_and_config_prompt() -> None:
    conn = _conn()
    with conn:
        conn.execute("DELETE FROM etf_data_change")
    rev_before = category_repo.category_revision(conn)
    result = metadata_repo.set_board_industries("star", ["semiconductor", "computer"], conn)
    assert result["changed"] is True
    assert metadata_repo.board_links(conn)["star"] == ("semiconductor", "computer")
    assert category_repo.category_revision(conn) != rev_before
    assert conn.execute("SELECT COUNT(*) FROM etf_data_change WHERE status='pending'").fetchone()[0] == 1
    with pytest.raises(ValueError, match="未知行业"):
        metadata_repo.set_board_industries("star", ["unknown"], conn)

    config = category_config(build_readers(), conn)
    assert config["rules"]["attack_rule_version"] == "core8-t1-v13"
    assert config["rules"]["split_exposure_threshold"] == 0.30
    from pentad.application.agent.prompt import build_prompt_bundle

    bundle = build_prompt_bundle(build_readers(), conn)
    assert bundle["provider"] == "deepseek"
    assert "set_exposures" in bundle["system_prompt"]
    assert bundle["task_prompts"]["optimize_exposure"]
    assert "changes" in bundle["response_protocol"]["response"]
    conn.close()


class _FakeProvider:
    name = "deepseek"

    def __init__(self, text: str) -> None:
        self.text = text
        self.calls: list[tuple[str, str]] = []

    def model_for(self, credentials: AgentCredentials) -> str:
        return credentials.model or "deepseek-chat"

    def base_url_for(self, credentials: AgentCredentials) -> str:
        return "https://api.deepseek.com/chat/completions"

    def api_key_configured(self, credentials: AgentCredentials) -> bool:
        return True

    def complete(
        self, *, system_prompt: str, user_prompt: str, credentials: AgentCredentials
    ) -> AgentCompletion:
        self.calls.append((system_prompt, user_prompt))
        return AgentCompletion(
            text=self.text,
            usage=AgentUsage(
                prompt_tokens=1200,
                completion_tokens=120,
                total_tokens=1320,
                prompt_cache_hit_tokens=1024,
                prompt_cache_miss_tokens=176,
            ),
        )


def test_agent_chat_parses_and_applies_controlled_changes() -> None:
    conn = _conn()
    output = "```json\n" + json.dumps(
        {
            "reply": "科创新材料半导体暴露 30%，已具备命中半径",
            "changes": [
                {
                    "action": "set_exposures",
                    "payload": {
                        "code": "588010",
                        "exposures": [
                            {"industry": "resources", "weight": 0.4},
                            {"industry": "semiconductor", "weight": 0.3},
                            {"industry": "new_energy", "weight": 0.2},
                            {"industry": "manufacturing", "weight": 0.1},
                        ],
                    },
                    "reason": "按指数结构估算",
                },
                {"action": "drop_database", "payload": {}},
            ],
        },
        ensure_ascii=False,
    ) + "\n```"
    provider = _FakeProvider(output)
    service = CategoryAgentService(
        build_readers(),
        get_classification_writer(),
        provider_resolver=lambda _name: provider,
        conn_factory=lambda: conn,
    )
    result = service.chat(
        AgentChatRequest(
            message="优化科创新材料暴露",
            credentials=AgentCredentials(api_key="test-key"),
            context=AgentContext(
                active_tab="exposures",
                filters={"industry": "semiconductor"},
                visible_codes=("588010",),
            ),
        )
    )
    assert result.provider == "deepseek"
    assert result.reply.startswith("科创新材料")
    assert len(result.changes) == 1
    assert result.changes[0].action == "set_exposures"
    assert any("不支持" in warning for warning in result.warnings)
    assert "优化科创新材料暴露" in provider.calls[0][1]
    assert "588010" in provider.calls[0][1]
    assert '"summary"' in provider.calls[0][1]
    assert "当前元数据快照" in provider.calls[0][0]
    assert provider.calls[0][0].index("输出协议") < provider.calls[0][0].index("当前元数据快照")
    result_dict = result.to_dict()
    assert result_dict["usage"]["prompt_tokens"] == 1200
    assert result_dict["usage"]["prompt_cache_hit_tokens"] == 1024
    assert result_dict["usage"]["prompt_cache_miss_tokens"] == 176
    applied = service.apply_changes([change.to_dict() for change in result.changes])
    assert applied["applied"] == 1
    rows = conn.execute(
        "SELECT industry, weight FROM etf_industry_exposure WHERE code='588010' ORDER BY weight DESC"
    ).fetchall()
    assert [(row[0], row[1]) for row in rows][0] == ("resources", 0.4)
    conn.close()


def test_prompt_cache_layout_and_usage_parser() -> None:
    from pentad.application.agent.prompt import build_system_prompt
    from pentad.application.agent.providers import _parse_usage

    usage = _parse_usage(
        {
            "usage": {
                "prompt_tokens": 1000,
                "completion_tokens": 10,
                "total_tokens": 1010,
                "prompt_cache_hit_tokens": 800,
                "prompt_cache_miss_tokens": 200,
            }
        }
    )
    assert usage.prompt_cache_hit_tokens == 800
    assert usage.prompt_cache_miss_tokens == 200
    fallback = _parse_usage(
        {
            "usage": {
                "prompt_tokens": 100,
                "completion_tokens": 5,
                "prompt_tokens_details": {"cached_tokens": 40},
            }
        }
    )
    assert fallback.prompt_cache_hit_tokens == 40
    assert fallback.prompt_cache_miss_tokens == 60
    assert fallback.total_tokens == 105

    conn = _conn()
    first = build_system_prompt(build_readers(), conn)
    second = build_system_prompt(build_readers(), conn)
    assert first == second
    assert "绝不触发宽基联动扣分" in first
    assert "scope_data.truncated=true" in first
    assert first.index("输出协议") < first.index("当前元数据快照")
    conn.close()
