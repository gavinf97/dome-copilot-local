from datetime import UTC, datetime

import pytest

from dome_copilot.core.config_file import MODELS
from dome_copilot.core.cost import Ledger, estimate_tokens, rate_for
from dome_copilot.core.errors import RunError
from dome_copilot.providers import MODEL_ID

OFF = datetime(2026, 11, 30, 15, 0, tzinfo=UTC)  # a Monday
PEAK = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)


@pytest.mark.parametrize(
    ("when", "price"),
    [
        (OFF, 0.15),
        (PEAK, 0.3),
        (datetime(2026, 11, 30, 1, 0, tzinfo=UTC), 0.3),
        (datetime(2026, 11, 30, 3, 59, tzinfo=UTC), 0.3),
        (datetime(2026, 11, 30, 4, 0, tzinfo=UTC), 0.15),
        (datetime(2026, 11, 30, 5, 49, tzinfo=UTC), 0.15),
        (datetime(2026, 11, 30, 5, 51, tzinfo=UTC), 0.3),
        (datetime(2026, 11, 30, 10, 0, tzinfo=UTC), 0.15),
        (datetime(2026, 11, 28, 7, 0, tzinfo=UTC), 0.15),
    ],
)
def test_price_follows_the_hours(when, price):
    assert rate_for("deepseek-flash", when).input_miss == price


def test_an_unknown_model_has_no_price():
    assert rate_for("something", OFF) is None


def test_the_worst_cost_of_calls_in_flight_never_passes_the_limit():
    ledger = Ledger("deepseek-flash", 0.02, True, lambda: OFF)
    tokens, held = ledger.hold(10_000, 12_000, 1_000)
    assert tokens == 12_000
    assert held == pytest.approx(0.0087)
    second, more = ledger.hold(10_000, 12_000, 1_000)
    assert held + more <= 0.02
    assert second == 12_000
    with pytest.raises(RunError) as caught:
        ledger.hold(10_000, 12_000, 4_000)
    assert caught.value.code == "cost_cap"
    assert ledger.waiting
    ledger.settle(held, 9_000, 1_000, 500)
    ledger.settle(more, 1_000, 9_000, 500)
    assert not ledger.waiting
    assert ledger.cost_usd == pytest.approx(0.00213)
    ledger.hold(10_000, 12_000, 4_000)


def test_the_output_limit_is_lowered_to_fit():
    ledger = Ledger("deepseek-flash", 0.006, True, lambda: OFF)
    tokens, held = ledger.hold(10_000, 12_000, 4_000)
    assert 4_000 <= tokens < 12_000
    assert held <= 0.006


def test_a_lost_call_counts_in_full():
    ledger = Ledger("deepseek-flash", 1, True, lambda: OFF)
    _, held = ledger.hold(10_000, 1_000, 100)
    ledger.lost(held)
    assert ledger.cost_usd == pytest.approx(held, abs=1e-6)


def test_an_own_key_has_no_cost():
    ledger = Ledger("gpt-6-luna", 0, False)
    assert ledger.hold(10**6, 100, 1) == (100, 0.0)
    ledger.settle(0.0, 5, 5, 5)
    assert ledger.cost_usd is None
    assert ledger.input_tokens == 10


def test_estimates_are_cautious():
    assert estimate_tokens("word " * 1000) > 1250
    assert estimate_tokens("\u6f22" * 1000) >= 1000


def test_model_list():
    # No model is the default here: the person chooses one.
    assert "default" not in MODELS
    assert "ownKey" not in MODELS
    assert MODELS["checkedOn"]
    assert all(MODEL_ID.fullmatch(name) for name in MODELS["prices"])


@pytest.mark.parametrize(
    "bad",
    ["", "-x", "a b", "a//b", "../x", "a..b", "/a", "a/", "a\n", "x" * 201, "a;b", "\u00e9", "a."],
)
def test_unsafe_model_ids(bad):
    assert not MODEL_ID.fullmatch(bad)


@pytest.mark.parametrize(
    "good", ["a", "org/model-1", "@cf/meta/llama-3.1-8b", "a+b:latest", "x" * 200]
)
def test_model_ids(good):
    assert MODEL_ID.fullmatch(good)
