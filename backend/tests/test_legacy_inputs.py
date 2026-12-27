"""旧行情接口、价格口径与止损冷却的回归约束。"""

from unittest.mock import Mock, patch

import pytest

from base.config import AKSHARE_TIMEOUT
from base.fetch import shares
from value.engine import buy_signals
from value.execution import _next_cooldown


def test_lof_snapshot_converts_amount_and_caches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shares, "_SSE_LOF_CACHE", {})
    response = Mock()
    response.json.return_value = {"result": [{"FUND_CODE": "501001", "INTERNAL_VOL": "12,500"}]}
    with patch("requests.get", return_value=response) as get:
        assert shares.fetch_shares_sse_lof() == {"501001": 1.25}
        assert shares.fetch_shares_sse_lof() == {"501001": 1.25}
    get.assert_called_once()
    assert get.call_args.kwargs["timeout"] == AKSHARE_TIMEOUT


def test_repeated_stop_cooldown_is_opt_in_and_per_symbol() -> None:
    stops: dict[str, int] = {}
    assert [_next_cooldown("A", 40, (), stops) for _ in range(3)] == [40] * 3
    assert not stops
    assert [_next_cooldown(c, 40, (120, 250), stops) for c in "AABAA"] == [40, 120, 40, 250, 250]
    assert _next_cooldown("A", 40, (120, 250), {}) == 40


@pytest.mark.parametrize("bias", [0.85, 0.89])
def test_identical_signal_tie_breaks_are_independent_of_input_order(bias: float) -> None:
    quotes = [{"code": code, "bias": bias, "close": 11, "prev_close": 10, "z": -3.0} for code in ["C", "B", "A"]]
    for pool in (quotes, list(reversed(quotes))):
        assert [r["code"] for r in buy_signals(pool, free_slots=1, cooldown_codes=set())] == ["A"]
