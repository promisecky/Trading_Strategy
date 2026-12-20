"""实测份额的先到后改、缺口、异常日期与只读预检。"""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from hashlib import sha256
from pathlib import Path

import pytest

from base.store.share_observation import needs_observation
from portfolio.analysis.focus.domestic.observations import TRACKED, decode, endpoint, versions

DAY = "2026-12-18"
SEEN = "2026-12-19T15:45:07+08:00"
LATER = "2026-12-21T15:45:07+08:00"


def _sample(codes: tuple[str, ...] = TRACKED, value: str = "12000", seen: str = SEEN) -> tuple[dict, bytes]:
    rows = [{"SEC_CODE": c, "STAT_DATE": DAY, "TOT_VOL": value} for c in codes]
    raw = json.dumps({"result": rows}).encode()
    return {"requested": DAY, "source": endpoint(DAY), "seen": seen, "sha256": sha256(raw).hexdigest()}, raw


def test_revision_only_applies_when_observed() -> None:
    first = decode(*_sample())
    revision = decode(*_sample(value="13400", seen=LATER))
    data = [revision, first, first]
    assert not versions(data, DAY + "T15:00:00+08:00")["complete"]
    assert versions(data, "2026-12-19T07:45:07+00:00")["complete"][DAY][TRACKED[0]] == "1.2"
    current = versions(data, LATER)
    assert current["complete"][DAY][TRACKED[1]] == "1.34"
    assert len(current["versions"][DAY][TRACKED[1]]) == 2
    with pytest.raises(ValueError):
        versions([first, decode(*_sample(value="5"))], LATER)


def test_incomplete_or_corrupt_observation() -> None:
    half = decode(*_sample(TRACKED[:1]))
    assert not versions([half], SEEN)["complete"]
    meta, raw = _sample()
    with pytest.raises(ValueError):
        decode(meta, raw + b" ")
    with pytest.raises(ValueError):
        decode(*_sample(TRACKED * 2))
    with pytest.raises(ValueError):
        decode(*_sample(value="NaN"))
    with pytest.raises(ValueError):
        decode(dict(meta, seen="2026-12-18T12:00:00"), raw)
    with pytest.raises(ValueError):
        decode(dict(meta, requested="2026-12-17", source=endpoint("2026-12-17")), raw)


def test_calendar_missing_shares_and_no_overwrite(tmp_path: Path) -> None:
    db = tmp_path / "shares.db"
    with closing(sqlite3.connect(db)) as c, c:
        c.executescript(
            "CREATE TABLE trade_calendar(date TEXT);CREATE TABLE etf_daily(date TEXT,code TEXT,shares_yi REAL);"
        )
        c.execute("INSERT INTO trade_calendar VALUES (?)", (DAY,))
        c.execute("INSERT INTO etf_daily VALUES (?,?,?)", (DAY, TRACKED[0], 1.2))
    assert needs_observation(db, DAY, TRACKED)
    with closing(sqlite3.connect(db)) as c, c:
        c.execute("INSERT INTO etf_daily VALUES (?,?,?)", (DAY, TRACKED[1], 1.3))
    assert not needs_observation(db, DAY, TRACKED)
    with pytest.raises(ValueError):
        needs_observation(db, "2026-12-19", TRACKED)
