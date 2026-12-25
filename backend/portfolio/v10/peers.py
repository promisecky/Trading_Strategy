"""R22 观测基金独立增量。沪深300与中证500只用于评分，缺失不能当成中性值。"""

from __future__ import annotations

import gzip
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from base.fetch import v10
from portfolio.v10.analysis.inputs import _bar
from portfolio.v10.analysis.quality import PEERS

DIGEST = "9fe8d7f546901438ec57951e3a2d5fc6c3958ef3074ee26490962f5c4054e5e7"
LAST = "2026-12-24"


@lru_cache(maxsize=1)
def _base() -> dict:
    data = (Path(__file__).parent / "data" / "peers.json.gz").read_bytes()
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise ValueError("宽基观察行情摘要不符")
    return json.loads(gzip.decompress(data))


def history(root: Path, dates: list[str], extra: list[dict] | None = None) -> dict:
    end = dates[-1]
    data = {c: [v for v in a if v["date"] <= end] for c, a in _base().items()}
    for file in sorted((root / "peers").glob("*.json")):
        if file.name[:10] > end:
            continue
        payload = file.read_bytes()
        if hashlib.sha256(payload).hexdigest() != file.stem.split("_")[-1]:
            raise ValueError("宽基观察增量校验失败")
        row = json.loads(payload)
        for c in PEERS:
            data[c].append(_bar(data[c][-1], c, row))
    for incoming in extra or []:
        for c in PEERS:
            data[c].append(_bar(data[c][-1], c, incoming))
    for c in PEERS:
        if [b["date"] for b in data[c] if b["date"] >= dates[0]] != dates:
            raise ValueError(f"{c} 观察日历不完整，需补齐后再计算")
    return data


def collect(root: Path, dates: list[str], batch: int) -> list[dict]:
    present = {p.name[:10] for p in (root / "peers").glob("*.json")}
    need = [d for d in dates if d > LAST and d not in present][:batch]
    if not need:
        return []
    pos = dates.index(need[0])
    prev = dates[pos - 1]
    data = history(root, dates[:pos])
    prices = {}
    actions = {}
    for c in PEERS:
        prices[c] = v10.quotes(c, prev, need[-1])
        payout = v10.actions(c)
        if not prices[c] or payout is None:
            raise ValueError(f"{c} 观察行情或分红缺失")
        actions[c] = payout
        anchor = data[c][-1]
        check = _bar(
            data[c][-2],
            c,
            {
                "previous": data[c][-2]["date"],
                "date": prev,
                "quotes": {c: prices[c][prev]},
                "events": {c: actions[c].get(prev)},
            },
        )
        if any(check.get(k) != anchor.get(k) for k in ("open", "close", "high", "low", "volume", "dps", "pay_date")):
            raise ValueError(f"{c} 前收或分红发生修订")
    rows = []
    for d in need:
        row = {
            "date": d,
            "previous": prev,
            "quotes": {c: prices[c][d] for c in PEERS},
            "events": {c: actions[c].get(d) for c in PEERS},
        }
        for c in PEERS:
            data[c].append(_bar(data[c][-1], c, row))
        rows.append(row)
        prev = d
    return rows


def publish(root: Path, rows: list[dict]) -> None:
    if not rows:
        return
    root.mkdir(parents=True, exist_ok=True)
    for row in rows:
        data = json.dumps(row, sort_keys=True, allow_nan=False).encode()
        name = f"{row['date']}_{hashlib.sha256(data).hexdigest()}.json"
        tmp = root / (name + ".part")
        tmp.write_bytes(data)
        tmp.replace(root / name)
