"""冻结版本 ETF-D30-v1。入场预算按单标的计算，组合风险另行观测。"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from selection import BASE, COMMON, Candidates, truncate
from signals import CODES
from study import experiment

WINNER = "daily-30"
VERSION = "ETF-D30-v1"
SNAPSHOT_SHA = "1574482989caec83304192ec247b4a1219f10fe504b53d7e8e746e754c06cd67"


def load_snapshot(path: Path, expected: str) -> dict:
    payload = path.read_bytes()
    if hashlib.sha256(payload).hexdigest() != expected:
        raise ValueError("快照 SHA-256 不匹配")
    return json.loads(gzip.decompress(payload))


def save(result: dict, output: Path, snapshot: Path) -> None:
    if output.resolve() == snapshot.resolve() or (output.exists() and output.samefile(snapshot)):
        raise ValueError("禁止覆盖输入")
    output.write_text(json.dumps(result, ensure_ascii=False, allow_nan=False), encoding="utf8")


def simulate(data: dict, end_date: str) -> dict:
    """从既定共同起点独立运行。单独导出最后一个收盘待处理的指令，不填写未来成交价格。"""
    packet = truncate(data, end_date)
    source = Candidates(packet)
    account = experiment(packet, source, WINNER, CODES, COMMON, end_date, BASE)
    pending = []
    for c in CODES:
        held = account["by_code"][c]["units"] > 0
        for order in source.generate(c, WINNER):
            if order["date"] == end_date and order["action"] == ("SELL" if held else "BUY"):
                pending.append(
                    {
                        "code": c,
                        "signal": end_date,
                        "action": order["action"],
                        "entry_fraction": order["weight"] if not held else None,
                        "reason": order["reason"],
                    }
                )
    return {"version": VERSION, "model": WINNER, "as_of": end_date, "pending": pending, "account": account}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--sha256", default=SNAPSHOT_SHA)
    parser.add_argument("--end-date", help="指定截止交易日，默认快照末日")
    args = parser.parse_args()
    data = load_snapshot(args.snapshot, args.sha256)
    result = simulate(data, args.end_date or data["market"][-1]["date"])
    result["sha256"] = args.sha256
    save(result, args.output, args.snapshot)
    print(VERSION, result["as_of"], {k: result["account"][k] for k in ("total", "cagr", "mdd", "sharpe")})


if __name__ == "__main__":
    main()
