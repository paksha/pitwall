"""Offline estimates at standard OpenAI text API rates. See README for sources."""

from typing import NamedTuple


class Rates(NamedTuple):
    since: str  # inclusive UTC day
    uncached: int  # nanodollars per token, e.g. $1.25 per million = 1250
    cached: int
    output: int
    long_context: bool = False


# Newest first within a model. Never substitute a different model for an alias.
# https://developers.openai.com/api/docs/models/<model>
# https://developers.openai.com/api/docs/changelog
CATALOG = {
    "gpt-5": (Rates("2025-08-07", 1250, 125, 10000),),
    "gpt-5-mini": (Rates("2025-08-07", 250, 25, 2000),),
    "gpt-5-codex": (Rates("2025-09-23", 1250, 125, 10000),),
    "gpt-5.1-codex": (Rates("2025-11-13", 1250, 125, 10000),),
    "gpt-5.1-codex-mini": (Rates("2025-11-13", 250, 25, 2000),),
    "gpt-5.1-codex-max": (Rates("2025-12-04", 1250, 125, 10000),),
    "gpt-5.2-codex": (Rates("2026-01-14", 1750, 175, 14000),),
    "gpt-5.3-codex": (Rates("2026-02-24", 1750, 175, 14000),),
    "gpt-5.4": (Rates("2026-03-05", 2500, 250, 15000, True),),
    "gpt-5.5": (Rates("2026-04-24", 5000, 500, 30000, True),),
    "gpt-5.6-sol": (
        Rates("2026-11-30", 5000, 500, 30000, True),
        Rates("2026-08-21", 4000, 400, 20000, True),
        Rates("2026-07-09", 5000, 500, 30000, True),
    ),
    "gpt-5.6-terra": (Rates("2026-07-09", 2000, 200, 12000, True),),
    "gpt-5.6-luna": (Rates("2026-07-09", 200, 20, 1200, True),),
    "gpt-6-astra": (Rates("2026-09-03", 10000, 1000, 50000, True),),
    "gpt-6-sol": (Rates("2026-09-22", 2000, 200, 10000, True),),
    "gpt-6-luna": (Rates("2026-09-22", 100, 10, 500, True),),
    "gpt-6.1-sol": (Rates("2026-09-29", 2000, 100, 10000, True),),
    "gpt-6.1-terra": (Rates("2026-10-26", 1000, 50, 5000, True),),
    "gpt-6.2-sol": (Rates("2026-11-17", 2000, 100, 10000, True),),
    "gpt-6.2-astra": (Rates("2026-11-17", 8000, 400, 40000, True),),
    "gpt-6.3-astra": (Rates("2026-12-11", 8000, 400, 40000, True),),
}


def estimate_nusd(model: str | None, day: str | None, method: str,
                  inputs: int, cached: int, output: int) -> int | None:
    """Price one reconciled measurement before grouping or rounding."""
    if not day or not model:
        return None
    rates = next((r for r in CATALOG.get(model, ()) if r.since <= day), None)
    if not rates:
        return None
    prompt = (inputs - cached) * rates.uncached + cached * rates.cached
    completion = output * rates.output
    if rates.long_context and inputs > 272_000:
        # A counter delta may span multiple requests with different tiers.
        if method != "response":
            return None
        return 2 * prompt + 3 * completion // 2
    return prompt + completion
