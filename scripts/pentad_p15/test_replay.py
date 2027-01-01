"""全期对照归档的委托与净值指纹，另测前视、预算、交接和权益。"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import ClassVar
from unittest import TestCase

from account import Account, orders
from replay import load, run
from signals import Clock, Signal, allocate

# 上轮独立研究导出的逐笔计划与成交、逐日账户资产（分）
EXPECTED = {
    False: "52dff47d9ed2eb50a173df3e873f3edf6d161362e0de360d81a79270f529b976",
    True: "78a72c8d3d2920bc4dda81c2ded91bda8c95d29470ef747cba61b6ec67dad505",
}


class ReplayTest(TestCase):
    rows: ClassVar[list[dict]]

    @classmethod
    def setUpClass(cls) -> None:
        cls.rows = load()

    def test_entire_archive(self) -> None:
        for retain, expected in EXPECTED.items():
            result = run(self.rows, retain)
            tickets = [[t["date"], t["code"], t["order"], t["fill"]] for t in result.tickets]
            daily = [round(v * 100) for v in result.nav]
            digest = hashlib.sha256(json.dumps([tickets, daily]).encode()).hexdigest()
            self.assertEqual(digest, expected)
            self.assertEqual(len(tickets), len({tuple(t[:2]) for t in tickets}))

    def test_unseen_execution_close(self) -> None:
        short = self.rows[:21]  # 2015-02-02 首次成交
        close = short[-1]
        altered = {k: [999.0, 0, *v[2:]] for k, v in close["features"].items()}
        scenario = short[:-1] + [{**close, "features": altered}]
        original = run(short)
        stressed = run(scenario)
        self.assertTrue(original.account.held)
        self.assertFalse(stressed.account.held)
        self.assertEqual([t["order"] for t in original.tickets], [t["order"] for t in stressed.tickets])

    def test_budget_uses_prior_clock_nav(self) -> None:
        c = Clock()
        c.update(True, 1.0, {})
        c.update(True, 0.8, {"x": 1.0})
        self.assertEqual(c.target, {"x": 1.0})
        c.update(True, 1.0, {"x": 1.0})
        self.assertEqual(c.target, {"x": 0.25})

    def test_no_churn_only_if_supported(self) -> None:
        goal = {"a": 0.2}
        signal = Signal(goal, Counter(), {"a", "b"}, False)
        row = {"features": {"a": [1, 300, 500], "b": [1, 300, 201]}, "similar": {"a": [["b", 0.91]]}}
        self.assertEqual(allocate(goal, signal, row, {"b"}, {"gone": "b"}, 1000, True), {"b": goal})
        self.assertEqual(allocate(goal, signal, row, {"b"}, {"gone": "b"}, 1100, True), {"a": goal})
        signal.attack.remove("b")
        self.assertEqual(allocate(goal, signal, row, {"b"}, {"gone": "b"}, 1000, True), {"a": goal})

    def test_coalesced(self) -> None:
        goal = {"a": 0.1, "b": 0.2}
        sig = Signal(goal, Counter(), set(goal), False)
        self.assertEqual(
            allocate(goal, sig, {"features": {}, "similar": {}}, {"b"}, {"a": "b"}, 1000, True), {"b": goal}
        )

    def test_no_phantom_cash_or_slots(self) -> None:
        book = Account(104.0)
        self.assertEqual(book.fill("a", 100, 1.0, 0.0), 0)
        book.cash = 10000
        for k in "abcde":
            self.assertEqual(book.fill(k, 200, 1.0, 0.0), 200)
        book.fill("a", -100, 1.0, 0.0)
        self.assertEqual(book.fill("f", 100, 1.0, 0.0), 0)
        self.assertEqual(orders(book, {}, {"a": 1.0}, {}), [("a", -100)])
        with self.assertRaises(ValueError):
            book.fill("a", -200, 1.0, 0.0)

    def test_dividend_not_spendable_until_close(self) -> None:
        book = Account(0.0, {"abc": 100}, {"abc": 3.0}, {("prev", "abc"): 100})
        row = {"date": "ex", "dividends": [["abc", 0.3, 1, "prev"]], "splits": {"abc": 3}, "features": {"abc": [0.9]}}
        book.opening(row)
        self.assertAlmostEqual(book.value(), 300.0)
        self.assertEqual(book.cash, 0.0)
        book.close(1, row)
        self.assertEqual(book.cash, 30.0)
