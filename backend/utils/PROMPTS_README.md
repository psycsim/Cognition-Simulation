# Prompts

Every prompt the backend sends lives in **`backend/utils/prompts.py`**. Nothing
outside that module should build a prompt string.

This document explains what each prompt is for, who calls it, and what gets
injected into it. It deliberately does **not** copy the prompt text — read that
in `prompts.py`, which is the source of truth.

> **Naming note:** `prompts.py` holds prompt text only. The code that *runs* a
> simulation is `simulation.py`. (These were previously `used_prompts.py` and
> `prompts.py` respectively, which was backwards and easy to confuse.)

---

## System prompts

| Constant / builder | Used by | Purpose |
| --- | --- | --- |
| `GENERATE_STEPS_SYSTEM_PROMPT` | `app.py` → `GenerateSteps.post()` | Turns a study description into an ordered set of steps, optionally branching into experimental conditions. Emits JSON. |
| `PARTICIPANT_SYSTEM_PROMPT` | `simulation.py` → `baseline_prompt()` | Puts the model in the role of one human participant playing a persona through a study. Shared by steps and questionnaires. |
| `EVALUATION_SYSTEM_PROMPT` | `evaluate.py` → `process_row()` | Scores a step's response against the study's measures. Emits JSON. |
| `PARSE_PDF_SYSTEM_PROMPT` | `app.py` → `ParsePDF` | Reconstructs every empirical study in an uploaded paper as a runnable simulation spec. Emits JSON. |

### `GENERATE_STEPS_SYSTEM_PROMPT`

Static. Defines the step schema (`title` + `instructions`, max 10 steps), the
branching schema (`next` + `sample_proportion`), and hard rules — most
importantly that an introduction is **never** a step, and that a branching graph
must have exactly one root at 100% with child proportions summing to their
parent's.

### `PARTICIPANT_SYSTEM_PROMPT`

Static, and the same for steps and questionnaires: changing the system prompt
between calls would break the cached prefix (see *Prompt caching* below).
Establishes the four things every simulation response depends on:

1. **Stay in persona** for the whole study, including its blind spots.
2. **Answer conditionally** — the run is one continuous pass, so each answer
   builds on the ones before it.
3. **Fulfil the current step only** — produce the judgement, list, rating or
   choice it asks for; don't preview later steps or re-answer earlier ones.
4. **Plain text, one paragraph, no newlines** — the response goes into a single
   spreadsheet cell. A questionnaire turn states its own answer format.

It is sent on every simulation call, so keep it short: rules that only apply
to one kind of turn (like the questionnaire rules) belong in that turn.

### `EVALUATION_SYSTEM_PROMPT`

Static. The rubric pushes the evaluator to use the full range rather than
defaulting to middle values. The step's measures go in a user turn of their
own (`get_evaluation_step_prompt`), not here, so this prompt is identical on
every evaluation call.

### `PARSE_PDF_SYSTEM_PROMPT`

Static. Defines what counts as a study, and the JSON shape returned per study:
`title`, `brief_description`, `study_introduction`, `sample`, `measures` (with
`min_value`/`max_value`/`value_anchors`), and `steps` (with `measure_ids`
referencing that study's own measures).

---

## User prompts

| Builder | Used by |
| --- | --- |
| `get_generate_steps_user_prompt(user_prompt, title, introduction)` | `app.py` → `GenerateSteps.post()` |
| `get_study_introduction_turn(study_introduction, template)` | `simulation.py` → `build_shared_prefix()` |
| `get_persona_block(persona_str, template)` | `simulation.py` → `process_row_with_chat()` |
| `get_step_turn(col_name, instructions, template)` | `simulation.py` → `process_row_with_chat()` |
| `get_scale_turn(measure_title, instructions, citation, anchor_block, items)` | `simulation.py` → `process_row_with_chat()` |
| `get_evaluation_step_prompt(measures, step_label, step_instructions, step_measures_list)` | `evaluate.py` → `build_step_prefix()` |
| `get_evaluation_user_prompt(step_output)` | `evaluate.py` → `process_row()` |
| `get_evaluation_rubric_prompt(step_sections)` | `evaluate.py` → `build_rubric_prefix()` |
| `get_evaluation_request_prompt(step_label, step_measures_list, step_output)` | `evaluate.py` → `process_row()` |
| `get_parse_pdf_user_prompt(filename)` | `app.py` → `ParsePDF` |

### `get_generate_steps_user_prompt`

Passes the user's description through, with the study title and introduction as
context when they exist. When either is missing the prompt explicitly asks the
model to generate it, so `title` and `introduction` always come back in the JSON.

### The simulation prompts

**Each persona's run is one multi-turn conversation.** Every step is a user
turn and every answer a model turn, so the participant sees its own earlier
answers as things it said, and each answer is conditional on the run so far.

```
system  PARTICIPANT_SYSTEM_PROMPT               } the run's shared prefix:
user    get_study_introduction_turn(...)        } the same for every persona
            STUDY INTRODUCTION                  <- turn omitted when the study has none
            {study_introduction}
user    get_persona_block(...)                  <- once, at the top of the first step
            YOUR PERSONA
            You are {persona_str}. ...
        + get_step_turn(...)                    <- the first step
            CURRENT STEP: {LABEL}
            {instructions}
model   {answer 1}
user    get_step_turn(...) or get_scale_turn(...)
model   {answer 2}
user    ...                                     <- the step being asked now
```

- The **study introduction** is a user turn of its own, before the persona,
  because it is the same for every persona in a run: with the system prompt it
  is the prefix the run caches (see *Prompt caching*). The **persona** leads
  the first step's turn.
- A **step turn** is just the step's label and instructions. The answering
  rules are in the system prompt, so they are not resent with every turn.
- A **scale turn** (`get_scale_turn`) lists the response options and items
  and carries the questionnaire's own answer rules. Its model turn is the
  readable summary of the answers (`_format_scale_summary`), not the raw JSON.

**Branching:** a persona traverses exactly one root-to-leaf path through the step
graph (see `graph.py` → `assign_persona_paths`). Its conversation is therefore that
persona's own ancestry — the parent steps it actually passed through, and nothing
from the branches it never entered. Two personas reaching the same merge step get
different histories, which is the whole point of the comparison.

### Prompt caching

Gemini's automatic ("implicit") caching does not fire for this app: requests
to `gemini-2.5-flash` are served by `gemini-3.5-flash-lite`, which reported no
cached tokens even for an identical 27k-token prompt sent repeatedly (checked
2026-12-15). So the backend uses **explicit caches** (`utils/llm.py` →
`create_prompt_cache`) for the part of a request that many requests share:

| Cache | Holds | Read by |
| --- | --- | --- |
| One per simulation run | `PARTICIPANT_SYSTEM_PROMPT` + the study introduction turn | every step of every persona |
| One per evaluation run | `EVALUATION_SYSTEM_PROMPT` + `get_evaluation_rubric_prompt(...)` (every scored step's measures) | every evaluation request in the run |

Cached tokens are billed at a tenth of the input rate. A cache costs one write
(billed as ordinary input) plus storage per token-hour, so it is only created
when the prefix is at least 1,024 tokens (Gemini's minimum) and at least two
requests will read it, and it is deleted as soon as the run or evaluation is
done. A short study introduction simply runs uncached. Evaluation has two
layouts: when the run's whole rubric is cached, each request is that rubric
plus a turn naming the step and carrying the response
(`get_evaluation_request_prompt`); when the rubric is too short to cache, each
request carries only its own step's measures (`get_evaluation_step_prompt`)
followed by the response (`get_evaluation_user_prompt`), so an uncached run
never pays for the other steps' measures. `utils/pricing.py` bills cached reads, the write and the storage.

`invoke_structured(..., cache=...)` always takes the full message list. It
sends only the part after the cache when the messages really start with what
the cache holds, and falls back to the full uncached request if they don't
or the cached call fails (for example, an expired cache). So a cache never
changes what the model sees. To keep the prefix shared:

- Keep system prompts static. Nothing per-run or per-call goes in them.
- Never rewrite an earlier turn. Each simulation request must be the previous
  request plus one answer and one new turn
  (`tests/test_simulation_conversation.py` checks this).
- Put what is shared first and in its own turn, and what varies last: the
  study introduction before the persona, and a step's measures before the
  response being scored.

`extract_usage()` reports the cache hits as `cached_tokens`, and each run logs
its hit rate (`Run ... cache hits: ...`).

### The evaluation prompts

**Cached layout** (the run's rubric reaches Gemini's 1,024-token minimum):
`get_evaluation_rubric_prompt` sets out every scored step's title,
instructions and measures (definitions, ranges and value anchors) once, and
sits in the run's cache with the system prompt. Each request then adds
`get_evaluation_request_prompt`: the step to score, its numbered measure list
in the order scores come back, and the response. Because a measure title can
appear under several steps, the request tells the rater to use that step's
definitions.

**Uncached layout**: `get_evaluation_step_prompt` carries only the step's own
measures, title, instructions and measure list, and `get_evaluation_user_prompt`
follows with the response.

### `get_parse_pdf_user_prompt`

Short instruction that accompanies the uploaded PDF; the filename is passed as
weak context only.

---

## Editable prompts

Researchers can see and rewrite five prompts per experiment from the
simulation page ("View & edit prompts" in the left sidebar):

| Id | Default | Kind |
| --- | --- | --- |
| `participant_system` | `PARTICIPANT_SYSTEM_PROMPT` | system prompt |
| `study_introduction_turn` | `STUDY_INTRODUCTION_TURN_TEMPLATE` | template: `{{study_introduction}}` |
| `persona_turn` | `PERSONA_TURN_TEMPLATE` | template: `{{persona}}` |
| `step_turn` | `STEP_TURN_TEMPLATE` | template: `{{step_title}}`, `{{step_instructions}}` |
| `evaluation_system` | `EVALUATION_SYSTEM_PROMPT` | system prompt |

- `EDITABLE_PROMPTS` in `prompts.py` is the list, with each prompt's label,
  description, default and variables. `GET /api/prompts` serves it, and the
  editor prefills from it, so the defaults are only ever written here.
- An experiment stores only the prompts it changed, as
  `experiment_data.prompts` (`{id: text}`). Unedited experiments keep tracking
  the defaults.
- `resolve_prompts(overrides)` gives a run its prompts: the override where
  there is a non-blank one, otherwise the default, capped at
  `MAX_PROMPT_CHARS`. `run_evaluation` resolves once and hands the result to
  the simulation, the evaluator and the export.
- Templates are filled by `render_template`: only `{{name}}` placeholders the
  code supplies are replaced; other braces are sent as written. The editor
  warns when a required variable is missing, but doesn't block it.
- The Summary sheet's **Prompts** section records the text every run used and
  which prompts were custom.
- Not editable: the questionnaire turn (`get_scale_turn`) and the evaluator's
  request turns. Their structure is what the answers are parsed back from.

A custom prompt is still the same for every request in a run, so the prompt
cache works as before.

---

## Adding or changing a prompt

1. Put the text in `prompts.py` — as a `*_SYSTEM_PROMPT` constant if it is
   static, or a `get_*_prompt()` function if anything is injected.
2. Import it where it is used. Never inline prompt text in `app.py`,
   `simulation.py` or `evaluate.py`.
3. Add a row to the tables above.
4. To make it editable per experiment, add it to `EDITABLE_PROMPTS` and read it
   from the run's `resolve_prompts()` result instead of the constant.

Where a prompt must return JSON, the shape is enforced at the call site by the
structured-output schema in `llm.py` (`invoke_structured`), not by the prompt
alone — keep the two in sync.
