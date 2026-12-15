"""Run with: cd backend && python -m unittest discover tests"""

import unittest
from types import SimpleNamespace

from utils.llm import extract_usage
from utils.pricing import (
    RUN_FEE_USD,
    compute_cost_for_model,
    compute_prompt_and_eval_cost,
    estimate_run_cost,
)


class PricingTests(unittest.TestCase):
    def test_gemini_aliases_bill_at_2_5_flash_rates(self):
        for name in ("gemini", "gemini-2.0-flash", "gemini-2.5-flash", ""):
            self.assertAlmostEqual(compute_cost_for_model(name, 1_000_000, 1_000_000), 2.80)

    def test_unknown_model_bills_at_highest_known_rate(self):
        with self.assertLogs("utils.pricing", level="WARNING"):
            cost = compute_cost_for_model("some-new-model", 1_000_000, 0)
        self.assertAlmostEqual(cost, 0.30)

    def test_prompt_and_eval_split(self):
        prompt, ev = compute_prompt_and_eval_cost(1_000_000, 0, 0, 1_000_000, "gemini")
        self.assertAlmostEqual(prompt, 0.30)
        self.assertAlmostEqual(ev, 2.50)

    def test_cached_input_bills_at_cached_rate(self):
        # 1M input of which 600k cached: 400k at $0.30/M + 600k at $0.03/M.
        cost = compute_cost_for_model("gemini", 1_000_000, 0, cached_input_tokens=600_000)
        self.assertAlmostEqual(cost, 0.12 + 0.018)

    def test_cached_count_is_clamped_to_input(self):
        self.assertAlmostEqual(
            compute_cost_for_model("gemini", 1_000, 0, cached_input_tokens=5_000),
            compute_cost_for_model("gemini", 1_000, 0, cached_input_tokens=1_000),
        )

    def test_prompt_and_eval_split_with_cache(self):
        prompt, ev = compute_prompt_and_eval_cost(
            1_000_000, 0, 1_000_000, 0, "gemini", prompt_cached=1_000_000, eval_cached=0
        )
        self.assertAlmostEqual(prompt, 0.03)
        self.assertAlmostEqual(ev, 0.30)

    def test_estimate_includes_fee_and_scales(self):
        est = estimate_run_cost(10, 5)
        self.assertAlmostEqual(est["expected"], 0.0007 * 50 + 0.0004 * 10 + RUN_FEE_USD, places=4)
        self.assertLess(est["low"], est["expected"])
        self.assertGreater(est["high"], est["expected"])
        self.assertGreater(estimate_run_cost(50, 5)["expected"], est["expected"])
        self.assertAlmostEqual(estimate_run_cost(0, 0)["expected"], RUN_FEE_USD)


class UsageTests(unittest.TestCase):
    def _msg(self, **meta):
        return SimpleNamespace(usage_metadata=meta)

    def test_thinking_tokens_count_as_output(self):
        # output_tokens excludes 900 thinking tokens; total includes them.
        usage = extract_usage(self._msg(input_tokens=1000, output_tokens=100, total_tokens=2000))
        self.assertEqual(usage["output_tokens"], 1000)
        self.assertEqual(usage["total_tokens"], 2000)

    def test_output_already_including_thinking_is_unchanged(self):
        usage = extract_usage(self._msg(input_tokens=1000, output_tokens=1000, total_tokens=2000))
        self.assertEqual(usage["output_tokens"], 1000)

    def test_cache_read_is_reported(self):
        usage = extract_usage(self._msg(
            input_tokens=5000, output_tokens=100, total_tokens=5100,
            input_token_details={"cache_read": 4096},
        ))
        self.assertEqual(usage["cached_tokens"], 4096)
        self.assertEqual(usage["input_tokens"], 5000)

    def test_no_cache_details(self):
        usage = extract_usage(self._msg(input_tokens=10, output_tokens=1, total_tokens=11))
        self.assertEqual(usage["cached_tokens"], 0)

    def test_missing_metadata(self):
        self.assertEqual(extract_usage(None)["total_tokens"], 0)
        self.assertEqual(extract_usage(SimpleNamespace(usage_metadata=None))["output_tokens"], 0)


if __name__ == "__main__":
    unittest.main()
