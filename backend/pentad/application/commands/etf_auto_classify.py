"""新增 ETF 自动分类定时任务：发现未分类在册 ETF，调用内嵌 Agent 分析并校验写入。

本模块是调度器触发的写用例：只读取 `etfs` 与 `etf_category` 的缺失事实，按批调用
`CategoryAgentService.chat`（密钥来自后端环境变量），再把模型的受控建议交由
`CategoryAgentService.apply_changes` 走现有 `classification_admin` 校验写入口。
自动任务只允许对本次目标新代码执行 `set_classification` / `set_exposures`，
不覆盖已有分类、不应用板块关联元数据变更，也不直接重算派生表。
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pentad.application.agent.models import (
    AgentChange,
    AgentChatRequest,
    AgentChatResult,
    AgentContext,
    AgentCredentials,
    AgentUsage,
)
from pentad.application.agent.service import CategoryAgentService
from pentad.application.runtime.tasks import Report
from pentad.core.db import get_conn
from pentad.finance.marketdata.categories import INDUSTRY_THEME
from pentad.finance.marketdata.repositories import categories as category_repo

AUTO_CLASSIFY_BATCH_SIZE = 20
AUTO_CLASSIFY_MAX_ETFS = 40
_AUTO_APPLY_ACTIONS = ("set_classification", "set_exposures")


@dataclass(frozen=True)
class NewEtfTarget:
    """本次待分析的在册未分类 ETF 的最小描述（来自 etfs 清单）。"""

    code: str
    name: str
    fund_type: str | None
    list_date: str | None
    track_index: str | None


@dataclass(frozen=True)
class _AppliedItem:
    code: str
    action: str
    reason: str | None

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "action": self.action, "reason": self.reason}


@dataclass(frozen=True)
class _ApplyOutcome:
    applied: tuple[_AppliedItem, ...]
    skipped: int
    warnings: tuple[str, ...]


@dataclass(frozen=True)
class _BatchResult:
    codes: tuple[str, ...]
    provider: str
    model: str
    reply: str
    proposed: int
    applied: tuple[_AppliedItem, ...]
    skipped: int
    warnings: tuple[str, ...]
    usage: AgentUsage

    def to_dict(self) -> dict[str, Any]:
        return {
            "codes": list(self.codes),
            "provider": self.provider,
            "model": self.model,
            "reply": self.reply,
            "proposed": self.proposed,
            "applied": [item.to_dict() for item in self.applied],
            "skipped": self.skipped,
            "warnings": list(self.warnings),
            "usage": self.usage.to_dict(),
        }


def _chunks(items: Sequence[NewEtfTarget], size: int) -> list[list[NewEtfTarget]]:
    return [list(items[index : index + size]) for index in range(0, len(items), size)]


def _merge_warnings(*groups: Sequence[str]) -> tuple[str, ...]:
    seen: set[str] = set()
    out: list[str] = []
    for group in groups:
        for warning in group:
            text = str(warning)
            if text and text not in seen:
                seen.add(text)
                out.append(text)
    return tuple(out)


def _action_rank(action: str) -> int:
    """先分类再暴露：模型偶尔把 set_exposures 放在分类前，自动应用时按依赖排序。"""
    if action == "set_classification":
        return 0
    if action == "set_exposures":
        return 1
    return 2


def _analysis_message(batch: Sequence[NewEtfTarget]) -> str:
    lines: list[str] = []
    for item in batch:
        details = [
            f"类型={item.fund_type or '未知'}",
            f"上市日={item.list_date or '未知'}",
            f"跟踪指数={item.track_index or '未知'}",
        ]
        lines.append(f"- {item.code} {item.name}（{'；'.join(details)}）")
    return (
        "以下是在册但尚未分类的 ETF，请仅针对这些代码给出分类建议：\n"
        + "\n".join(lines)
        + "\n要求：\n"
        "1. 只使用当前元数据中已有的分类、行业和板块，按分类准则判定 category；"
        "行业主题必须给出主行业，需要多行业暴露时同时给出 exposures。\n"
        "2. 每只标的优先输出一条 set_classification；行业主题可把 exposures 放在同一 payload，"
        "或紧随其后输出 set_exposures（权重合计 100%，包含主行业且主行业最大）。\n"
        "3. 不要修改已有分类，不要输出 set_board_industries；无法确定时不要输出变更，"
        "并在 reply 中说明不确定原因。"
    )


class AutoClassifyNewEtfs:
    """新增 ETF 自动分类用例：检查未分类清单 → Agent 分析 → 受控校验写入。

    调度器每日在 ETF 清单刷新后调用 `run`；无未分类标的时只读检查并直接成功返回，
    不调用模型。存在缺失分类时按批调用内嵌分类 Agent（密钥仅从后端环境变量读取），
    自动写入范围被硬限制为本次新代码的 `set_classification` / `set_exposures`；
    既有分类不会被覆盖，板块关联元数据不会被自动修改。写入复用
    `CategoryAgentService.apply_changes`（内部即 `classification_admin` 写入口），
    会递增分类版本并记录待修复变化，不在这里直接重建派生数据。
    """

    def __init__(
        self,
        agent: CategoryAgentService,
        conn_factory: Callable[[], Any] = get_conn,
        *,
        batch_size: int = AUTO_CLASSIFY_BATCH_SIZE,
        max_etfs: int = AUTO_CLASSIFY_MAX_ETFS,
    ) -> None:
        if batch_size < 1 or max_etfs < 1:
            raise ValueError("batch_size 与 max_etfs 必须大于 0")
        self.agent = agent
        self._conn_factory = conn_factory
        self._batch_size = batch_size
        self._max_etfs = max_etfs

    def run(self, report: Report = None) -> dict[str, Any]:
        """执行一次自动分类任务，返回本次分析/写入/剩余摘要（写入 ops_task_run.result_json）。

        前置条件：进程环境已配置 `DEEPSEEK_API_KEY` 或 `PENTAD_AGENT_API_KEY`（或启动时
        从私有 env 文件加载）；未分类标的存在但缺密钥时由 Agent 抛 ValueError，任务失败
        并等待调度冷却重试。无未分类标的时不调用模型、直接成功。副作用仅限通过现有
        分类写入口写入分类/暴露及待修复日志；模型网络异常会向上抛出，已成功批次不回滚。
        """
        targets = self._load_targets()
        if not targets:
            self._notify(report, "没有在册未分类 ETF，跳过 Agent 分析")
            return {
                "unclassified": 0,
                "analyzed": [],
                "deferred": [],
                "applied": 0,
                "skipped": 0,
                "remaining": [],
                "batches": [],
                "warnings": [],
            }

        selected = targets[: self._max_etfs]
        deferred = [item.code for item in targets[self._max_etfs :]]
        batches = _chunks(selected, self._batch_size)
        self._notify(
            report,
            f"发现 {len(targets)} 只未分类 ETF，本次分析 {len(selected)} 只（{len(batches)} 批）",
        )
        results: list[_BatchResult] = []
        for index, batch in enumerate(batches, 1):
            codes = tuple(item.code for item in batch)
            self._notify(report, f"Agent 分析第 {index}/{len(batches)} 批：{', '.join(codes)}")
            chat = self._analyze_batch(batch)
            outcome = self._apply_changes(chat.changes, set(codes))
            result = _BatchResult(
                codes=codes,
                provider=chat.provider,
                model=chat.model,
                reply=chat.reply,
                proposed=len(chat.changes),
                applied=outcome.applied,
                skipped=outcome.skipped,
                warnings=_merge_warnings(chat.warnings, outcome.warnings),
                usage=chat.usage,
            )
            results.append(result)
            self._notify(
                report,
                f"第 {index} 批完成：建议 {len(chat.changes)} 条，写入 {len(outcome.applied)} 条，"
                f"跳过 {outcome.skipped} 条",
            )

        remaining = [item.code for item in self._load_targets()]
        applied_total = sum(len(item.applied) for item in results)
        skipped_total = sum(item.skipped for item in results)
        warnings = _merge_warnings(*(item.warnings for item in results))
        self._notify(report, self._final_message(applied_total, len(remaining)))
        return {
            "unclassified": len(targets),
            "analyzed": [code for item in results for code in item.codes],
            "deferred": deferred,
            "applied": applied_total,
            "skipped": skipped_total,
            "remaining": remaining,
            "batches": [item.to_dict() for item in results],
            "warnings": list(warnings),
        }

    def _load_targets(self) -> list[NewEtfTarget]:
        conn = self._conn_factory()
        return [
            NewEtfTarget(
                code=str(row["code"]),
                name=str(row["name"]),
                fund_type=row["fund_type"],
                list_date=row["list_date"],
                track_index=row["track_index"],
            )
            for row in category_repo.list_unclassified_active(conn)
        ]

    def _analyze_batch(self, batch: Sequence[NewEtfTarget]) -> AgentChatResult:
        codes = tuple(item.code for item in batch)
        request = AgentChatRequest(
            message=_analysis_message(batch),
            credentials=AgentCredentials(),
            context=AgentContext(
                active_tab="auto_new_etf",
                filters={},
                visible_codes=codes,
                selected_codes=codes,
            ),
        )
        return self.agent.chat(request)

    def _apply_changes(
        self, changes: Sequence[AgentChange], targets: set[str]
    ) -> _ApplyOutcome:
        warnings: list[str] = []
        applied: list[_AppliedItem] = []
        skipped = 0
        ordered = sorted(
            enumerate(changes), key=lambda pair: (_action_rank(pair[1].action), pair[0])
        )
        for _, change in ordered:
            action = change.action
            code = str(change.payload.get("code") or "").strip()
            if action not in _AUTO_APPLY_ACTIONS:
                warnings.append(f"自动任务忽略动作 {action}（{code or '-'}）")
                skipped += 1
                continue
            if code not in targets:
                warnings.append(f"自动任务忽略非本批目标变更：{action} {code or '-'}")
                skipped += 1
                continue
            if action == "set_classification" and not self._is_unclassified(code):
                warnings.append(f"{code} 已有分类或不在册，跳过自动覆盖")
                skipped += 1
                continue
            if action == "set_exposures" and not self._is_industry_theme(code):
                warnings.append(f"{code} 当前不是行业主题 ETF，跳过 set_exposures")
                skipped += 1
                continue
            try:
                result = self.agent.apply_changes([change.to_dict()])
            except ValueError as exc:
                warnings.append(f"{code} {action} 应用失败：{exc}")
                skipped += 1
                continue
            if int(result.get("applied") or 0) > 0:
                applied.append(
                    _AppliedItem(code=code, action=action, reason=change.reason)
                )
            else:
                skipped += 1
        return _ApplyOutcome(tuple(applied), skipped, tuple(warnings))

    def _is_unclassified(self, code: str) -> bool:
        conn = self._conn_factory()
        row = conn.execute(
            "SELECT 1 FROM etfs e LEFT JOIN etf_category c ON c.code=e.code "
            "WHERE e.code=? AND e.status='active' AND c.code IS NULL",
            (code,),
        ).fetchone()
        return row is not None

    def _is_industry_theme(self, code: str) -> bool:
        conn = self._conn_factory()
        row = conn.execute(
            "SELECT category FROM etf_category WHERE code=?", (code,)
        ).fetchone()
        return row is not None and str(row[0]) == INDUSTRY_THEME

    def _notify(self, report: Report, message: str) -> None:
        if report:
            report(message)

    def _final_message(self, applied: int, remaining: int) -> str:
        if remaining:
            return f"自动分类完成：写入 {applied} 条，剩余 {remaining} 只未分类"
        return f"自动分类完成：写入 {applied} 条，全部在册 ETF 已分类"
