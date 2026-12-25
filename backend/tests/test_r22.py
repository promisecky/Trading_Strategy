"""冻结研究对账、分仓回单及无页面巡检回归。"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi import Response

from base.scheduler import portfolio_update
from portfolio.v10 import api, peers, service
from portfolio.v10.analysis.follow import Receipt, follow
from portfolio.v10.analysis.inputs import CHINA, window
from portfolio.v10.analysis.model import FIRST, TERMS, Replay, replay
from portfolio.v10.analysis.planning import plan
from portfolio.v10.analysis.report import report

# 离线第22轮独立账本，覆盖129笔成交、委托、未成交和2397个交易日净值
EXPECTED = "792c5a83dd7101daa933f66d17a7053e596355e3592be6377685163d977b74fc"
CASH = TERMS.initial


@pytest.fixture(scope="module")
def leader() -> Replay:
    return service._leader(replay(service._seed()))


def test_research_account(leader: Replay) -> None:
    b = leader.book
    seq = [b[k] for k in ("trades", "attempts", "missed", "nav")]
    assert hashlib.sha256(json.dumps(seq, sort_keys=True).encode()).hexdigest() == EXPECTED
    v = report(leader)
    assert v["version"] == "R22" and v["summary"]["cagr"] == pytest.approx(16.89746479925589)
    assert all(t["reason"] and t["details"] for t in v["orders"])
    assert len(v["names"]) == 5
    assert all(t["code"].rstrip("+") in {"512100", "588000", "518880"} for t in v["orders"])


def test_no_virtual_holdings(leader: Replay) -> None:
    b = follow(leader, "2020-11-16", CASH)[0].book
    assert not b["ledger"][0]["units"]
    assert all(t["date"] > "2021-12-07" for t in b["trades"] if t["code"].startswith("512100"))
    alone = follow(leader, "2025-04-09", CASH)[0]
    assert not any(t["code"].endswith("+") and t["date"] < "2025-05-01" for t in alone.book["trades"])
    assert follow(leader, FIRST, CASH)[0].book == leader.book


def test_real_receipts(leader: Replay) -> None:
    start = "2025-04-07"
    account, due = follow(leader, start, CASH, [])
    assert account.book["dates"] == [start] and len(due) == 2
    denied = [
        Receipt(t["date"], t["code"], t["side"], t["origin"], t["ordered"], 0, Decimal(0), Decimal(0)) for t in due
    ]
    _, pending = follow(leader, start, CASH, denied)
    assert all(not t["code"].endswith("+") for t in pending)
    with pytest.raises(ValueError):
        follow(leader, start, CASH, denied[:1])
    assert len(follow(leader, start, CASH, [])[1]) == 2


def test_new_plan(leader: Replay, monkeypatch: pytest.MonkeyPatch) -> None:
    days = service._seed()["calendar"]
    clock = window(days, datetime(2026, 12, 15, 18, tzinfo=CHINA))
    monkeypatch.setattr(
        service, "current", lambda flag: (leader, {**report(leader), "observed": "2026-12-15T18:00:00+08:00"}, clock)
    )
    page = api.overview(Response(), True)
    assert page["version"] == "R22"
    assert len(page["plan"]["rows"]) == 5
    req = api.Tracking(
        start_date="2025-04-07", asof="2026-12-15", mode="confirmed", budget=CASH, receipts=[], leader=True
    )
    result = api.tracking(req, Response())
    assert result["plan"]["blocked"] and not result["plan"]["rows"] and result["awaiting"]
    assert not plan(leader, dict(clock, expected="2026-12-16"))["rows"]


def test_mutex_and_revision() -> None:
    with service.WRITER, pytest.raises(ValueError, match="更新中"):
        service.refresh()
    with pytest.raises(ValueError, match="历史账本"):
        service._unchanged({"ledger": [1]}, {"ledger": [2]})


def test_auto(monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(CHINA).date().isoformat()
    fetch = Mock(return_value={"message": "成功"})
    monkeypatch.setattr(portfolio_update, "STATUS", {})
    monkeypatch.setattr(service, "refresh", fetch)
    monkeypatch.setattr(service, "_context", lambda: ([], {}, {}))
    portfolio_update.scheduled()
    fetch.assert_not_called()
    monkeypatch.setattr(service, "_context", lambda: ([now], {}, {}))
    portfolio_update.scheduled()
    fetch.assert_called_once()
    fetch.side_effect = ValueError("缺少份额")
    with pytest.raises(ValueError):
        portfolio_update.scheduled()
    assert portfolio_update.STATUS["failed"]


def test_peer_integrity(tmp_path: Path) -> None:
    folder = tmp_path / "peers"
    folder.mkdir()
    (folder / "2026-12-25_bad.json").write_text("{}", encoding="utf8")
    with pytest.raises(ValueError, match="增量校验失败"):
        peers.history(tmp_path, ["2026-12-24", "2026-12-25"])
