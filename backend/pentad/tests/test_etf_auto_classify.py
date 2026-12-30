"""新增 ETF 自动分类用例：范围限制、只写目标、失败跳过与幂等重试。"""

from __future__ import annotations

import json
import os
import sqlite3

from pentad.application.agent.models import AgentCompletion, AgentCredentials, AgentUsage
from pentad.application.agent.service import CategoryAgentService
from pentad.application.commands.etf_auto_classify import AutoClassifyNewEtfs
from pentad.composition import build_readers, ensure_schemas
from pentad.core.config import agent_env_file, load_agent_env
from pentad.finance.classification_api import get_classification_writer


class _FakeProvider:
    name = "deepseek"

    def __init__(self, responses: list[str]) -> None:
        self._responses = responses
        self.calls: list[tuple[str, str, AgentCredentials]] = []

    def model_for(self, credentials: AgentCredentials) -> str:
        return credentials.model or "deepseek-chat"

    def base_url_for(self, credentials: AgentCredentials) -> str:
        return "https://api.deepseek.com/chat/completions"

    def api_key_configured(self, credentials: AgentCredentials) -> bool:
        return True

    def complete(
        self, *, system_prompt: str, user_prompt: str, credentials: AgentCredentials
    ) -> AgentCompletion:
        self.calls.append((system_prompt, user_prompt, credentials))
        index = min(len(self.calls) - 1, len(self._responses) - 1)
        return AgentCompletion(
            text=self._responses[index],
            usage=AgentUsage(prompt_tokens=1000, completion_tokens=100, total_tokens=1100),
        )


def _conn(codes: list[tuple[str, str, str | None]]) -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    ensure_schemas(conn)
    with conn:
        conn.executemany(
            "INSERT INTO etfs (code, name, fund_type, list_date, track_index, status) "
            "VALUES (?, ?, '股票型', '2026-12-23', '中证航运', 'active')",
            [(code, name) for code, name, _ in codes],
        )
    return conn


def _service(conn: sqlite3.Connection, responses: list[str]) -> tuple[CategoryAgentService, _FakeProvider]:
    provider = _FakeProvider(responses)
    service = CategoryAgentService(
        build_readers(),
        get_classification_writer(),
        provider_resolver=lambda _name: provider,
        conn_factory=lambda: conn,
    )
    return service, provider


def test_auto_classify_skips_model_when_no_unclassified() -> None:
    conn = _conn([("990001", "航运ETF测试", None)])
    with conn:
        conn.execute(
            "INSERT INTO etf_category (code, category, industry, board) VALUES (?, 'broad', NULL, NULL)",
            ("990001",),
        )
    service, provider = _service(conn, [json.dumps({"reply": "不应调用", "changes": []})])
    result = AutoClassifyNewEtfs(service, build_readers().classification, conn_factory=lambda: conn).run()

    assert provider.calls == []
    assert result["unclassified"] == 0
    assert result["applied"] == 0
    assert result["remaining"] == []


def test_auto_classify_writes_only_target_new_classifications_and_exposures() -> None:
    conn = _conn(
        [
            ("990001", "航运ETF测试", None),
            ("990002", "科创半导体ETF测试", None),
            ("990003", "已分类ETF测试", None),
            ("990004", "退市ETF测试", None),
            ("990005", "未知识别ETF测试", None),
        ]
    )
    with conn:
        conn.execute(
            "INSERT INTO etf_category (code, category, industry, board) VALUES (?, 'broad', NULL, NULL)",
            ("990003",),
        )
        conn.execute("UPDATE etfs SET status='delisted' WHERE code='990004'")
    output = json.dumps(
        {
            "reply": "完成新增 ETF 分析",
            "changes": [
                {
                    "action": "set_classification",
                    "payload": {
                        "code": "990001",
                        "category": "industry_theme",
                        "industry": "infrastructure",
                        "exposures": [
                            {"industry": "infrastructure", "weight": 0.6},
                            {"industry": "manufacturing", "weight": 0.4},
                        ],
                    },
                    "reason": "航运属于交运基建",
                },
                {
                    "action": "set_exposures",
                    "payload": {
                        "code": "990002",
                        "exposures": [
                            {"industry": "semiconductor", "weight": 0.7},
                            {"industry": "manufacturing", "weight": 0.3},
                        ],
                    },
                    "reason": "半导体设备占主",
                },
                {
                    "action": "set_classification",
                    "payload": {"code": "990002", "category": "industry_theme", "industry": "semiconductor"},
                    "reason": "科创半导体",
                },
                {
                    "action": "set_classification",
                    "payload": {"code": "990005", "category": "not_a_category", "industry": "manufacturing"},
                    "reason": "非法分类应被拒绝",
                },
                {
                    "action": "set_classification",
                    "payload": {"code": "990003", "category": "style"},
                    "reason": "试图覆盖已有分类",
                },
                {
                    "action": "set_board_industries",
                    "payload": {"board": "star", "industries": ["semiconductor"]},
                    "reason": "试图修改板块元数据",
                },
                {
                    "action": "set_classification",
                    "payload": {"code": "990004", "category": "bond"},
                    "reason": "退市标的不应处理",
                },
                {
                    "action": "set_classification",
                    "payload": {"code": "990001", "category": "bond"},
                    "reason": "重复分类不应覆盖",
                },
            ],
        },
        ensure_ascii=False,
    )
    service, provider = _service(conn, [output])
    result = AutoClassifyNewEtfs(service, build_readers().classification, conn_factory=lambda: conn).run()

    assert len(provider.calls) == 1
    system_prompt, user_prompt, credentials = provider.calls[0]
    assert credentials.api_key is None
    assert "990001" in user_prompt and "990002" in user_prompt and "990005" in user_prompt
    assert "990003" not in user_prompt and "990004" not in user_prompt
    assert "跟踪指数=中证航运" in user_prompt
    assert "set_classification" in system_prompt
    assert result["unclassified"] == 3
    assert result["applied"] == 3
    assert result["skipped"] == 5
    assert result["remaining"] == ["990005"]
    assert any("忽略动作 set_board_industries" in item for item in result["warnings"])
    assert any("非本批目标" in item for item in result["warnings"])
    assert any("应用失败" in item for item in result["warnings"])
    assert any("跳过自动覆盖" in item for item in result["warnings"])

    first = conn.execute(
        "SELECT category, industry FROM etf_category WHERE code='990001'"
    ).fetchone()
    assert tuple(first) == ("industry_theme", "infrastructure")
    assert [
        tuple(row)
        for row in conn.execute(
            "SELECT industry, weight FROM etf_industry_exposure WHERE code='990001' ORDER BY weight DESC"
        )
    ] == [("infrastructure", 0.6), ("manufacturing", 0.4)]
    second = conn.execute(
        "SELECT category, industry FROM etf_category WHERE code='990002'"
    ).fetchone()
    assert tuple(second) == ("industry_theme", "semiconductor")
    assert [
        tuple(row)
        for row in conn.execute(
            "SELECT industry, weight FROM etf_industry_exposure WHERE code='990002' ORDER BY weight DESC"
        )
    ] == [("semiconductor", 0.7), ("manufacturing", 0.3)]
    existing = conn.execute("SELECT category FROM etf_category WHERE code='990003'").fetchone()
    assert existing["category"] == "broad"
    assert conn.execute("SELECT 1 FROM etf_category WHERE code='990004'").fetchone() is None
    assert conn.execute("SELECT 1 FROM etf_category WHERE code='990005'").fetchone() is None
    pending = conn.execute(
        "SELECT COUNT(*) FROM etf_data_change WHERE status='pending' AND source='category'"
    ).fetchone()[0]
    assert pending == 3


def test_auto_classify_batches_and_retries_remaining_on_next_run() -> None:
    conn = _conn(
        [
            ("990101", "新增ETF甲", None),
            ("990102", "新增ETF乙", None),
            ("990103", "新增ETF丙", None),
        ]
    )
    first_response = json.dumps(
        {
            "reply": "前两只可判定",
            "changes": [
                {"action": "set_classification", "payload": {"code": "990101", "category": "bond"}},
                {"action": "set_classification", "payload": {"code": "990102", "category": "other"}},
            ],
        },
        ensure_ascii=False,
    )
    empty_response = json.dumps({"reply": "第三只信息不足", "changes": []}, ensure_ascii=False)
    service, provider = _service(conn, [first_response, empty_response])
    command = AutoClassifyNewEtfs(
        service, build_readers().classification, conn_factory=lambda: conn, batch_size=2, max_etfs=3
    )
    first = command.run()
    assert len(provider.calls) == 2
    assert [len(item["codes"]) for item in first["batches"]] == [2, 1]
    assert first["deferred"] == []
    assert first["applied"] == 2
    assert first["remaining"] == ["990103"]

    second_response = json.dumps(
        {
            "reply": "第三只可判定",
            "changes": [
                {"action": "set_classification", "payload": {"code": "990103", "category": "style"}}
            ],
        },
        ensure_ascii=False,
    )
    service2, provider2 = _service(conn, [second_response])
    second = AutoClassifyNewEtfs(service2, build_readers().classification, conn_factory=lambda: conn).run()
    assert len(provider2.calls) == 1
    assert second["unclassified"] == 1
    assert second["applied"] == 1
    assert second["remaining"] == []
    category = conn.execute("SELECT category FROM etf_category WHERE code='990103'").fetchone()[0]
    assert category == "style"


def test_load_agent_env_only_fills_allowed_unset_keys(tmp_path, monkeypatch) -> None:
    for key in ("DEEPSEEK_API_KEY", "PENTAD_AGENT_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("PENTAD_AGENT_API_KEY", "existing-key")
    env_file = tmp_path / "agent.env"
    env_file.write_text(
        "\n".join(
            [
                "# local agent secrets",
                "export DEEPSEEK_API_KEY='key-from-file'",
                "PENTAD_AGENT_API_KEY=should-not-override",
                "DEEPSEEK_MODEL=deepseek-chat",
                "DEEPSEEK_BASE_URL=https://api.deepseek.com",
                "OTHER_SECRET=ignored",
                "invalid line",
            ]
        ),
        encoding="utf-8",
    )
    loaded = load_agent_env(env_file)
    assert set(loaded) == {"DEEPSEEK_API_KEY", "DEEPSEEK_MODEL", "DEEPSEEK_BASE_URL"}
    assert os.environ["PENTAD_AGENT_API_KEY"] == "existing-key"
    assert os.environ["DEEPSEEK_API_KEY"] == "key-from-file"
    assert "OTHER_SECRET" not in os.environ
    assert load_agent_env(tmp_path / "missing.env") == ()

    monkeypatch.setenv("PENTAD_AGENT_ENV_FILE", str(env_file))
    assert agent_env_file() == env_file
