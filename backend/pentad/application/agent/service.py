"""ETF 分类 Agent 编排：拼提示词、调用供应商、解析受控变更、应用变更。

密钥只在本次请求内使用，不落库、不写日志；无密钥时可读提示词/协议，调用返回明确错误。
"""

from __future__ import annotations

import json
import re
from typing import Any

from pentad.application.agent.models import (
    ALLOWED_ACTIONS,
    AgentChange,
    AgentChatRequest,
    AgentChatResult,
    AgentContext,
)
from pentad.application.agent.prompt import build_prompt_bundle, build_system_prompt
from pentad.application.agent.providers import DEFAULT_PROVIDER, get_provider
from pentad.application.queries.readers import Readers
from pentad.core.db import get_conn
from pentad.finance.classification_api import ClassificationWriter


def _strip_fences(text: str) -> str:
    value = text.strip()
    if value.startswith("```"):
        value = re.sub(r"^```(?:json)?\s*", "", value, flags=re.IGNORECASE)
        value = re.sub(r"\s*```$", "", value)
    return value.strip()


def _extract_json(text: str) -> dict[str, Any] | None:
    cleaned = _strip_fences(text)
    for candidate in (cleaned, cleaned[cleaned.find("{") : cleaned.rfind("}") + 1] if "{" in cleaned else ""):
        if not candidate:
            continue
        try:
            value = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict):
            return value
    return None


def _normalize_exposure_items(raw: Any) -> list[dict[str, Any]] | None:
    if not isinstance(raw, list):
        return None
    out: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            return None
        industry = item.get("industry")
        weight = item.get("weight")
        if not isinstance(industry, str) or not isinstance(weight, (int, float)):
            return None
        out.append({"industry": industry, "weight": float(weight)})
    return out


def _normalize_changes(raw: Any) -> tuple[list[AgentChange], list[str]]:
    changes: list[AgentChange] = []
    warnings: list[str] = []
    if raw is None:
        return changes, warnings
    if not isinstance(raw, list):
        return changes, ["changes 不是数组，已忽略"]
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            warnings.append(f"第 {index} 条变更不是对象，已忽略")
            continue
        action = str(item.get("action") or "").strip()
        if action not in ALLOWED_ACTIONS:
            warnings.append(f"第 {index} 条变更动作不支持: {action or '-'}")
            continue
        payload = item.get("payload")
        if not isinstance(payload, dict):
            # 兼容模型把字段直接放在顶层而不是 payload 内
            payload = {
                key: value
                for key, value in item.items()
                if key not in ("action", "reason")
            }
        reason = item.get("reason")
        if action == "set_classification":
            code = str(payload.get("code") or "").strip()
            category = str(payload.get("category") or "").strip()
            if not code or not category:
                warnings.append(f"第 {index} 条 set_classification 缺少 code/category")
                continue
            clean: dict[str, Any] = {"code": code, "category": category}
            for key in ("industry", "board"):
                if key in payload:
                    clean[key] = payload.get(key)
            if payload.get("exposures") is not None:
                exposures = _normalize_exposure_items(payload.get("exposures"))
                if exposures is None:
                    warnings.append(f"第 {index} 条 exposures 格式非法")
                    continue
                clean["exposures"] = exposures
            changes.append(
                AgentChange(action=action, payload=clean, reason=str(reason) if reason else None)
            )
        elif action == "set_exposures":
            code = str(payload.get("code") or "").strip()
            exposures = _normalize_exposure_items(payload.get("exposures"))
            if not code or exposures is None:
                warnings.append(f"第 {index} 条 set_exposures 缺少 code 或 exposures 非法")
                continue
            changes.append(
                AgentChange(
                    action=action,
                    payload={"code": code, "exposures": exposures},
                    reason=str(reason) if reason else None,
                )
            )
        elif action == "set_board_industries":
            board = str(payload.get("board") or "").strip()
            industries = payload.get("industries")
            if not board or not isinstance(industries, list) or not all(
                isinstance(x, str) for x in industries
            ):
                warnings.append(f"第 {index} 条 set_board_industries 格式非法")
                continue
            changes.append(
                AgentChange(
                    action=action,
                    payload={"board": board, "industries": industries},
                    reason=str(reason) if reason else None,
                )
            )
    return changes, warnings


def _normalized_filters(filters: Any) -> dict[str, Any]:
    source = filters if isinstance(filters, dict) else {}
    return {str(key): source[key] for key in sorted(source, key=lambda item: str(item))}


def _normalized_codes(codes: Any) -> list[str]:
    values = {str(code).strip() for code in codes if str(code).strip()}
    return sorted(values)


def _count_key(counter: dict[str, int], key: Any, label: str) -> None:
    name = str(key) if key not in (None, "") else label
    counter[name] = counter.get(name, 0) + 1


def _match_scope_rows(rows: list[dict[str, Any]], filters: dict[str, Any], selected: list[str]) -> list[dict[str, Any]]:
    """按页面参数过滤 ETF×分类扁平行；口径与旧 SQL WHERE 完全一致（code 升序保持）。"""
    if selected:
        wanted = set(selected)
        return [row for row in rows if str(row["code"]) in wanted]
    out = rows
    if filters.get("unclassified"):
        def _unclassified(row: dict[str, Any]) -> bool:
            category = row["category"]
            return str(row.get("status") or "") == "active" and (
                category is None or str(category).strip() == ""
            )

        out = [row for row in out if _unclassified(row)]
    if filters.get("category"):
        needle = str(filters["category"])
        out = [row for row in out if row["category"] is not None and str(row["category"]) == needle]
    if filters.get("industry"):
        needle = str(filters["industry"])
        out = [row for row in out if row["industry"] is not None and str(row["industry"]) == needle]
    if filters.get("board"):
        needle = str(filters["board"])
        out = [row for row in out if row["board"] is not None and str(row["board"]) == needle]
    if filters.get("q"):
        keyword = str(filters["q"]).strip().lower()
        out = [
            row
            for row in out
            if keyword in str(row["code"] or "").lower() or keyword in str(row["name"] or "").lower()
        ]
    return out


def _scope_snapshot(readers: Readers, conn: Any, context: AgentContext, limit: int = 160) -> dict[str, Any]:
    """按前端页面参数读取 ETF 分类/暴露范围，供 Agent 分析（只读、稳定排序、截断保护）。

    数据经 `EtfCatalogReader` 读取（元数据 label、分类扁平行、暴露映射），
    过滤在应用层完成，口径与既有 SQL WHERE 一致。
    """
    catalog = readers.classification
    labels = catalog.metadata_labels(conn)
    industry_labels = labels["industry"]
    category_labels = labels["category"]
    board_labels = labels["board"]
    filters = _normalized_filters(context.filters)
    selected = _normalized_codes(context.selected_codes)
    rows = _match_scope_rows(catalog.classification_rows(conn), filters, selected)
    exposure_by_code = catalog.industry_exposure_map(conn)
    exposure_industry = filters.get("exposure_industry")
    exposure_multi_only = bool(filters.get("exposure_multi_only"))
    exposure_q = str(filters.get("exposure_q") or "").strip().lower()
    matched_rows: list[dict[str, Any]] = []
    for row in rows:
        code = str(row["code"])
        name = str(row["name"] or "")
        category = str(row["category"]) if row["category"] is not None else None
        primary = str(row["industry"]) if row["industry"] is not None else None
        board = str(row["board"]) if row["board"] is not None else None
        weights = exposure_by_code.get(code) or ({primary: 1.0} if primary else {})
        exposures = [
            {"industry": ind, "label": industry_labels.get(ind, ind), "weight": round(w, 4)}
            for ind, w in sorted(weights.items(), key=lambda x: (-x[1], x[0]))
        ]
        if exposure_industry and not any(
            item["industry"] == str(exposure_industry) for item in exposures
        ):
            continue
        if exposure_multi_only and len(exposures) <= 1:
            continue
        if exposure_q and exposure_q not in code.lower() and exposure_q not in name.lower():
            continue
        matched_rows.append(
            {
                "code": code,
                "name": name,
                "fund_type": str(row["fund_type"]) if row["fund_type"] is not None else None,
                "list_date": str(row["list_date"])[:10] if row["list_date"] else None,
                "track_index": str(row["track_index"]) if row["track_index"] is not None else None,
                "category": category,
                "category_label": category_labels.get(category, category) if category else None,
                "industry": primary,
                "industry_label": industry_labels.get(primary, primary) if primary else None,
                "board": board,
                "board_label": board_labels.get(board, board) if board else None,
                "exposures": exposures,
            }
        )
    total_matching = len(matched_rows)
    out_rows = matched_rows[:limit]
    by_category: dict[str, int] = {}
    by_primary_industry: dict[str, int] = {}
    by_board: dict[str, int] = {}
    multi_exposure_count = 0
    for item in out_rows:
        _count_key(by_category, item["category"], "unclassified")
        _count_key(by_primary_industry, item["industry"], "none")
        _count_key(by_board, item["board"], "none")
        if item["category"] == "industry_theme" and len(item["exposures"]) > 1:
            multi_exposure_count += 1
    return {
        "filters": filters,
        "total_matching": total_matching,
        "returned": len(out_rows),
        "truncated": total_matching > len(out_rows),
        "summary_basis": "returned_rows",
        "summary": {
            "by_category": dict(sorted(by_category.items())),
            "by_primary_industry": dict(sorted(by_primary_industry.items())),
            "by_board": dict(sorted(by_board.items())),
            "multi_exposure_count": multi_exposure_count,
        },
        "rows": out_rows,
    }


def _context_for_prompt(context: AgentContext) -> dict[str, Any]:
    """规范化页面参数顺序，等价请求生成相同前缀，便于 DeepSeek 前缀缓存命中。"""
    return {
        "active_tab": context.active_tab,
        "filters": _normalized_filters(context.filters),
        "visible_codes": _normalized_codes(context.visible_codes),
        "selected_codes": _normalized_codes(context.selected_codes),
    }

def _user_prompt(
    message: str, context: AgentContext, scope: dict[str, Any] | None = None
) -> str:
    payload = {
        "context": _context_for_prompt(context),
        "scope_data": scope or {},
    }
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        "请基于下列页面参数、范围数据与问题进行分析。"
        "只返回 JSON 对象 {\"reply\":\"...\",\"changes\":[...]}。\n\n"
        f"页面参数与范围数据：{encoded}\n\n"
        f"用户问题：{message.strip()}"
    )


class CategoryAgentService:
    """ETF 分类内嵌 Agent 服务：提示词配置、模型分析与受控变更应用。

    模型调用只读数据库并返回建议，不直接写库；页面手动变更由用户确认后、定时自动分类
    只对未分类目标新代码筛选后，统一经 `apply_changes` 走与网页相同的后端校验入口
    （`ClassificationWriter`，与 `ManageEtfClassification` 同一写路径，SOP §5）。
    provider、连接工厂、market writer 与 catalog reader 均可注入用于测试。
    """

    def __init__(
        self,
        readers: Readers,
        classification_writer: ClassificationWriter,
        provider_resolver=get_provider,
        conn_factory=get_conn,
    ) -> None:
        self._readers = readers
        self._classification = classification_writer
        self._provider_resolver = provider_resolver
        self._conn_factory = conn_factory

    def config(self) -> dict[str, Any]:
        """返回前端展示/复制的 Agent 配置、动态提示词与请求/响应协议。

        从当前数据库元数据动态生成系统提示词与任务提示词；返回供应商默认值、
        环境变量密钥是否已配置（不返回密钥本身），只读、不调用外部模型。
        """
        return build_prompt_bundle(self._readers, self._conn_factory())

    def chat(self, request: AgentChatRequest) -> AgentChatResult:
        """执行一次手动 Agent 分析/纠错/优化并返回受控变更建议（不写库）。

        输入包含用户问题、可选凭证与前端页面上下文；按上下文范围只读截取 ETF 分类/
        暴露快照，拼接动态系统提示后调用供应商。模型回复按 JSON 解析为 reply 与
        changes（非法条目降级为 warnings）；message 为空、provider 不支持或缺少密钥
        抛 ValueError，供应商网络/HTTP 错误抛 RuntimeError。密钥仅在本次请求内使用，
        不持久化、不写日志。
        """
        message = str(request.message or "").strip()
        if not message:
            raise ValueError("message 不能为空")
        provider = self._provider_resolver(request.credentials.provider)
        conn = self._conn_factory()
        system_prompt = build_system_prompt(self._readers, conn)
        scope = _scope_snapshot(self._readers, conn, request.context)
        user_prompt = _user_prompt(message, request.context, scope)
        completion = provider.complete(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            credentials=request.credentials,
        )
        text = completion.text
        data = _extract_json(text)
        warnings: list[str] = []
        if data is None:
            reply = text.strip()
            changes: list[AgentChange] = []
            warnings.append("模型回复不是合法 JSON，已按普通文本返回")
        else:
            reply = str(data.get("reply") or "").strip() or text.strip()
            changes, warnings = _normalize_changes(data.get("changes"))
        return AgentChatResult(
            provider=getattr(provider, "name", request.credentials.provider or DEFAULT_PROVIDER),
            model=provider.model_for(request.credentials),
            reply=reply,
            changes=tuple(changes),
            warnings=tuple(warnings),
            usage=completion.usage,
        )

    def apply_changes(self, raw_changes: Any) -> dict[str, Any]:
        """应用用户已确认或自动分类任务筛选后的 Agent 受控变更，复用网页校验写入口。

        支持 set_classification / set_exposures / set_board_industries；按顺序逐条写入，
        每条成功变更自行递增分类版本并写 etf_data_change，不自动触发重建。任一条校验
        失败时抛 ValueError（带序号；此前条目已提交，不保证回滚）；空变更返回 applied=0。
        自动分类任务的代码/动作范围限制在其命令层完成，本方法不区分调用来源。
        """
        changes, warnings = _normalize_changes(raw_changes)
        if not changes:
            if warnings:
                raise ValueError("；".join(warnings))
            return {"applied": 0, "results": [], "warnings": []}
        conn = self._conn_factory()
        results: list[dict[str, Any]] = []
        for index, change in enumerate(changes, 1):
            try:
                if change.action == "set_classification":
                    result = self._classification.save_category_association(change.payload, conn)
                elif change.action == "set_exposures":
                    result = self._classification.save_industry_exposures(
                        str(change.payload["code"]),
                        change.payload["exposures"],
                        conn,
                    )
                else:
                    result = self._classification.set_board_industries(
                        str(change.payload["board"]),
                        [str(x) for x in change.payload["industries"]],
                        conn,
                    )
            except ValueError as exc:
                raise ValueError(f"第 {index} 条变更应用失败: {exc}") from exc
            results.append(
                {
                    "action": change.action,
                    "result": result,
                    "reason": change.reason,
                }
            )
        return {"applied": len(results), "results": results, "warnings": warnings}


