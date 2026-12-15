"""Run with: cd backend && python -m unittest discover tests"""

import unittest
from types import SimpleNamespace
from unittest import mock

import pandas as pd
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from utils import evaluate, llm, simulation
from utils.llm import EvaluationMetrics, PromptCache
from utils.pricing import compute_cost_for_model, compute_prompt_and_eval_cost


def _cache(prefix, name="cachedContents/abc", tokens=2000):
    return PromptCache(
        name=name, model_name="gemini-2.5-flash",
        prefix=tuple(llm._message_key(m) for m in prefix),
        token_count=tokens, created_at=0.0, ttl_seconds=3600,
    )


class _FakeStructured:
    def __init__(self, record, fail=False):
        self.record, self.fail = record, fail

    def invoke(self, messages):
        self.record.append(list(messages))
        if self.fail:
            raise RuntimeError("cache expired")
        raw = SimpleNamespace(usage_metadata={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11})
        return {"parsed": "ok", "raw": raw}


class InvokeWithCacheTests(unittest.TestCase):
    def setUp(self):
        self.prefix = [SystemMessage(content="rules"), HumanMessage(content="intro")]
        self.messages = self.prefix + [HumanMessage(content="step 1")]
        self.sent = []      # (cached_content, messages) per request

    def _patch(self, fail_cached=False):
        def fake_get_llm(model_name, temperature=0.0, cached_content=None):
            record = []
            self.sent.append((cached_content, record))
            return SimpleNamespace(with_structured_output=lambda schema, include_raw: _FakeStructured(
                record, fail=fail_cached and cached_content is not None))
        return mock.patch.object(llm, "get_llm", side_effect=fake_get_llm)

    def test_cached_part_is_not_resent(self):
        with self._patch():
            llm.invoke_structured("gemini", EvaluationMetrics, self.messages, cache=_cache(self.prefix))
        self.assertEqual(len(self.sent), 1)
        cached_content, record = self.sent[0]
        self.assertEqual(cached_content, "cachedContents/abc")
        self.assertEqual([m.content for m in record[0]], ["step 1"])

    def test_mismatched_prefix_goes_uncached(self):
        other = _cache([SystemMessage(content="other rules"), HumanMessage(content="intro")])
        with self._patch():
            llm.invoke_structured("gemini", EvaluationMetrics, self.messages, cache=other)
        cached_content, record = self.sent[0]
        self.assertIsNone(cached_content)
        self.assertEqual(len(record[0]), 3)

    def test_failed_cached_request_retries_in_full(self):
        with self._patch(fail_cached=True):
            parsed, _usage = llm.invoke_structured(
                "gemini", EvaluationMetrics, self.messages, cache=_cache(self.prefix))
        self.assertEqual(parsed, "ok")
        self.assertEqual([c for c, _ in self.sent], ["cachedContents/abc", None])
        self.assertEqual(len(self.sent[1][1][0]), 3)


class CreateCacheTests(unittest.TestCase):
    def _client(self):
        client = mock.MagicMock()
        client.caches.create.return_value = SimpleNamespace(
            name="cachedContents/x", usage_metadata=SimpleNamespace(total_token_count=1500))
        return client

    def test_short_prefix_is_not_cached(self):
        client = self._client()
        with mock.patch.object(llm, "_get_genai_client", return_value=client):
            cache = llm.create_prompt_cache("gemini", [SystemMessage(content="short")], expected_uses=50)
        self.assertIsNone(cache)
        client.caches.create.assert_not_called()

    def test_single_use_is_not_cached(self):
        client = self._client()
        with mock.patch.object(llm, "_get_genai_client", return_value=client):
            cache = llm.create_prompt_cache("gemini", [SystemMessage(content="x" * 8000)], expected_uses=1)
        self.assertIsNone(cache)

    def test_long_shared_prefix_is_cached(self):
        client = self._client()
        prefix = [SystemMessage(content="x" * 5000), HumanMessage(content="y" * 2000)]
        with mock.patch.object(llm, "_get_genai_client", return_value=client):
            cache = llm.create_prompt_cache("gemini", prefix, expected_uses=10)
        self.assertEqual(cache.name, "cachedContents/x")
        self.assertEqual(cache.token_count, 1500)
        config = client.caches.create.call_args.kwargs["config"]
        self.assertEqual(config.system_instruction, "x" * 5000)
        self.assertEqual(config.contents[0].parts[0].text, "y" * 2000)

    def test_api_refusal_means_uncached(self):
        client = self._client()
        client.caches.create.side_effect = RuntimeError("Cached content is too small")
        with mock.patch.object(llm, "_get_genai_client", return_value=client):
            cache = llm.create_prompt_cache("gemini", [SystemMessage(content="x" * 4200)], expected_uses=10)
        self.assertIsNone(cache)

    def test_delete_reports_write_and_storage(self):
        client = self._client()
        cache = _cache([SystemMessage(content="x")], tokens=2000)
        with mock.patch.object(llm, "_get_genai_client", return_value=client), \
                mock.patch.object(llm.time, "monotonic", return_value=90.0):
            cost = llm.delete_prompt_cache(cache)
        client.caches.delete.assert_called_once_with(name="cachedContents/abc")
        self.assertEqual(cost, {"write_tokens": 2000, "storage_token_seconds": 2000 * 90.0})

    def test_failed_delete_bills_the_full_ttl(self):
        client = self._client()
        client.caches.delete.side_effect = RuntimeError("network")
        cache = _cache([SystemMessage(content="x")], tokens=2000)
        with mock.patch.object(llm, "_get_genai_client", return_value=client), \
                mock.patch.object(llm.time, "monotonic", return_value=90.0):
            cost = llm.delete_prompt_cache(cache)
        self.assertEqual(cost["storage_token_seconds"], 2000 * 3600)


class StorageCostTests(unittest.TestCase):
    def test_storage_billed_per_token_hour(self):
        # 1M tokens stored for one hour at $1.00 per 1M tokens per hour.
        self.assertAlmostEqual(
            compute_cost_for_model("gemini", 0, 0, cache_storage_token_seconds=1_000_000 * 3600), 1.00)

    def test_split_includes_storage(self):
        prompt, ev = compute_prompt_and_eval_cost(
            0, 0, 0, 0, "gemini", prompt_cache_storage=1_000_000 * 3600, eval_cache_storage=0)
        self.assertAlmostEqual(prompt, 1.00)
        self.assertAlmostEqual(ev, 0.0)


class RunCacheTests(unittest.TestCase):
    def test_simulation_caches_shared_prefix_and_reports_its_cost(self):
        prompt = {
            "seed": "no-seed", "iters": 10, "study_introduction": "Imagine a shop.",
            "steps": [{"id": "a", "label": "First", "instructions": "Do A"}],
        }
        cache = _cache([SystemMessage(content="x")])
        seen = []

        def fake_invoke(model_name, schema, messages, temperature=0.0, cache=None):
            seen.append(cache)
            return simulation.BaseResponse(response="r"), {
                "input_tokens": 100, "output_tokens": 5, "total_tokens": 105, "cached_tokens": 90}

        with mock.patch.object(simulation, "create_prompt_cache", return_value=cache) as create, \
                mock.patch.object(simulation, "delete_prompt_cache",
                                  return_value={"write_tokens": 2000, "storage_token_seconds": 5000.0}) as delete, \
                mock.patch.object(simulation, "invoke_structured", side_effect=fake_invoke):
            _df, tokens_ls, _scales = simulation.baseline_prompt(
                prompt, "gemini", {"persona": [{"Age": str(i)} for i in range(10)]},
                parents={"a": []}, children={"a": []})

        prefix = create.call_args.args[1]
        self.assertEqual([type(m) for m in prefix], [SystemMessage, HumanMessage])
        self.assertEqual(create.call_args.kwargs["expected_uses"], 10)
        delete.assert_called_once_with(cache)
        self.assertEqual(seen, [cache] * 10)
        self.assertEqual(len(tokens_ls), 11)
        self.assertEqual(sum(t["prompt_tokens"] for t in tokens_ls), 100 * 10 + 2000)
        self.assertEqual(sum(t.get("cache_storage_token_seconds", 0) for t in tokens_ls), 5000.0)

    def _evaluate(self, cache_created, **kwargs):
        measure = {"title": "Clarity", "description": "Is it clear", "range": "1-5"}
        steps = [
            {"id": "a", "label": "Common", "instructions": "Do A", "measures": [measure]},
            {"id": "b", "label": "Rare", "instructions": "Do B",
             "measures": [{**measure, "description": "Is B clear"}]},
            {"id": "m", "label": "Scale", "kind": "measure", "instructions": "Rate",
             "measures": [{"title": "Scale", "items": ["Q1"]}]},
        ]
        df = pd.DataFrame({
            "persona": ["p1", "p2", "p3"],
            "Common": ["x", "y", "z"],
            "Rare": ["w", "", ""],
        })
        created = []
        requests = []

        def fake_create(model_name, prefix, expected_uses):
            created.append((prefix, expected_uses))
            return _cache(prefix, name="cachedContents/run") if cache_created else None

        def fake_invoke(model_name, schema, messages, temperature=0.0, cache=None):
            requests.append((cache.name if cache else None, [m.content for m in messages]))
            return EvaluationMetrics(metric=["Clarity"], score=[3]), {
                "input_tokens": 100, "output_tokens": 5, "total_tokens": 105, "cached_tokens": 0}

        with mock.patch.object(evaluate, "create_prompt_cache", side_effect=fake_create), \
                mock.patch.object(evaluate, "delete_prompt_cache",
                                  return_value={"write_tokens": 1500, "storage_token_seconds": 100.0}), \
                mock.patch.object(evaluate, "invoke_structured", side_effect=fake_invoke), \
                mock.patch.object(evaluate, "dataframe_to_excel", return_value="out.xlsx"):
            _fn, tokens_ls = evaluate.evaluate(df, "gemini", steps, **kwargs)
        return created, requests, tokens_ls

    def test_evaluation_caches_the_whole_rubric_once(self):
        created, requests, tokens_ls = self._evaluate(cache_created=True)

        self.assertEqual(len(created), 1)
        prefix, uses = created[0]
        self.assertEqual(uses, 4)    # 3 responses to Common + 1 to Rare
        rubric = prefix[1].content
        self.assertIn("## Step: Common", rubric)
        self.assertIn("## Step: Rare", rubric)
        self.assertIn("Is B clear", rubric)
        self.assertNotIn("## Step: Scale", rubric)   # the persona answers scales itself

        self.assertEqual(len(requests), 4)
        for cache_name, contents in requests:
            self.assertEqual(cache_name, "cachedContents/run")
            self.assertEqual(contents[:2], [m.content for m in prefix])
            self.assertEqual(len(contents), 3)
        self.assertTrue(any(c[2].startswith("Step to evaluate: Rare") and "Output/Response: w" in c[2]
                            for _, c in requests))
        self.assertEqual(sum(t["gemini_prompt_tokens"] for t in tokens_ls), 100 * 4 + 1500)
        self.assertEqual(sum(t.get("cache_storage_token_seconds", 0) for t in tokens_ls), 100.0)

    def test_short_rubric_keeps_the_per_step_layout(self):
        _created, requests, tokens_ls = self._evaluate(cache_created=False)

        self.assertEqual(len(requests), 4)
        for cache_name, contents in requests:
            self.assertIsNone(cache_name)
            # Only the step's own measures are sent, never the other steps'.
            self.assertNotIn("## Step:", contents[1])
            self.assertTrue(contents[2].startswith("Output/Response:"))
        rare = [c for _, c in requests if "Step Title: Rare" in c[1]]
        self.assertEqual(len(rare), 1)
        self.assertIn("Is B clear", rare[0][1])
        self.assertEqual(sum(t["gemini_prompt_tokens"] for t in tokens_ls), 100 * 4)

    def test_custom_evaluator_prompt_is_used_in_both_layouts(self):
        for cache_created in (True, False):
            created, requests, _tokens = self._evaluate(cache_created, system_prompt="Rate strictly.")
            self.assertEqual(created[0][0][0].content, "Rate strictly.")
            for _name, contents in requests:
                self.assertEqual(contents[0], "Rate strictly.")


if __name__ == "__main__":
    unittest.main()
