"""旧行情接口、价格口径与止损冷却的回归约束。"""

from unittest.mock import Mock, patch

import pytest

from base.config import AKSHARE_TIMEOUT
from base.fetch import shares
from mabuy import fetch, quotes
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


@pytest.mark.parametrize("payload", [None, [], {"data": []}, {"data": "error"}])
def test_index_rejects_bad_envelope(payload: object) -> None:
    with patch.object(fetch, "_get_json", return_value=payload):
        bars, warnings = fetch.fetch_csindex("H00151", "2024-01-01", "2024-01-03")
    assert not bars and warnings


@pytest.mark.parametrize(
    ("requested", "returned"), [("bfq", "qfqday"), ("qfq", "day"), ("bfq", "day"), ("qfq", "qfqday")]
)
def test_tencent_never_interchanges_raw_and_adjusted(requested: str, returned: str) -> None:
    day = "2024-01-02"
    payload = {"code": 0, "data": {"sh510720": {returned: [[day, "1", "2", "3", "1", "200"]]}}}
    with patch.object(quotes, "_get_json", return_value=payload), patch.object(quotes.time, "sleep"):
        bars = quotes.fetch_tencent("sh510720", requested, "2024-01-01", "2024-01-03")
    if (requested == "bfq") == (returned == "day"):
        assert len(bars) == 1 and bars[0]["close"] == 2
    else:
        assert not bars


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
