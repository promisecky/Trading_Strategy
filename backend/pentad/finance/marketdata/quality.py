"""ETF 原始数据与派生口径自检。

检查目标：
1. 原始行情完整性（非正/空收盘、raw_close 缺失）；
2. 复权事件与复权基准状态（待处理事件、需要全量修复的 ETF）；
3. 份额跳变是否都已甄别为 split / flow；
4. 行业主题份额增长是否仍在用未归一的原始份额（历史污染扫描）；
5. 派生数据（排名、全天候）和当前复权/份额折算版本是否一致。

本模块只读数据库；不修改原始事实，也不直接触发重算。修复由应用层
`RepairDerivedData` 根据 `etf_data_change` 或自检报告执行。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pentad.finance.allweather.data import theme_flow
from pentad.finance.marketdata import changes

SHARE_JUMP_SCAN_RATIO = 1.3
THEME_MISMATCH_TOLERANCE = 0.005  # 主题20日份额增长相差 0.5 个百分点即报告


@dataclass(frozen=True)
class QualityIssue:
    """自检发现的一条问题或结论。"""

    key: str
    severity: str  # error | warning | info
    summary: str
    details: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "severity": self.severity,
            "summary": self.summary,
            "details": self.details,
        }


@dataclass(frozen=True)
class QualityReport:
    """一次 ETF 数据自检的完整结果。"""

    checked_at: str
    ok: bool
    issues: tuple[QualityIssue, ...]
    summary: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "checked_at": self.checked_at,
            "ok": self.ok,
            "summary": self.summary,
            "issues": [issue.to_dict() for issue in self.issues],
        }


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _has_table(conn: sqlite3.Connection, table: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _check_raw_prices(conn: sqlite3.Connection, limit: int) -> QualityIssue:
    total, bad_close, legacy_bad_close, missing_raw = conn.execute(
        "SELECT COUNT(*), "
        "SUM(CASE WHEN date >= ? AND (close IS NULL OR close <= 0) THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN date < ? AND (close IS NULL OR close <= 0) THEN 1 ELSE 0 END), "
        "SUM(CASE WHEN raw_close IS NULL THEN 1 ELSE 0 END) FROM etf_daily",
        (changes.REPAIR_MIN_DATE, changes.REPAIR_MIN_DATE),
    ).fetchone()
    total = int(total or 0)
    bad_close = int(bad_close or 0)
    legacy_bad_close = int(legacy_bad_close or 0)
    missing_raw = int(missing_raw or 0)
    recent_missing = int(
        conn.execute(
            "SELECT COUNT(*) FROM etf_daily WHERE raw_close IS NULL AND date >= '2024-01-01'"
        ).fetchone()[0]
        or 0
    )
    bad_examples = [
        {"date": str(row[0])[:10], "code": str(row[1]), "close": row[2]}
        for row in conn.execute(
            "SELECT date, code, close FROM etf_daily "
            "WHERE date >= ? AND (close IS NULL OR close <= 0) "
            "ORDER BY date DESC LIMIT ?",
            (changes.REPAIR_MIN_DATE, limit),
        )
    ]
    missing_examples = [
        {"date": str(row[0])[:10], "code": str(row[1])}
        for row in conn.execute(
            "SELECT date, code FROM etf_daily WHERE raw_close IS NULL "
            "ORDER BY date DESC LIMIT ?",
            (limit,),
        )
    ]
    details = {
        "total_rows": total,
        "bad_close": bad_close,
        "bad_close_legacy_before_2015": legacy_bad_close,
        "missing_raw_close": missing_raw,
        "missing_raw_close_since_2024": recent_missing,
        "bad_close_examples": bad_examples,
        "missing_raw_close_examples": missing_examples,
    }
    if bad_close or recent_missing:
        parts = []
        if bad_close:
            parts.append(f"{bad_close} 条非正/空收盘")
        if recent_missing:
            parts.append(f"2024 年以来缺 raw_close {recent_missing} 条")
        return QualityIssue(
            "raw_price_integrity",
            "warning",
            "原始行情存在 " + "，".join(parts),
            details,
        )
    if missing_raw or legacy_bad_close:
        legacy = f"2015 年前另有 {legacy_bad_close} 条非正复权价，" if legacy_bad_close else ""
        return QualityIssue(
            "raw_price_integrity",
            "info",
            f"派生区间内收盘完整；{legacy}历史区间另有 {missing_raw} 条 raw_close 缺失",
            details,
        )
    return QualityIssue("raw_price_integrity", "info", "原始行情完整", details)


def _check_adjustments(conn: sqlite3.Connection, limit: int) -> QualityIssue:
    pending = [
        {
            "code": str(row[0]),
            "ex_date": str(row[1])[:10],
            "kind": str(row[2]),
            "factor": row[3],
            "offset": row[4],
            "detected_at": row[5],
        }
        for row in conn.execute(
            "SELECT code, ex_date, kind, factor, offset, detected_at FROM etf_adjust_event "
            "WHERE applied_at IS NULL ORDER BY ex_date DESC, code LIMIT ?",
            (limit,),
        )
    ]
    pending_total = int(
        conn.execute("SELECT COUNT(*) FROM etf_adjust_event WHERE applied_at IS NULL").fetchone()[0]
        or 0
    )
    state_rows = {
        (str(row[0]), str(row[1] or "")): int(row[2] or 0)
        for row in conn.execute(
            "SELECT e.status, COALESCE(s.basis_kind, 'missing'), COUNT(*) "
            "FROM etfs e LEFT JOIN etf_adjust_state s ON s.code=e.code "
            "GROUP BY e.status, COALESCE(s.basis_kind, 'missing')"
        )
    }
    active_unknown = state_rows.get(("active", "unknown"), 0)
    active_missing = state_rows.get(("active", "missing"), 0)
    active_trusted = sum(
        state_rows.get(("active", kind), 0)
        for kind in ("incremental_full_pull", "manual", "source_full_repair")
    )
    needs_repair = int(
        conn.execute(
            "SELECT COUNT(*) FROM etf_adjust_state s JOIN etfs e ON e.code=s.code "
            "WHERE e.status='active' AND s.pending_reason='needs_full_repair'"
        ).fetchone()[0]
        or 0
    )
    details = {
        "pending_events": pending_total,
        "pending_examples": pending,
        "active_unknown_basis": active_unknown,
        "active_missing_state": active_missing,
        "active_trusted_basis": active_trusted,
        "needs_full_repair": needs_repair,
    }
    if pending_total or needs_repair:
        return QualityIssue(
            "adjustment_coverage",
            "warning",
            f"复权事件待修复 {pending_total} 条，需要全量修复的 ETF {needs_repair} 只；"
            f"active 里 {active_unknown} 只基准未知",
            details,
        )
    if active_unknown or active_missing:
        return QualityIssue(
            "adjustment_coverage",
            "info",
            f"无待处理复权事件；active 里 {active_unknown} 只未知基准、{active_missing} 只无状态",
            details,
        )
    return QualityIssue("adjustment_coverage", "info", "复权基准与事件状态正常", details)


def _check_share_scales(conn: sqlite3.Connection, limit: int) -> QualityIssue:
    known = {
        (str(row[0]), str(row[1])[:10])
        for row in conn.execute("SELECT code, date FROM etf_share_scale")
    }
    jumps = conn.execute(
        """
        SELECT code, date, shares_yi / prev AS ratio FROM (
            SELECT code, date, shares_yi, LAG(shares_yi) OVER (PARTITION BY code ORDER BY date) AS prev
            FROM etf_shares
        )
        WHERE prev > 0 AND shares_yi > 0 AND (shares_yi / prev >= ? OR shares_yi / prev <= ?)
        ORDER BY date DESC, code
        """,
        (SHARE_JUMP_SCAN_RATIO, 1 / SHARE_JUMP_SCAN_RATIO),
    ).fetchall()
    unclassified = [
        {"code": str(row[0]), "date": str(row[1])[:10], "ratio": round(float(row[2]), 4)}
        for row in jumps
        if (str(row[0]), str(row[1])[:10]) not in known
    ]
    split_count = int(
        conn.execute("SELECT COUNT(*) FROM etf_share_scale WHERE method='split'").fetchone()[0] or 0
    )
    flow_count = int(
        conn.execute("SELECT COUNT(*) FROM etf_share_scale WHERE method='flow'").fetchone()[0] or 0
    )
    details = {
        "jump_candidates": len(jumps),
        "unclassified_jumps": len(unclassified),
        "unclassified_examples": unclassified[:limit],
        "split_events": split_count,
        "flow_events": flow_count,
    }
    if unclassified:
        return QualityIssue(
            "share_scale_coverage",
            "warning",
            f"份额单日跳变还有 {len(unclassified)} 条未甄别为 split/flow",
            details,
        )
    return QualityIssue(
        "share_scale_coverage",
        "info",
        f"份额跳变已全部甄别：split {split_count} 条，flow {flow_count} 条",
        details,
    )


def _check_theme_growth(conn: sqlite3.Connection, limit: int) -> QualityIssue:
    if not _has_table(conn, "fact_macro_daily") or not _has_table(conn, "trade_calendar"):
        return QualityIssue("theme_share_growth", "info", "缺少宏观事实或交易日历，跳过主题份额检查", {})
    dates = [str(row[0])[:10] for row in conn.execute("SELECT date FROM trade_calendar ORDER BY date")]
    stored = {
        str(row[0])[:10]: row[1]
        for row in conn.execute(
            "SELECT signal_date, theme_share_growth20 FROM fact_macro_daily "
            "WHERE theme_share_growth20 IS NOT NULL ORDER BY signal_date"
        )
    }
    if not dates or not stored:
        return QualityIssue("theme_share_growth", "info", "暂无主题份额增长事实，跳过对比", {})
    try:
        corrected = theme_flow.build_theme_share_growth_series(conn, dates)
    except Exception as exc:  # noqa: BLE001 - 自检不应因单模块异常中断
        return QualityIssue(
            "theme_share_growth",
            "warning",
            f"主题份额增长复算失败: {type(exc).__name__}: {exc}",
            {},
        )
    mismatches: list[dict[str, Any]] = []
    max_diff = 0.0
    compared = 0
    for day in sorted(stored):
        old = stored[day]
        new = corrected.get(day)
        if old is None or new is None:
            continue
        compared += 1
        diff = abs(float(old) - float(new))
        if diff > max_diff:
            max_diff = diff
        if diff > THEME_MISMATCH_TOLERANCE:
            mismatches.append(
                {"date": day, "stored": round(float(old), 4), "corrected": round(float(new), 4)}
            )
    details = {
        "compared_days": compared,
        "mismatch_days": len(mismatches),
        "max_abs_diff": round(max_diff, 4),
        "tolerance": THEME_MISMATCH_TOLERANCE,
        "earliest_mismatch": mismatches[0]["date"] if mismatches else None,
        "latest_mismatch": mismatches[-1]["date"] if mismatches else None,
        "examples": mismatches[:limit],
    }
    if mismatches:
        return QualityIssue(
            "theme_share_growth",
            "warning",
            f"主题20日份额增长与拆分归一后结果不一致 {len(mismatches)} 天，"
            f"最大差 {max_diff:.4f}，最早 {mismatches[0]['date']}",
            details,
        )
    return QualityIssue(
        "theme_share_growth",
        "info",
        f"主题20日份额增长已与拆分归一结果一致（比对 {compared} 天）",
        details,
    )


def _check_revisions(conn: sqlite3.Connection, limit: int) -> QualityIssue:
    current = changes.current_revisions(conn)
    pending = changes.pending_changes(conn)
    ranking_stale = {"days": 0, "earliest": None, "latest": None}
    allweather_stale = {"days": 0, "earliest": None, "latest": None}
    latest_ranking = {"date": None, "qfq_revision": None}
    latest_allweather = {"date": None, "qfq_revision": None}
    if current.qfq_revision:
        if _has_table(conn, "ranking_run"):
            row = conn.execute(
                "SELECT COUNT(*), MIN(signal_date), MAX(signal_date) FROM ranking_run "
                "WHERE qfq_revision IS NOT NULL AND qfq_revision != '' AND qfq_revision != ?",
                (current.qfq_revision,),
            ).fetchone()
            ranking_stale = {
                "days": int(row[0] or 0),
                "earliest": str(row[1])[:10] if row[1] else None,
                "latest": str(row[2])[:10] if row[2] else None,
            }
            latest_row = conn.execute(
                "SELECT signal_date, qfq_revision FROM ranking_run ORDER BY signal_date DESC LIMIT 1"
            ).fetchone()
            if latest_row is not None:
                latest_ranking = {
                    "date": str(latest_row[0])[:10],
                    "qfq_revision": latest_row[1],
                }
        if _has_table(conn, "allweather_state_daily"):
            row = conn.execute(
                "SELECT COUNT(*), MIN(date), MAX(date) FROM allweather_state_daily "
                "WHERE qfq_revision IS NOT NULL AND qfq_revision != '' AND qfq_revision != ?",
                (current.qfq_revision,),
            ).fetchone()
            allweather_stale = {
                "days": int(row[0] or 0),
                "earliest": str(row[1])[:10] if row[1] else None,
                "latest": str(row[2])[:10] if row[2] else None,
            }
            latest_row = conn.execute(
                "SELECT date, qfq_revision FROM allweather_state_daily ORDER BY date DESC LIMIT 1"
            ).fetchone()
            if latest_row is not None:
                latest_allweather = {
                    "date": str(latest_row[0])[:10],
                    "qfq_revision": latest_row[1],
                }
    marker_mismatches = changes.revision_mismatches(current)
    details = {
        "revisions": current.to_dict(),
        "marker_mismatches": marker_mismatches,
        "pending_changes": len(pending),
        "pending_earliest": pending[0].repair_from if pending else None,
        "pending_examples": [item.to_dict() for item in pending[:limit]],
        "ranking_stale": ranking_stale,
        "allweather_stale": allweather_stale,
        "latest_ranking": latest_ranking,
        "latest_allweather": latest_allweather,
    }
    problems: list[str] = []
    if latest_ranking["date"] and latest_ranking["qfq_revision"] != current.qfq_revision:
        problems.append(f"最新排名 {latest_ranking['date']} 复权版本过期")
    if latest_allweather["date"] and latest_allweather["qfq_revision"] != current.qfq_revision:
        problems.append(f"最新全天候 {latest_allweather['date']} 复权版本过期")
    if marker_mismatches:
        problems.append("派生版本标记不一致: " + ",".join(marker_mismatches))
    if pending:
        problems.append(f"待修复变化 {len(pending)} 条")
    history_note = (
        f"历史旧版本行：排名 {ranking_stale['days']} 天、全天候 {allweather_stale['days']} 天"
        if ranking_stale["days"] or allweather_stale["days"]
        else ""
    )
    if problems:
        return QualityIssue("derived_revisions", "warning", "；".join(problems), details)
    if history_note:
        return QualityIssue("derived_revisions", "info", f"最新派生版本一致；{history_note}", details)
    return QualityIssue("derived_revisions", "info", "派生版本与当前原始数据版本一致", details)


def run_self_check(
    conn: sqlite3.Connection | None = None,
    *,
    limit: int = 10,
    include_theme_growth: bool = True,
) -> QualityReport:
    """执行 ETF 原始数据与派生口径自检，返回结构化报告（只读）。"""
    if conn is None:
        from pentad.core.db import get_conn

        conn = get_conn()
    limit = max(1, min(int(limit), 100))
    issues = [
        _check_raw_prices(conn, limit),
        _check_adjustments(conn, limit),
        _check_share_scales(conn, limit),
        _check_revisions(conn, limit),
    ]
    if include_theme_growth:
        issues.append(_check_theme_growth(conn, limit))
    counts = {"error": 0, "warning": 0, "info": 0}
    for issue in issues:
        counts[issue.severity] = counts.get(issue.severity, 0) + 1
    return QualityReport(
        checked_at=_now(),
        ok=counts["error"] == 0 and counts["warning"] == 0,
        issues=tuple(issues),
        summary=counts,
    )


def suggest_repair_plan(report: QualityReport) -> dict[str, Any]:
    """根据自检报告给出可执行的派生修复建议（供应用层/运维使用）。

    仅对能通过重算派生表修复的问题给出日期；原始数据待修复事件/缺失行情等只报告，
    不伪造修复范围。
    """
    by_key = {issue.key: issue for issue in report.issues}
    starts: list[str] = []
    rebuild_macro = False
    rebuild_rankings = False
    rebuild_allweather = False
    reasons: list[str] = []
    theme = by_key.get("theme_share_growth")
    if theme and theme.severity != "info" and theme.details.get("earliest_mismatch"):
        starts.append(str(theme.details["earliest_mismatch"]))
        rebuild_macro = True
        rebuild_rankings = True
        rebuild_allweather = True
        reasons.append("主题份额增长历史与拆分归一结果不一致")
    revisions = by_key.get("derived_revisions")
    if revisions and revisions.severity != "info":
        latest_ranking = revisions.details.get("latest_ranking") or {}
        latest_aw = revisions.details.get("latest_allweather") or {}
        revisions_state = revisions.details.get("revisions") or {}
        current_rev = revisions_state.get("qfq_revision")
        if latest_ranking.get("date") and latest_ranking.get("qfq_revision") != current_rev:
            starts.append(str(latest_ranking["date"]))
            rebuild_macro = True
            rebuild_rankings = True
            rebuild_allweather = True
            reasons.append("最新排名复权版本过期")
        if latest_aw.get("date") and latest_aw.get("qfq_revision") != current_rev:
            starts.append(str(latest_aw["date"]))
            rebuild_macro = True
            rebuild_rankings = True
            rebuild_allweather = True
            reasons.append("最新全天候复权版本过期")
        pending_earliest = revisions.details.get("pending_earliest")
        if pending_earliest:
            starts.append(str(pending_earliest))
            rebuild_macro = True
            rebuild_rankings = True
            rebuild_allweather = True
            reasons.append("存在待修复历史变化")
    start = min(starts) if starts else None
    return {
        "required": start is not None,
        "start": start,
        "rebuild_macro": rebuild_macro,
        "rebuild_rankings": rebuild_rankings,
        "rebuild_allweather": rebuild_allweather,
        "reasons": reasons,
    }
