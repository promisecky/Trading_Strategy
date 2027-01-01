"""冻结的 Pentad P15 离线账户。调仓日按前日信号生成委托，实际成交才改变现金和持仓。"""

from __future__ import annotations

import csv
import gzip
import hashlib
import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from account import SLIP, Account, fee, marks, orders
from signals import Signal, allocate, choose, combine

SHA = "fcd8f7296ca0bfe962f593aa4cd11c9c741c956af5e6f52fe1ae215650d3b200"
CAPITAL = 1_000_000.0
YEAR = 365.25


def load() -> list[dict]:
    raw = Path(__file__).with_name("signals.json.gz").read_bytes()
    if hashlib.sha256(raw).hexdigest() != SHA:
        raise ValueError("P15 snapshot mismatch")
    return json.loads(gzip.decompress(raw))


@dataclass
class State:
    account: Account
    entries: dict[str, int] = field(default_factory=dict)
    shares: dict[str, dict[str, float]] = field(default_factory=dict)
    tickets: list[dict] = field(default_factory=list)
    nav: list[float] = field(default_factory=list)

    def plan(self, rows: list[dict], i: int, signal: Signal, retain: bool) -> tuple[dict, dict, list]:
        b = self.account
        exposure: dict[str, float] = {}
        pm = marks(rows, i, set(signal.target) | set(b.held))
        for y, q in b.held.items():
            for k, w in self.shares[y].items():
                exposure[k] = exposure.get(k, 0.0) + q * w * b.last[y]
                if y in pm:
                    pm[k] = q * w * pm[y]
                else:
                    pm.pop(k, None)
        g = choose(rows, i, signal, self.entries, dict(exposure), b.value(), pm)
        frozen = {k: y for y, parts in self.shares.items() for k in parts}
        links = allocate(g, signal, rows[i - 1], set(b.held), frozen, b.value(), retain)
        weights = {y: sum(parts.values()) for y, parts in links.items()}
        prices = marks(rows, i, set(weights) | set(b.held))
        return links, prices, orders(b, weights, prices, rows[i - 1]["features"])

    def settle(self, i: int, links: dict) -> None:
        # 未卖完的实仓继续占名额。共用原券时只更新目标风险的归属比例。
        for y in self.account.held:
            if y in links:
                total = sum(links[y].values())
                self.shares[y] = {k: v / total for k, v in links[y].items()}
        self.shares = {y: self.shares[y] for y in self.account.held}
        active = [k for parts in self.shares.values() for k in parts]
        if len(set(active)) != len(active):
            raise ValueError("duplicated exposure")
        self.entries = {k: self.entries.get(k, i) for k in active}

    def transact(self, row: dict, plan: list, prices: dict, links: dict, slip: float) -> None:
        for k, q in plan:
            px, limit = row["features"][k][:2]
            clipped = max(-limit, min(limit, q))
            fill = self.account.fill(k, clipped, px, slip)
            self.tickets.append(
                {
                    "date": row["date"],
                    "code": k,
                    "order": q,
                    "ref": prices[k],
                    "fill": fill,
                    "close": px,
                    "fee": fee(abs(fill) * px),
                    "impact": abs(fill) * px * slip,
                    "cash": self.account.cash,
                    "targets": json.dumps(links.get(k, {}), sort_keys=True),
                }
            )


def run(rows: list[dict], retain: bool = True, slip: float = SLIP) -> State:
    signals = combine(rows)
    s = State(Account(CAPITAL))
    for i, row in enumerate(rows):
        s.account.opening(row)
        signal = signals[i - 1] if i else None
        if signal is not None:
            links, prices, plan = s.plan(rows, i, signal, retain)
            s.transact(row, plan, prices, links, slip)
            s.settle(i, links)
        s.nav.append(s.account.close(i, row))
    return s


def summarize(rows: list[dict], state: State) -> dict:
    years = (date.fromisoformat(rows[-1]["date"]) - date.fromisoformat(rows[0]["date"])).days / YEAR
    peak = CAPITAL
    dd = 0.0
    for v in state.nav:
        peak = max(peak, v)
        dd = min(dd, v / peak - 1)
    return {
        "ending": round(state.nav[-1], 2),
        "cagr": round(100 * ((state.nav[-1] / CAPITAL) ** (1 / years) - 1), 3),
        "drawdown": round(100 * dd, 3),
        "order_days": len({t["date"] for t in state.tickets}),
        "orders": len(state.tickets),
        "fills": sum(bool(t["fill"]) for t in state.tickets),
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="输出到新目录，不覆盖旧结果")
    args = parser.parse_args()
    rows = load()
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
    for name in ("P14", "P15"):
        s = run(rows, retain=name == "P15")
        print(name, summarize(rows, s))
        if args.output:
            daily = [{"date": r["date"], "assets": v} for r, v in zip(rows, s.nav)]
            for suffix, records in (("nav", daily), ("orders", s.tickets)):
                with (args.output / f"{name}-{suffix}.csv").open("w", encoding="utf-8-sig", newline="") as fp:
                    writer = csv.DictWriter(fp, fieldnames=list(records[0]))
                    writer.writeheader()
                    writer.writerows(records)


if __name__ == "__main__":
    main()
