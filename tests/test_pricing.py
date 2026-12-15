import pytest

from pitwall.pricing import estimate_nusd


def test_cached_tokens_are_a_subset_of_input():
    # $0.00025 uncached + $0.00010 cached + $0.001 output.
    assert estimate_nusd("gpt-5", "2025-08-07", "response", 1000, 800, 100) == 1_350_000
    assert estimate_nusd("gpt-5-mini", "2025-08-07", "counter", 1, 1, 0) == 25


@pytest.mark.parametrize("day, expected", [
    ("2026-08-20", 35_500), ("2026-08-21", 24_400),
    ("2026-11-29", 24_400), ("2026-11-30", 35_500),
])
def test_promotion_uses_measurement_day(day, expected):
    assert estimate_nusd("gpt-5.6-sol", day, "response", 2, 1, 1) == expected


def test_full_request_tier_and_ambiguous_counters():
    def cost(inputs, method="response"):
        return estimate_nusd("gpt-6.2-sol", "2026-12-10", method, inputs, 272000, 1)

    assert cost(272000) == 27_210_000
    assert cost(272001) == 54_419_000
    assert cost(272001, "counter") is None


@pytest.mark.parametrize("model, day", [
    ("unknown", "2026-12-10"), ("gpt-5", None), ("gpt-6.3-astra", "2026-12-10"),
])
def test_no_rate_does_not_mean_free(model, day):
    assert estimate_nusd(model, day, "response", 100, 0, 1) is None
