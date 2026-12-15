"""Run with: cd backend && python -m unittest discover tests"""

import unittest
from unittest import mock

import pandas as pd
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from utils import simulation
from utils.llm import BaseResponse, EvaluationMetrics
from utils.prompts import (
    EVALUATION_SYSTEM_PROMPT,
    PARTICIPANT_SYSTEM_PROMPT,
    customized_prompt_ids,
    render_template,
    resolve_prompts,
)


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

    def _run(self, path, prompts=None):
        calls = []
        system_prompt = (prompts or resolve_prompts())["participant_system"]
        with mock.patch.object(simulation, "invoke_structured", side_effect=_fake_invoke(calls)):
            row, tokens = simulation.process_row_with_chat(
                0, self.df, {}, "gemini", system_prompt, {"Age": "42"},
                path, self.steps, study_introduction="Imagine a shop.",
                prompts=prompts,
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
        self.assertIn("CURRENT STEP: First", last[2][1])
        self.assertEqual(sum("Imagine a shop." in c for _, c in last), 1)
        # The scale's answers come back as a readable model turn.
        self.assertIn("I like it: 5", last[5][1])
        self.assertIn("CURRENT STEP: Second", last[6][1])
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


    def test_custom_prompts_reach_the_model(self):
        prompts = resolve_prompts({
            "participant_system": "Be the persona.",
            "study_introduction_turn": "Intro: {{study_introduction}}",
            "persona_turn": "Persona: {{persona}}",
            "step_turn": "[{{step_title}}] {{step_instructions}} {keep these braces}",
        })
        calls, _row, _tokens = self._run(["a", "b"], prompts)
        last = calls[-1]
        self.assertEqual(last[0], (SystemMessage, "Be the persona."))
        self.assertEqual(last[1][1], "Intro: Imagine a shop.")
        self.assertEqual(last[2][1], "Persona: a person with Age: 42\n\n[First] Do A {keep these braces}")
        self.assertEqual(last[4][1], "[Second] Do B {keep these braces}")


class PromptResolutionTests(unittest.TestCase):
    def test_defaults_when_nothing_is_overridden(self):
        prompts = resolve_prompts(None)
        self.assertEqual(prompts["participant_system"], PARTICIPANT_SYSTEM_PROMPT)
        self.assertEqual(prompts["evaluation_system"], EVALUATION_SYSTEM_PROMPT)
        self.assertEqual(customized_prompt_ids(prompts), [])

    def test_blank_or_unknown_overrides_are_ignored(self):
        prompts = resolve_prompts({"participant_system": "   ", "made_up": "x", "step_turn": 7})
        self.assertEqual(prompts, resolve_prompts())
        self.assertNotIn("made_up", prompts)

    def test_overrides_are_capped_and_reported(self):
        prompts = resolve_prompts({"evaluation_system": "x" * 50000})
        self.assertEqual(len(prompts["evaluation_system"]), 20000)
        self.assertEqual(customized_prompt_ids(prompts), ["evaluation_system"])

    def test_unknown_placeholders_are_left_alone(self):
        self.assertEqual(render_template("{{a}} {{b}} {c}", a=1), "1 {{b}} {c}")


if __name__ == "__main__":
    unittest.main()
