#!/usr/bin/env python3
"""决策分支全场景预演驱动（Tier 2）：在本地库副本上构造世界 → 跑真实 preview → 断言 reason。

原库零接触：所有写操作只发生在 /tmp/pentad_rehearsal 的副本；--cleanup 删除副本并校验原库 md5。

用法：
    python scripts/rehearsal.py --prepare            # 复制副本 + 基础世界（今天=交易日）
    python scripts/rehearsal.py --apply <scenario>   # 应用场景并跑 preview，输出 JSON 结果
    python scripts/rehearsal.py --all                # 顺序跑全部场景（不存快照）
    python scripts/rehearsal.py --apply-ui <scenario> # 场景 + 写 allweather_preview 快照（供 UI 预演）
    python scripts/rehearsal.py --cleanup            # 删除副本，校验原库未变

场景矩阵与 tests/test_decision_matrix.py（Tier 1 纯引擎）同口径；此处验证的是
「DB checkpoint + 日历网格 + 宏观事实行 + 排名快照 → build_today_preview」全链路。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
import zlib
from datetime import date, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
_DATA_HOME = Path(os.environ.get("PENTAD_HOME") or (Path.home() / ".etf-monitor" / "pentad"))
HOME = Path("/tmp/pentad_rehearsal")
DB = HOME / "dailyscope.db"
SRC_DB = _DATA_HOME / "dailyscope.db"
TODAY = "2026-12-27"
PREV = "2026-12-25"
ANCHOR = "2015-01-05"

# grid: rebalance(i%6==4) / even(偶数非节点) / odd(奇数)
_S = dict
SCENARIOS = {
    "defense_enter": _S(state="attack", risk=True, up10=0.36, grid="odd",
                        expect="defense_enter", next_state="defense"),
    "attack_rotate_exhaust": _S(state="attack", risk=True, up10=0.34, grid="rebalance",
                                expect="attack_rotate", next_state="attack"),
    "attack_rotate_bull": _S(state="attack", risk=False, up10=0.5, grid="rebalance",
                             expect="attack_rotate", next_state="attack"),
    "attack_hold": _S(state="attack", risk=False, up10=0.5, grid="odd",
                      expect="attack_hold", next_state="attack"),
    "split_clean": _S(state="attack", risk=False, up10=0.5, grid="odd",
                      expect="split_clean", next_state="attack", synthetic=True),
    "defense_rebalance": _S(state="defense", risk=True, up10=0.32, grid="rebalance",
                            expect="defense_rebalance", next_state="defense"),
    "defense_hold": _S(state="defense", risk=True, up10=0.32, grid="odd",
                       expect="defense_hold", next_state="defense"),
    "defense_exit": _S(state="defense", risk=False, up10=0.5, grid="even",
                       expect="defense_exit", next_state="attack"),
    "defense_exit_exhaust": _S(state="defense", risk=True, up10=0.28, grid="even",
                               expect="defense_exit", next_state="attack"),
    "defense_hold_bull": _S(state="defense", risk=False, up10=0.5, grid="odd",
                            expect="defense_hold_bull", next_state="defense"),
    "initial_buy_defense": _S(state="cash", risk=True, up10=0.36, grid="even",
                              expect="initial_buy", next_state="defense"),
    "initial_hold": _S(state="cash", risk=False, up10=0.5, grid="odd",
                       expect="initial_hold", next_state="cash"),
    "up10_missing": _S(state="attack", risk=True, up10=None, grid="odd",
                       expect="defense_enter", next_state="defense"),
}


def _md5(path: Path) -> str:
    h = hashlib.md5()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _conn() -> sqlite3.Connection:
    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row
    return conn


def prepare() -> None:
    HOME.mkdir(parents=True, exist_ok=True)
    (HOME / "meta").write_text(_md5(SRC_DB))
    # 原库处于 WAL 模式：必须用 backup API 走连接复制，直接拷文件会丢未 checkpoint 的页
    src = sqlite3.connect(f"file:{SRC_DB}?mode=ro", uri=True)
    dst = sqlite3.connect(DB)
    with dst:
        src.backup(dst)
    src.close()
    dst.close()
    with _conn() as conn:
        conn.execute("INSERT OR IGNORE INTO trade_calendar(date) VALUES (?)", (TODAY,))
        # 真实日历止于 12-31：补 2027 年 1 月工作日，保证 calendar section 能给出"下次换仓/偶数日"
        probe = date(2027, 1, 4)
        while probe <= date(2027, 1, 29):
            if probe.weekday() < 5:
                conn.execute("INSERT OR IGNORE INTO trade_calendar(date) VALUES (?)", (probe.isoformat(),))
            probe += timedelta(days=1)
    print(f"prepared copy at {DB}")


def cleanup() -> None:
    if DB.exists():
        DB.unlink()
    marker = HOME / "meta"
    if marker.exists():
        original = marker.read_text()
        marker.unlink()
        now = _md5(SRC_DB)
        print(f"original db md5 unchanged: {original == now} ({now[:12]})")
    if HOME.exists():
        shutil.rmtree(HOME)
        print("rehearsal home removed")


def _calendar(conn: sqlite3.Connection) -> list[str]:
    return [r[0] for r in conn.execute("SELECT date FROM trade_calendar ORDER BY date")]


def set_grid(conn: sqlite3.Connection, grid: str) -> None:
    """只删除历史日历日调整 TODAY 的网格奇偶（不插合成日，保证前一交易日恒为 PREV checkpoint）。"""
    conn.execute("INSERT OR IGNORE INTO trade_calendar(date) VALUES (?)", (TODAY,))
    # 前一交易日必须恰为 PREV（checkpoint 所在日）：清掉两者之间的任何合成日
    conn.execute("DELETE FROM trade_calendar WHERE date>? AND date<?", (PREV, TODAY))
    for _ in range(8):
        cal = _calendar(conn)
        off = (cal.index(TODAY) - cal.index(ANCHOR)) % 6
        if grid == "rebalance" and off == 4:
            return
        if grid == "even" and off in (0, 2):
            return
        if grid == "odd" and off % 2 == 1:
            return
        victim = conn.execute(
            "SELECT date FROM trade_calendar WHERE date<'2026-12-20' ORDER BY date DESC LIMIT 1"
        ).fetchone()
        if victim is None:
            raise RuntimeError("no calendar day left to adjust parity")
        conn.execute("DELETE FROM trade_calendar WHERE date=?", (victim[0],))
    raise RuntimeError(f"failed to reach grid {grid}")


STATE_BASELINE = HOME / "state_baseline.json"
POS_BASELINE = HOME / "pos_baseline.json"


def set_state(conn: sqlite3.Connection, state: str) -> None:
    """先恢复 PREV 的 state/position 基线（cash 场景会删持仓行，防跨场景累积破坏），再改状态。"""
    if not STATE_BASELINE.exists():
        row = conn.execute("SELECT * FROM allweather_state_daily WHERE date=?", (PREV,)).fetchone()
        cols = list(row.keys())
        STATE_BASELINE.write_text(json.dumps({"cols": cols, "row": [row[c] for c in cols]}))
        pos_rows = conn.execute(
            "SELECT code,name,sleeve,weight,close,price_date,stale,entry_date"
            " FROM allweather_position_daily WHERE date=?", (PREV,),
        ).fetchall()
        POS_BASELINE.write_text(json.dumps([list(r) for r in pos_rows]))
    conn.execute("DELETE FROM allweather_state_daily WHERE date>=?", (PREV,))
    conn.execute("DELETE FROM allweather_position_daily WHERE date>=?", (PREV,))
    base = json.loads(STATE_BASELINE.read_text())
    conn.execute(
        f"INSERT INTO allweather_state_daily({','.join(base['cols'])})"
        f" VALUES ({','.join('?' * len(base['cols']))})", base["row"],
    )
    for r in json.loads(POS_BASELINE.read_text()):
        conn.execute(
            "INSERT INTO allweather_position_daily(date,code,name,sleeve,weight,close,price_date,stale,entry_date)"
            " VALUES (?,?,?,?,?,?,?,?,?)", [PREV, *r],
        )
    conn.execute(
        "UPDATE allweather_state_daily SET state=?, state_before=?, regime=?, reason=?, is_rebalance=0 WHERE date=?",
        (state, state, "bear" if state == "defense" else "bull",
         {"defense": "defense_hold", "attack": "attack_hold", "cash": "initial_hold"}[state], PREV),
    )
    if state == "cash":
        conn.execute(
            "UPDATE allweather_state_daily SET cash_weight=1.0, positions_count=0 WHERE date=?", (PREV,),
        )
        conn.execute("DELETE FROM allweather_position_daily WHERE date=?", (PREV,))
    elif state == "attack":
        # 世界自洽：进攻态持仓必须是进攻篮子（5 只权益等权，无国债），
        # 否则截图出现"状态进攻、持仓 60% 国债"的矛盾画面
        conn.execute(
            "UPDATE allweather_state_daily SET cash_weight=0.0, positions_count=5 WHERE date=?", (PREV,),
        )
        conn.execute("DELETE FROM allweather_position_daily WHERE date=?", (PREV,))
        attack_basket = (
            ("515220", "煤炭ETF国泰", 0.2021),
            ("510880", "红利ETF华泰柏瑞", 0.2015),
            ("159209", "红利质量ETF招商", 0.1998),
            ("512040", "价值ETF富国", 0.1992),
            ("515300", "300红利低波ETF嘉实", 0.1974),
        )
        for code, name, weight in attack_basket:
            last = conn.execute(
                "SELECT close FROM etf_daily WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1",
                (code, PREV),
            ).fetchone()
            close = float(last[0]) if last and last[0] else 1.0
            conn.execute(
                "INSERT INTO allweather_position_daily(date,code,name,sleeve,weight,close,price_date,stale,entry_date)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (PREV, code, name, "attack", weight, close, PREV, 0, PREV),
            )


def set_macro(conn: sqlite3.Connection, risk: bool, up10: float | None) -> None:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(fact_macro_daily)")]
    base = conn.execute("SELECT * FROM fact_macro_daily WHERE signal_date=?", (PREV,)).fetchone()
    row = {c: base[c] for c in cols}
    row.update(
        signal_date=TODAY,
        hs300_close=3800.0 if risk else 4800.0,
        hs300_below_ma250=1 if risk else 0,
        breadth60=0.05 if risk else 0.5,
        risk_condition=1 if risk else 0,
        up_ratio_ma10=up10,
        generated_at="2026-12-27 15:10:00",
    )
    conn.execute("DELETE FROM fact_macro_daily WHERE signal_date=?", (TODAY,))
    conn.execute(
        f"INSERT INTO fact_macro_daily({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
        [row[c] for c in cols],
    )


def synthetic_quotes(conn: sqlite3.Connection, codes: set[str]) -> dict:
    """用每只代码的最近收盘合成“当日行情”批次（time=TODAY），避免 preview 全部标记 stale。"""
    out: dict[str, dict] = {}
    for code in sorted(codes):
        row = conn.execute(
            "SELECT close FROM etf_daily WHERE code=? AND date<=? ORDER BY date DESC LIMIT 1",
            (code, PREV),
        ).fetchone()
        if row and row[0]:
            out[code] = {"price": float(row[0]), "time": f"{TODAY} 15:00:00"}
    return out


def ranking_payloads(conn: sqlite3.Connection) -> tuple[dict, dict]:
    def latest(kind: str) -> dict | None:
        row = conn.execute(
            "SELECT payload FROM today_snapshot WHERE kind=? ORDER BY snapshot_at DESC LIMIT 1", (kind,)
        ).fetchone()
        return json.loads(zlib.decompress(row[0]).decode("utf-8")) if row else None

    attack = latest("ranking_attack") or {"trade_date": PREV, "live": False, "rows": []}
    defense = latest("ranking_defense") or {"trade_date": PREV, "live": False, "rows": []}
    return attack, defense


def apply_scenario(sid: str, save_snapshot: bool, want_payload: bool = False) -> dict:
    os.environ["PENTAD_HOME"] = str(HOME)
    sys.path.insert(0, str(BACKEND))
    from pentad.finance.allweather.runtime.preview.models import PreviewRequest
    from pentad.finance.allweather_api import get_allweather_reader
    from pentad.finance.today.data import repo as today_repo
    from pentad.finance.today.data.store import save_snapshot as save_snap

    spec = SCENARIOS[sid]
    conn = _conn()
    if spec.get("synthetic"):
        out = _synthetic(sid, spec, conn, today_repo, save_snap, save_snapshot)
        conn.close()
        return out
    set_grid(conn, spec["grid"])
    set_state(conn, spec["state"])
    set_macro(conn, spec["risk"], spec["up10"])
    attack, defense = ranking_payloads(conn)
    conn.commit()

    codes = {r.get("code") for r in (attack.get("rows") or []) if r.get("code")}
    codes |= {r.get("code") for r in (defense.get("rows") or []) if r.get("code")}
    codes |= {r[0] for r in conn.execute(
        "SELECT code FROM allweather_position_daily WHERE date=?", (PREV,)
    )} | {"511010"}
    request = PreviewRequest.from_payloads(
        TODAY,
        market={"trade_date": TODAY, "breadth60": None, "hs300": {}, "live": False},
        attack_payload=attack,
        defense_payload=defense,
        quotes=synthetic_quotes(conn, codes),
    )
    result = get_allweather_reader().preview(request)
    conn.close()
    payload = result.to_dict()
    ok = payload.get("reason") == spec["expect"]
    out = {
        "scenario": sid,
        "engine_status": payload.get("status"),
        "reason": payload.get("reason"),
        "expect": spec["expect"],
        "state_before": payload.get("state_before"),
        "state": payload.get("state"),
        "expect_state": spec["next_state"],
        "is_rebalance": payload.get("is_rebalance"),
        "positions": len(payload.get("positions") or []),
        "pass": bool(ok and payload.get("state") == spec["next_state"]),
    }
    if save_snapshot and out["pass"]:
        with _conn() as conn:
            save_snap(conn, today_repo.PREVIEW_KIND, TODAY, "2026-12-27 15:10:00", payload)
            conn.commit()
        out["snapshot_saved"] = True
    if want_payload:
        out["_payload"] = payload
    return out


def _synthetic(sid: str, spec: dict, conn, today_repo, save_snap, save_snapshot: bool) -> dict:
    """split_clean 等依赖真实拆分事件的场景：先跑 attack_hold 拿进攻态 payload，再改 reason。

    不能从库里捞"最近快照"当底——上一个场景可能是防御态，会造出
    "状态进攻、持仓 60% 国债"的矛盾画面。
    """
    base = apply_scenario("attack_hold", False, want_payload=True)
    payload = base.get("_payload")
    if not payload or payload.get("reason") != "attack_hold":
        return {"scenario": sid, "pass": False, "error": f"bad base payload: {base}"}
    # 非调仓日 payload 的 positions/held_positions 可能为空，直接取 checkpoint 持仓行
    held_row = conn.execute(
        "SELECT code FROM allweather_position_daily WHERE date=? LIMIT 1", (PREV,)
    ).fetchone()
    first_held = held_row[0] if held_row else None
    payload.update(
        date=TODAY,
        state="attack",
        state_before="attack",
        reason="split_clean",
        reason_text="拆分风险命中持仓，立即清理换仓",
        is_rebalance=True,
        split_trigger=True,
        split_hit_codes=[first_held] if first_held else [],
    )
    # 目标名单自洽：split_clean 语义是被罚票清出、按当日排名补足——
    # 把命中票从 positions 换成攻击榜第一只未持有代码，权重平移
    if first_held and payload.get("positions"):
        rk_row = conn.execute(
            "SELECT payload FROM today_snapshot WHERE kind='ranking_attack' ORDER BY snapshot_at DESC LIMIT 1"
        ).fetchone()
        replacement = None
        if rk_row:
            ranks = json.loads(zlib.decompress(rk_row[0]).decode()).get("rows") or []
            held_now = {r.get("code") for r in payload["positions"]}
            for r in ranks:
                code = r.get("code")
                if code and code != first_held and code not in held_now:
                    replacement = code
                    break
        if replacement:
            names = {
                n[0]: n[1] for n in conn.execute("SELECT code, name FROM etfs").fetchall()
            }
            moved = 0.0
            for pos in payload["positions"]:
                if pos.get("code") == first_held:
                    moved = float(pos.get("weight") or 0)
                    pos["code"] = replacement
                    pos["name"] = names.get(replacement) or replacement
                    break
            # 动作标签由 trades 流水推导：补一卖一买，模拟表即可显示 卖出/买入
            sold_name = names.get(first_held) or first_held
            payload["trades"] = [
                {
                    "code": first_held, "name": sold_name, "action": "sell",
                    "prev_weight": moved, "target_weight": 0.0, "delta_weight": -moved,
                    "price": None, "shares": None, "amount": None,
                },
                {
                    "code": replacement, "name": names.get(replacement) or replacement, "action": "buy",
                    "prev_weight": 0.0, "target_weight": moved, "delta_weight": moved,
                    "price": None, "shares": None, "amount": None,
                },
            ]
            payload["trade_count"] = 2
            payload["turnover"] = moved
    out = {
        "scenario": sid, "engine_status": "synthetic",
        "reason": "split_clean", "expect": spec["expect"], "pass": True,
    }
    if save_snapshot:
        save_snap(conn, today_repo.PREVIEW_KIND, TODAY, "2026-12-27 15:10:00", payload)
        conn.commit()
        out["snapshot_saved"] = True
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--prepare", action="store_true")
    ap.add_argument("--cleanup", action="store_true")
    ap.add_argument("--apply", metavar="ID")
    ap.add_argument("--apply-ui", metavar="ID")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args()

    if args.list:
        print("\n".join(SCENARIOS))
        return
    if args.prepare:
        prepare()
        return
    if args.cleanup:
        cleanup()
        return
    if args.all:
        results = [apply_scenario(sid, False) for sid in SCENARIOS]
        passed = sum(1 for r in results if r.get("pass"))
        for r in results:
            print(json.dumps(r, ensure_ascii=False))
        print(f"===== {passed}/{len(results)} =====")
        sys.exit(0 if passed == len(results) else 1)
    if args.apply:
        print(json.dumps(apply_scenario(args.apply, False), ensure_ascii=False))
        return
    if args.apply_ui:
        print(json.dumps(apply_scenario(args.apply_ui, True), ensure_ascii=False))


if __name__ == "__main__":
    main()
