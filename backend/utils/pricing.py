"""
Pricing utility for LLM token cost calculation, run charges and estimates.

Rates are static and keyed by the canonical model ID the app actually calls
(see utils.llm.resolve_model_name). The app calls the Gemini *Developer* API
(google_api_key), so rates come from https://ai.google.dev/gemini-api/docs/pricing
(Standard / paid tier, text). Thinking tokens are billed at the output rate.

Input tokens served from a prompt cache are billed at the cached input rate,
so callers pass the cached count alongside the input count. An explicit cache
is also billed for storage, per token per hour it exists (see
utils.llm.create_prompt_cache); callers pass that as token-seconds.
"""

import logging
from typing import Dict, Tuple

from utils.llm import resolve_model_name

logger = logging.getLogger(__name__)

# Static pricing table (USD per 1M tokens), keyed by canonical API model ID.
# Verified against ai.google.dev/gemini-api/docs/pricing on 2026-11-08.
# Since 2026-12-01 Google routes gemini-2.5-flash requests to
# gemini-3.5-flash-lite and bills them at its rates, which are the same
# ($0.30 in / $2.50 out / $0.03 cached input / $1.00 per 1M tokens per hour
# of cache storage; checked 2026-12-15).
MODEL_PRICING: Dict[str, Dict[str, float]] = {
    "gemini-2.5-flash": {
        "input_per_million": 0.30,
        "output_per_million": 2.50,
        "cached_input_per_million": 0.03,
        "cache_storage_per_million_hour": 1.00,
    },
    # Future models — set correct rates when adding support:
    # "gpt-4o":            {"input_per_million": 2.50, "output_per_million": 10.00},
    # "claude-sonnet-...": {"input_per_million": 3.00, "output_per_million": 15.00},
}

# ---------------------------------------------------------------------------
# Billing policy
# ---------------------------------------------------------------------------
CREDITS_PER_USD = 100          # $1 = 100 credits (display unit)
RUN_FEE_USD = 0.05             # flat server fee added to every simulation run
MIN_BALANCE_USD = 1.00         # a user needs at least this much to start a run
FREE_GRANT_USD = 5.00          # free credits granted to every user

# Run-cost estimate, fitted against 128 completed runs in the `tokens` table
# (re-priced at gemini-2.5-flash rates):
#     cost ≈ EST_PER_SAMPLE_STEP * samples * steps + EST_PER_SAMPLE * samples
# Median relative error ~14%, p90 ~80% (thinking-token usage varies a lot),
# hence the wide low/high band.
EST_PER_SAMPLE_STEP = 0.0007
EST_PER_SAMPLE = 0.0004
EST_LOW_FACTOR = 0.6
EST_HIGH_FACTOR = 2.0


def _rates_for(model_name: str) -> Tuple[float, float, float]:
    """Return (input_rate, output_rate, cached_input_rate) in USD per token."""
    canonical = resolve_model_name(model_name)
    rates = MODEL_PRICING.get(canonical)
    if rates is None:
        # Never under-bill an unknown model: use the most expensive known rate.
        rates = max(
            MODEL_PRICING.values(),
            key=lambda r: r["input_per_million"] + r["output_per_million"],
        )
        logger.warning(
            "Model %r (resolved %r) not in MODEL_PRICING; billing at highest known rate",
            model_name,
            canonical,
        )
    input_rate = rates["input_per_million"] / 1_000_000
    output_rate = rates["output_per_million"] / 1_000_000
    # A model with no published cached rate is billed as if nothing was cached.
    cached_rate = rates.get("cached_input_per_million", rates["input_per_million"]) / 1_000_000
    return input_rate, output_rate, cached_rate


def _storage_rate_for(model_name: str) -> float:
    """Explicit-cache storage rate in USD per token-second (0 if unpublished)."""
    rates = MODEL_PRICING.get(resolve_model_name(model_name)) or {}
    per_million_hour = rates.get("cache_storage_per_million_hour")
    if per_million_hour is None:
        # Unknown model: bill at the highest known storage rate, like _rates_for.
        per_million_hour = max(
            (r.get("cache_storage_per_million_hour", 0.0) for r in MODEL_PRICING.values()),
            default=0.0,
        )
    return per_million_hour / 1_000_000 / 3600


def compute_cost_for_model(
    model_name: str,
    input_tokens: int,
    output_tokens: int,
    cached_input_tokens: int = 0,
    cache_storage_token_seconds: float = 0.0,
) -> float:
    """
    Total token cost in USD for a given model.

    ``cached_input_tokens`` is the part of ``input_tokens`` served from the
    prompt cache; it is billed at the cached rate and the rest at the full rate.
    ``cache_storage_token_seconds`` is explicit-cache storage (tokens stored x
    seconds stored), billed at the model's storage rate.
    """
    input_rate, output_rate, cached_rate = _rates_for(model_name)
    input_tokens = input_tokens or 0
    cached = min(max(cached_input_tokens or 0, 0), input_tokens)
    storage = max(cache_storage_token_seconds or 0.0, 0.0)
    return (
        (input_tokens - cached) * input_rate
        + cached * cached_rate
        + (output_tokens or 0) * output_rate
        + (storage * _storage_rate_for(model_name) if storage else 0.0)
    )


def compute_cost(
    input_tokens: int,
    output_tokens: int,
    model_name: str = "",
    cached_input_tokens: int = 0,
) -> float:
    """Token cost in USD (defaults to the app's default model)."""
    return compute_cost_for_model(model_name, input_tokens, output_tokens, cached_input_tokens)


def compute_prompt_and_eval_cost(
    prompt_input: int,
    prompt_output: int,
    eval_input: int,
    eval_output: int,
    model_name: str = "",
    prompt_cached: int = 0,
    eval_cached: int = 0,
    prompt_cache_storage: float = 0.0,
    eval_cache_storage: float = 0.0,
) -> Tuple[float, float]:
    """
    Return (prompt_cost_usd, eval_cost_usd) for a given model.

    ``*_cache_storage`` are explicit-cache storage token-seconds for each part.
    """
    prompt_cost = compute_cost_for_model(
        model_name, prompt_input, prompt_output, prompt_cached, prompt_cache_storage
    )
    eval_cost = compute_cost_for_model(
        model_name, eval_input, eval_output, eval_cached, eval_cache_storage
    )
    return round(prompt_cost, 6), round(eval_cost, 6)


def estimate_run_cost(num_samples: int, num_steps: int) -> Dict[str, float]:
    """
    Rough USD estimate (including RUN_FEE_USD) for a simulation run.
    Returns {"low", "expected", "high"}.
    """
    n = max(int(num_samples or 0), 0)
    s = max(int(num_steps or 0), 0)
    tokens = EST_PER_SAMPLE_STEP * n * s + EST_PER_SAMPLE * n
    return {
        "low": round(tokens * EST_LOW_FACTOR + RUN_FEE_USD, 4),
        "expected": round(tokens + RUN_FEE_USD, 4),
        "high": round(tokens * EST_HIGH_FACTOR + RUN_FEE_USD, 4),
    }


def pricing_params() -> Dict[str, float]:
    """Parameters the frontend needs to mirror estimates and conversions."""
    return {
        "credits_per_usd": CREDITS_PER_USD,
        "min_balance_usd": MIN_BALANCE_USD,
        "run_fee_usd": RUN_FEE_USD,
        "free_grant_usd": FREE_GRANT_USD,
        "est_per_sample_step": EST_PER_SAMPLE_STEP,
        "est_per_sample": EST_PER_SAMPLE,
        "est_low_factor": EST_LOW_FACTOR,
        "est_high_factor": EST_HIGH_FACTOR,
    }
