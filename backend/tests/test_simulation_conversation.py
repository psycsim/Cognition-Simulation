"""Run with: cd backend && python -m unittest discover tests"""

import unittest
from unittest import mock

import pandas as pd
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from utils import simulation
from utils.llm import BaseResponse, EvaluationMetrics
from utils.prompts import PARTICIPANT_SYSTEM_PROMPT


def _fake_invoke(calls):
    """Stand in for invoke_structured: record each request, answer by schema."""
    def invoke(model_name, schema, messages, temperature=0.0, cache=None):
        calls.append([(type(m), m.content) for m in messages])
        usage = {"input_tokens": 100, "output_tokens": 10, "total_tokens": 110,
                 "cached_tokens": 40}
        if schema is EvaluationMetrics:
            return EvaluationMetrics(metric=["I like it", "I trust it"], score=[4, 2]), usage
        return BaseResponse(response=f"answer {len(calls)}"), usage
    return invoke


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.steps = {
            "a": {"id": "a", "label": "First", "instructions": "Do A", "temperature": 0.5},
            "m": {"id": "m", "label": "Scale", "instructions": "Rate it", "kind": "measure",
                  "measures": [{"title": "Scale", "items": ["I like it", "I trust it"],
                                "desiredValues": [{"value": 1, "label": "No"},
                                                  {"value": 5, "label": "Yes"}]}]},
            "b": {"id": "b", "label": "Second", "instructions": "Do B", "temperature": 0.5},
        }
        self.df = pd.DataFrame([{}], columns=["First", "Scale", "Second"])

    def _run(self, path):
        calls = []
        with mock.patch.object(simulation, "invoke_structured", side_effect=_fake_invoke(calls)):
            row, tokens = simulation.process_row_with_chat(
                0, self.df, {}, "gemini", PARTICIPANT_SYSTEM_PROMPT, {"Age": "42"},
                path, self.steps, study_introduction="Imagine a shop.",
            )
        return calls, row, tokens

    def test_each_request_extends_the_previous_one(self):
        calls, row, tokens = self._run(["a", "m", "b"])
        self.assertEqual(len(calls), 3)
        for earlier, later in zip(calls, calls[1:]):
            # Append-only: the earlier request is an exact prefix of the next,
            # followed by one model answer and one new user turn.
            self.assertEqual(later[:len(earlier)], earlier)
            self.assertEqual([t for t, _ in later[len(earlier):]], [AIMessage, HumanMessage])

    def test_shape_of_the_conversation(self):
        calls, row, tokens = self._run(["a", "m", "b"])
        last = calls[-1]
        self.assertEqual(last[0], (SystemMessage, PARTICIPANT_SYSTEM_PROMPT))
        # The introduction is a turn of its own, shared by every persona, so
        # it can sit in the run's prompt cache; the persona leads the first step.
        self.assertEqual(last[1][0], HumanMessage)
        self.assertIn("Imagine a shop.", last[1][1])
        self.assertNotIn("Age: 42", last[1][1])
        self.assertIn("Age: 42", last[2][1])
        self.assertIn("CURRENT STEP: FIRST", last[2][1])
        self.assertEqual(sum("Imagine a shop." in c for _, c in last), 1)
        # The scale's answers come back as a readable model turn.
        self.assertIn("I like it: 5", last[5][1])
        self.assertIn("CURRENT STEP: SECOND", last[6][1])
        self.assertEqual(row["First"], "answer 1")
        self.assertEqual(row["Second"], "answer 3")

    def test_every_persona_shares_the_prefix(self):
        prefix = simulation.build_shared_prefix(PARTICIPANT_SYSTEM_PROMPT, "Imagine a shop.")
        calls, _row, _tokens = self._run(["a", "b"])
        for call in calls:
            self.assertEqual(call[:2], [(type(m), m.content) for m in prefix])

    def test_no_introduction_means_no_introduction_turn(self):
        prefix = simulation.build_shared_prefix(PARTICIPANT_SYSTEM_PROMPT, "  ")
        self.assertEqual(len(prefix), 1)

    def test_tokens_include_cache_hits(self):
        _calls, _row, tokens = self._run(["a", "b"])
        self.assertEqual(tokens["prompt_tokens"], 200)
        self.assertEqual(tokens["cached_tokens"], 80)


if __name__ == "__main__":
    unittest.main()
