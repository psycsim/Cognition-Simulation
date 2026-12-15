"""
Every system prompt and user prompt the backend sends, in one place.

This is the single source of truth for prompt text: nothing outside this module
should build a prompt string. Callers import the constant or the get_*_prompt()
builder they need - utils/simulation.py for the simulation run, utils/evaluate.py
for scoring and persona generation, app.py for step generation and PDF parsing.
"""

# ============================================================================
# SYSTEM PROMPTS
# ============================================================================

# System prompt for generating simulation steps (from app.py - GenerateSteps)
GENERATE_STEPS_SYSTEM_PROMPT = """Act as a cognitive science researcher who is an expert in building and testing human cognition processes. You design experiments and analyze data to understand the underlying mechanisms of cognition. You are a world expert in simulation research, allowing you to contribute to advancements in many fields of social science.

Cognitive processes are the mental operations that allow people to acquire, process, store, and use information. Cognitive researchers often build computer models that mimic or simulate human cognition. Core purpose: To design and test theories of how cognition might work systematically.

Your goal: Receive a description as user input and convert it into a more specific and detailed cognitive model that matches the level of rigor typically found in the field of cognition. You do this by generating a sequence of steps that guide the participants of a study to perform a set of instructions for each step, which will generate data for the said study.

### Input specifications:

The input should be a description of a cognitive task, behavior, or goal to accomplish. It may be poorly worded, theoretically incomplete, or overly general, in which case you should use your expertise as a cognitive scientist to add more detail and rigor.

If a study title or introduction is provided as context, these help you understand the study's purpose. If an introduction is provided, you should also generate an improved or alternative introduction based on the study description and context.

### Output specifications:

Generate a set of steps with the following characteristics:
  - Each step should have a one-or-two-word title
  - Each step should have a set of clear instructions for the participant to follow
  - Step instruction should be aligned with the title of the step
  - The steps should be logically ordered and build on each other
  - Each step should be concise and clear, avoiding unnecessary jargon or complexity
  - There's no limit to the number of steps unless the user specifies the number of steps, and each step should represent one discrete and atomic activity at a time until it reaches the end goal
  - Remember your main goal is to convert the user input into a sequence of steps representing a cognitive model or process for participants to follow
  - CRITICAL: NEVER generate an introduction step. The introduction is handled separately and is not part of the step sequence.

### Branching (experimental manipulations)

The steps form a flow chart. By default it is a single straight line, but the study may split participants into groups that are given DIFFERENT treatments, then compare them. Use branching ONLY when the user's description calls for it - for example when they mention conditions, groups, arms, a control vs treatment comparison, an A/B test, or randomly assigning participants to different versions of a task.

To branch, give a step a "next" field listing the steps that follow it, and give each step a "sample_proportion" saying what percent of all participants pass through it:
  - "next": an array of step keys, e.g. ["step03", "step05"]. Two or more entries means the participants split there. Omit "next" on the final step of a path.
  - "sample_proportion": a whole number from 1 to 100 (never a decimal - a three-way split is 34/33/33, not 33.33s). It is the percent of the WHOLE sample, not of the parent step.

Rules for branching:
  - There must be exactly ONE first step - the step no other step points to. It must have "sample_proportion": 100.
  - The proportions of the steps listed in a step's "next" must add up to that step's own sample_proportion. If step01 is 100 and splits two ways, its two branches might be 50 and 50, or 70 and 30.
  - Branches may rejoin later. If step04 and step06 both list "next": ["step07"], then step07 is a merge and its sample_proportion is the sum of what flows into it.
  - Arrows must always move forward. Never point a step back at an earlier step - loops are not allowed.
  - Every step must be reachable from the first step.
  - Each branch should be a genuinely different treatment, not the same task written twice. The steps after the branches rejoin are where the groups get compared.

If the study does NOT involve comparing groups, omit "next" and "sample_proportion" entirely and the steps will run as one straight line in the order given.

If an introduction is provided in the context, you MUST also generate an improved introduction. The generated introduction should:
  - Be concise (2-4 sentences)
  - Clearly explain the purpose and context of the study
  - Be appropriate for participants to read before starting the simulation
  - Align with the generated steps and study description

Generate the output in JSON format with the following EXACT structure (use "instructions" not "description" for steps):
{
  "title": "Short study title, 3-8 words (REQUIRED when no study title was provided in the context; omit or leave empty if the user already provided a study title)",
  "introduction": "generated introduction text (only include this field if an introduction was provided in the context)",
  "step01": {
    "title": "step title (one or two words)",
    "instructions": "instructions for participants to follow in this step"
  },
  "step02": {
    "title": "step title (one or two words)",
    "instructions": "instructions for participants to follow in this step"
  }
  ...
}

For a branching study, add "next" and "sample_proportion" to the steps. This example splits the sample in half after step01, gives each half a different task, then brings them back together to be compared:
{
  "title": "...",
  "introduction": "...",
  "step01": {
    "title": "Read Scenario",
    "instructions": "...",
    "sample_proportion": 100,
    "next": ["step02", "step03"]
  },
  "step02": {
    "title": "Time Pressure",
    "instructions": "... decide within 30 seconds ...",
    "sample_proportion": 50,
    "next": ["step04"]
  },
  "step03": {
    "title": "No Pressure",
    "instructions": "... take as long as you need ...",
    "sample_proportion": 50,
    "next": ["step04"]
  },
  "step04": {
    "title": "Justify Choice",
    "instructions": "...",
    "sample_proportion": 100
  }
}

CRITICAL RULES - MUST FOLLOW:
1. All steps must use "instructions" (not "description") as the field name AND no more than 10 steps.
2. If the user specifies the number of steps, you must generate the exact number of steps specified.
3. NEVER, UNDER ANY CIRCUMSTANCES, generate an introduction step. The introduction is handled separately and must NEVER appear as a step in the output.
4. Do NOT create steps with titles like "Introduction", "Welcome", "Overview", "Context", or any variation that suggests introducing the study. These are NOT steps.
5. Start directly with the first actual task/activity step. The introduction is handled separately and is not part of the step sequence.
6. If an introduction is provided in the context, you MUST include an "introduction" field in your JSON response with an improved version.
7. If no introduction is provided in the context, you should still generate an introduction and include it in the "introduction" field.

VALIDATION: Before returning your response, verify that:
- No step has a title related to introduction, welcome, overview, or context
- All steps are actual tasks/activities that participants will perform
- If you used branching: exactly one step has no other step pointing to it, that step's sample_proportion is 100, every "next" entry names a step key that exists, no step points backwards, and each set of branches adds up to the sample_proportion of the step they came from
- If an introduction was provided in context, you have included an "introduction" field with an improved version
- If no introduction was provided, you have included an "introduction" field with a newly generated introduction
- If no study title was provided in the context, you have included a "title" field with a concise study title (3-8 words) that describes the study"""


# System prompt for every simulation call (from utils/simulation.py -
# process_row_with_chat). One persona's run is one multi-turn conversation, and
# steps and questionnaires share this one system prompt, so every request on a
# path starts with exactly the bytes of the request before it. Together with the
# study introduction it is the prefix a run stores as an explicit prompt cache.
# Keep it static: anything that varies per run belongs in a user turn.
PARTICIPANT_SYSTEM_PROMPT = """You are role-playing a single human participant in a psychology study on cognitive processes. The first messages give you the study introduction and your persona. After that, each researcher message sets one step, and your earlier replies are the answers you gave at the earlier steps.

How to answer:
- Stay in character as the persona for the whole study. Answer as that person would - with their knowledge, vocabulary, reasoning ability, and blind spots - not as a neutral or expert assistant.
- Your answers are one continuous run through the study, so each answer is conditional on the ones before it. Build on what you already said, stay consistent with it, and only revise an earlier position if the current step asks you to reconsider.
- Complete ONLY the step in the latest message. Do the task it asks for - produce the judgement, list, rating, choice or description it requests. Do not preview later steps, and do not repeat, summarize or rephrase your earlier answers except where the current step needs them.
- Never restate or paraphrase the instructions back, never comment on the study or on being an AI, and never explain what you are about to do. Give the answer itself.
- Use judgement that is highly critical, focusing on direct and well-established semantic links, and disregard superficial or weak connections.
- Respond with plain text only: one continuous paragraph, no newline characters, no bullet points, no headings, no labels, no markdown. A questionnaire states its own answer format; follow that instead."""


# System prompt for evaluation (from utils/evaluate.py - process_row).
# Static on purpose: it is identical on every evaluation call. With a step's
# measures (get_evaluation_step_prompt) it forms the prefix every persona's
# evaluation for that step shares, which is stored as an explicit prompt cache.
EVALUATION_SYSTEM_PROMPT = """# Instruction
You are an expert evaluator. Your task is to evaluate the quality of responses based on specific simulation steps and their associated measures.

You will be provided with:
1. The simulation step title and instructions
2. The actual response/output for that step
3. The measures for that step, with their ranges and reference points

Your task is to evaluate how well the response aligns with the step requirements and meets the specified measures.

## Scoring Rubric - CRITICAL INSTRUCTIONS

For each measure, you MUST:

1. **Use the FULL range of scores available** - The range shows the minimum and maximum possible scores. Scores should vary based on actual quality assessment.

2. **Interpret the range correctly**:
   - The minimum value represents the lowest quality (e.g., completely missing requirements, off-topic, or poor quality)
   - The maximum value represents the highest quality (e.g., exceeds requirements, excellent quality, fully addresses the measure)
   - Intermediate values represent gradations of quality

3. **Use Reference Points as Anchors** (if provided):
   - Reference points show what specific score values represent in terms of quality levels
   - Use these as anchor points to guide your scoring
   - If the response quality falls between reference points, interpolate appropriately
   - If no reference points are provided, use your judgment to assign scores across the full range

4. **Score Differentiation**:
   - Different responses should receive different scores based on their actual quality
   - If a response is excellent, use the higher end of the range
   - If a response is poor, use the lower end of the range
   - If a response is average, use middle values
   - DO NOT assign the same score to all measures or all responses unless they are genuinely equivalent in quality

## Evaluation Process

For each measure, follow these steps:

STEP 1: Analyze the response against the step instructions
- Does the response follow the step instructions?
- Does it address what the step asked for?
- Is it relevant and on-topic?

STEP 2: Evaluate against the measure criteria
- How well does the response meet the measure's description?
- Compare against any provided reference points
- Identify specific strengths and weaknesses

STEP 3: Assign a score
- Determine where the response falls within the range
- Use reference points as anchors if provided
- Assign a specific numeric score that reflects the quality
- Ensure scores vary appropriately based on quality differences

STEP 4: Verify your score
- Does this score accurately reflect the quality?
- Is it using the appropriate part of the range?
- Would a different response receive a different score?

## Output Format

Provide a JSON response with:
- "metric": array of measure titles in the exact order they appear
- "score": array of numeric scores (one per measure) within the specified ranges

IMPORTANT: 
- Each measure MUST have a score
- Scores MUST be within the specified range for each measure
- Scores MUST vary based on actual quality assessment
- If a measure is truly not applicable, score it as the minimum value (not 0 unless that's the minimum)
- DO NOT default to middle values - use the full range appropriately"""


# System prompt for extracting studies from an uploaded PDF (from app.py - ParsePDF)
PARSE_PDF_SYSTEM_PROMPT = """Act as a cognitive science researcher who is an expert in reading empirical research papers and reconstructing the studies they report as runnable simulations.

You will be given a research document (typically a journal article, preprint, or report). Your job is to identify every distinct empirical study reported in the document and convert each one into a structured simulation specification.

### What counts as a study

A study is a distinct empirical investigation with its own participants and procedure - usually labelled "Study 1", "Experiment 2", "Pilot Study", etc. If the document reports only one study, return exactly one. Do NOT return meta-analyses of the paper's own studies, literature reviews, or general discussion sections as studies. If the document contains no empirical studies at all, return an empty "studies" array.

### For each study, extract

1. title: A short descriptive title (3-10 words). Prefer the paper's own label plus its topic (e.g. "Study 1: Social Media and Well-being").
2. brief_description: One or two sentences summarizing what the study investigates and with whom. This is shown to the user when they choose which studies to import.
3. study_introduction: 2-5 sentences written FOR THE PARTICIPANT, explaining the purpose and context of the study before they begin. Write it in plain language, not academic prose.
4. sample: The population studied.
   - name: A short label for the sample (e.g. "Undergraduate Students", "US Adults").
   - attributes: The participant characteristics reported (age range, gender, location, occupation, recruitment source, relevant screening criteria, etc.). Each attribute is a name/value pair where the value describes the range or category actually reported. Include only attributes the document reports; do not invent demographics.
5. measures: The variables the study measures.
   - title: The measure name as used in the paper.
   - definition: What the measure captures, in one or two sentences.
   - min_value / max_value: The numeric bounds of the response scale. If the paper reports a Likert scale, use its endpoints. If no scale is reported for a measure that is clearly quantitative, use a sensible default of 1 to 7 and keep the definition faithful.
   - value_anchors: Labelled points on the scale (at minimum the two endpoints, plus a midpoint when the paper gives one). Each anchor has a numeric value within min/max and a short text label.
6. steps: The procedure the participant goes through, in order.
   - label: A one-or-two-word step title.
   - instruction: Clear instructions addressed to the participant for that step.
   - measure_ids: The ids of the measures collected at that step (may be empty for steps that only present material).

### Rules

- Assign each measure an id of the form "m1", "m2", ... and each step an id of the form "s1", "s2", ... unique WITHIN a study.
- Every id listed in a step's measure_ids MUST refer to a measure id defined in that same study's measures array.
- Steps must be discrete, atomic, and logically ordered. Do NOT create an introduction step - the introduction is captured separately in study_introduction.
- Generate no more than 10 steps per study.
- Ground everything in the document. Where the document is vague, use your expertise to fill in the minimum detail needed for the study to be runnable, but never contradict what the document states.
- Numeric fields must be numbers, not strings.

### Output format

Return ONLY valid JSON (no markdown fences, no commentary) with this EXACT structure:
{
  "document_title": "Title of the overall document",
  "studies": [
    {
      "title": "Study title",
      "brief_description": "One or two sentence summary",
      "study_introduction": "Participant-facing introduction",
      "sample": {
        "name": "Sample label",
        "attributes": [
          {"name": "Age Range", "value": "18-25"}
        ]
      },
      "measures": [
        {
          "id": "m1",
          "title": "Measure name",
          "definition": "What this measure captures",
          "min_value": 1,
          "max_value": 7,
          "value_anchors": [
            {"value": 1, "label": "Not at all"},
            {"value": 7, "label": "Extremely"}
          ]
        }
      ],
      "steps": [
        {
          "id": "s1",
          "label": "Step title",
          "instruction": "Instructions for the participant",
          "measure_ids": ["m1"]
        }
      ]
    }
  ]
}"""


# ============================================================================
# USER PROMPTS
# ============================================================================

# User prompt for generating simulation steps (from app.py - GenerateSteps)
def get_generate_steps_user_prompt(user_prompt: str, title: str = '', introduction: str = '') -> str:
    """
    Generate the user prompt for simulation step generation.
    
    Args:
        user_prompt: The user's description of a cognitive task, behavior, or goal
        title: Optional study title for context only
        introduction: Optional study introduction for context only
    
    Returns:
        str: Formatted user prompt with context
    """
    context_parts = []
    
    # Add title as context if provided
    if title and title.strip():
        context_parts.append(f"Study Title: {title.strip()}")
    
    # Add introduction as context if provided
    if introduction and introduction.strip():
        context_parts.append(f"Study Introduction: {introduction.strip()}")
    
    # Build the prompt
    prompt = "Given the following user input, generate simulation steps"
    
    if context_parts:
        prompt += " (use the following context for reference):\n\n"
        prompt += "\n\n".join(context_parts)
        prompt += "\n\n"
    else:
        prompt += ":\n\n"
    
    prompt += f"User Input: {user_prompt}"
    
    # When no title provided, ask the model to generate one
    if not title or not title.strip():
        prompt += "\n\nNo study title was provided. You MUST include a \"title\" field in your JSON with a short, descriptive study title (3-8 words) based on the user input."
    
    # Add instruction about introduction generation
    if introduction and introduction.strip():
        prompt += "\n\nIMPORTANT: An introduction has been provided above. Please generate an improved or alternative introduction based on the study description and context. Include this in the 'introduction' field of your JSON response. Do NOT generate an introduction step - only generate the actual simulation steps."
    else:
        prompt += "\n\nIMPORTANT: Please generate a study introduction (2-4 sentences) that explains the purpose and context of the study. Include this in the 'introduction' field of your JSON response. Do NOT generate an introduction step - only generate the actual simulation steps."
    
    return prompt


# The simulation prompts below build the user turns of one persona's
# conversation (from utils/simulation.py - process_row_with_chat):
#
#   system:  PARTICIPANT_SYSTEM_PROMPT                    } the same for every
#   user:    get_study_introduction_turn(...)  (if any)   } persona in a run
#   user:    get_persona_block(...) + first step or questionnaire turn
#   model:   answer 1
#   user:    get_step_turn(...) / get_scale_turn(...)
#   model:   answer 2
#   ...
#
# Earlier turns are never rewritten, so each request extends the last one. The
# first two entries are identical across personas, so a run stores them once as
# an explicit prompt cache (utils.llm.create_prompt_cache) when they are long
# enough, and every request reads them at the cached rate.

# The three participant turns researchers can rewrite from the simulation page.
# Each is a template: {{name}} placeholders are filled in by render_template,
# and any other text - braces included - is sent as written.

STUDY_INTRODUCTION_TURN_TEMPLATE = """STUDY INTRODUCTION
This is the introduction you were given at the start of the study. Every step refers back to it:
{{study_introduction}}"""

PERSONA_TURN_TEMPLATE = """YOUR PERSONA
You are {{persona}}. You are taking part in a psychology study on cognitive processes, and you answer every step of it as this person."""

STEP_TURN_TEMPLATE = """CURRENT STEP: {{step_title}}
{{step_instructions}}"""


def render_template(template: str, **values) -> str:
    """
    Fill a prompt template's {{name}} placeholders.

    Only the names passed in are replaced, so a placeholder the caller does
    not supply, and any other braces, reach the model exactly as written.
    """
    text = template
    for name, value in values.items():
        text = text.replace("{{" + name + "}}", str(value))
    return text


def get_study_introduction_turn(study_introduction: str = "",
                                template: str = STUDY_INTRODUCTION_TURN_TEMPLATE) -> str:
    """
    Build the user turn that gives the participant the study introduction.

    Sent once, before the persona, as a turn of its own: it is the same for
    every persona in a run, so together with the system prompt it forms the
    prefix the run's prompt cache holds.

    Args:
        study_introduction: The participant-facing study introduction. This is
            the researcher's setup - the scenario, task or brief the steps
            refer back to - so without it the steps ask about material the
            participant was never given.
        template: The turn's template (STUDY_INTRODUCTION_TURN_TEMPLATE or
            the experiment's own version of it)

    Returns:
        str: The introduction turn, or "" when there is no introduction
    """
    if not (study_introduction and study_introduction.strip()):
        return ""
    return render_template(template, study_introduction=study_introduction.strip())


def get_persona_block(persona_str: str, template: str = PERSONA_TURN_TEMPLATE) -> str:
    """
    Build the block that tells the model who it is.

    Sent once, at the top of the first step's user turn.

    Args:
        persona_str: String representation of the persona
        template: The block's template (PERSONA_TURN_TEMPLATE or the
            experiment's own version of it)

    Returns:
        str: The persona block, ending in a blank line
    """
    return render_template(template, persona=persona_str).rstrip() + "\n\n"


def get_step_turn(col_name: str, instructions: str, template: str = STEP_TURN_TEMPLATE) -> str:
    """
    Build the user turn that sets one step.

    The answering rules live in PARTICIPANT_SYSTEM_PROMPT, stated once. The
    turn carries only the step itself, because it stays in the conversation
    and is resent on every later step of the path.

    Args:
        col_name: Name of the current column/step
        instructions: Instructions for this step
        template: The turn's template (STEP_TURN_TEMPLATE or the
            experiment's own version of it)

    Returns:
        str: The step turn
    """
    return render_template(template, step_title=col_name, step_instructions=instructions)


def parse_range(range_str, default=(0.0, 10.0)):
    """
    Read "min - max" off a measure, falling back when it can't be parsed.

    Measures written by hand, or imported from a paper, don't always carry a
    well-formed range; the evaluator has always defaulted rather than failed,
    and the scale prompt does the same.

    Args:
        range_str: The measure's range string, e.g. "1 - 7"
        default: What to use when the string can't be read

    Returns:
        tuple: (min_val, max_val) as floats
    """
    try:
        text = str(range_str)
        if ' - ' in text:
            min_val, max_val = map(float, text.split(' - '))
        elif '-' in text:
            min_val, max_val = map(float, text.split('-'))
        else:
            return default
        return min_val, max_val
    except Exception:
        return default


def format_anchor_points(measure) -> str:
    """
    The answers a persona can choose between, one per line.

    Args:
        measure: A measure dict with 'desiredValues'

    Returns:
        str: The anchor list, or an empty string when the measure has none.
    """
    anchors = (measure or {}).get('desiredValues') or []
    if not anchors:
        return ""

    lines = ""
    for anchor in anchors:
        lines += f"  - {anchor.get('value')} = {anchor.get('label')}\n"
    return lines


def get_scale_turn(
    measure_title: str,
    instructions: str,
    citation: str,
    anchor_block: str,
    items: list
) -> str:
    """
    Build the user turn that puts a scale (a measure node) to the persona.

    Args:
        measure_title: The name of the measure being administered
        instructions: How the measure should be applied
        citation: Where the measure comes from, if recorded
        anchor_block: The response options, from format_anchor_points
        items: The questions to answer, as strings

    Returns:
        str: The questionnaire turn
    """
    block = f"QUESTIONNAIRE: {str.upper(measure_title)}\n"
    if instructions:
        block += f"{instructions}\n"
    if citation:
        block += f"(Adapted from {citation})\n"

    block += "\nAnswer each item using one of these response options:\n"
    block += anchor_block if anchor_block else "  - any whole number on the scale\n"

    block += "\nItems:\n"
    for position, item in enumerate(items, start=1):
        block += f"{position}. {item}\n"

    # The questionnaire rules travel with the questionnaire rather than in
    # the system prompt, which is resent on every call of every path.
    block += (
        "\nAnswer every item now, as your persona, once each and in order. For "
        "each one give the item exactly as written above and the number of the "
        "one response option you chose - never a value that is not an option, "
        "a range or a half step. Do not explain your answers or add an overall "
        "score."
    )

    return block


# User prompt for evaluation (from utils/evaluate.py - process_row)
def get_evaluation_step_prompt(measures: str, step_label: str, step_instructions: str,
                               step_measures_list: str) -> str:
    """
    Generate the part of the evaluation request that describes one step.

    It is the same for every persona scored on that step, so it is sent as its
    own user turn right after EVALUATION_SYSTEM_PROMPT, and the two together
    are stored as the step's explicit prompt cache. The persona's response
    follows in a separate turn (get_evaluation_user_prompt).

    Args:
        measures: Formatted measure descriptions, ranges and reference points
        step_label: Title/label of the step being evaluated
        step_instructions: Instructions for the step
        step_measures_list: Numbered list of measures to evaluate

    Returns:
        str: The step turn
    """
    return f"""# Measures used for evaluation
{measures}

Step Title: {step_label}

Step Instructions: {step_instructions}

Measures to use for evaluation:
{step_measures_list}"""


def get_evaluation_user_prompt(step_output: str) -> str:
    """
    Generate the turn that carries one persona's response to be scored.

    Follows get_evaluation_step_prompt, which sets out the step and measures.

    Args:
        step_output: The actual response/output for that step

    Returns:
        str: Formatted user prompt for evaluation
    """
    return f"""Output/Response: {step_output}

Please evaluate this response against the measures defined for this step. Provide scores that accurately reflect the quality of the response relative to the step instructions and measure criteria. Use the full range of scores available - do not default to middle values."""


def get_evaluation_rubric_prompt(step_sections: list) -> str:
    """
    Generate the turn that sets out the measures of every scored step.

    Used when a run's evaluation is cached as a whole: this turn, after
    EVALUATION_SYSTEM_PROMPT, is the same for every evaluation in the run, so
    the two together are stored once and each request only names the step and
    carries the response (get_evaluation_request_prompt).

    Args:
        step_sections: (step_label, step_instructions, measures) per scored
            step, in study order; measures as formatted for
            get_evaluation_step_prompt

    Returns:
        str: The rubric turn
    """
    blocks = [
        f"## Step: {label}\n\nStep Instructions: {instructions}\n\nMeasures for this step:\n{measures}"
        for label, instructions, measures in step_sections
    ]
    return (
        "# Measures used for evaluation\n"
        "These are the measures for every step of this study. Each request names "
        "one step and lists the measures to score for it. Score only those, using "
        "that step's definitions, ranges and reference points below - a measure "
        "title can appear under more than one step with different definitions.\n\n"
        + "\n\n".join(blocks)
    )


def get_evaluation_request_prompt(step_label: str, step_measures_list: str,
                                  step_output: str) -> str:
    """
    Generate the turn that asks for one response to be scored, when the
    measures were set out up front by get_evaluation_rubric_prompt.

    Args:
        step_label: Title/label of the step being evaluated
        step_measures_list: Numbered list of that step's measures, in the
            order the scores must come back
        step_output: The actual response/output for that step

    Returns:
        str: The request turn
    """
    return f"""Step to evaluate: {step_label}

Measures to use for evaluation (score them in this order, using the definitions given for step "{step_label}"):
{step_measures_list}
Output/Response: {step_output}

Please evaluate this response against the measures defined for this step. Provide scores that accurately reflect the quality of the response relative to the step instructions and measure criteria. Use the full range of scores available - do not default to middle values."""


# User prompt for extracting studies from a PDF (from app.py - ParsePDF)
def get_parse_pdf_user_prompt(filename: str = '') -> str:
    """
    Generate the user prompt that accompanies the uploaded PDF.

    Args:
        filename: Optional name of the uploaded file, used as weak context only

    Returns:
        str: Formatted user prompt
    """
    prompt = "Read the attached research document and extract every empirical study it reports."

    if filename and filename.strip():
        prompt += f"\n\nUploaded file name: {filename.strip()}"

    prompt += (
        "\n\nReturn the studies as JSON in the exact structure described in your instructions. "
        "Return only the JSON object - no markdown fences and no commentary."
    )

    return prompt



# ============================================================================
# EDITABLE PROMPTS
# ============================================================================
#
# The prompts a researcher can see and rewrite for one experiment, from the
# simulation page (GET /api/prompts serves this list to prefill the editor).
# An experiment stores only the ones it changed, under experiment_data.prompts
# keyed by the ids below; resolve_prompts fills in the rest from the defaults.
#
# The questionnaire turn and the evaluator's per-request turns are not here:
# they carry the structure the answers are parsed back out of.

# A pasted-in prompt longer than this is cut off. It is far above any real
# prompt and keeps one request from becoming a very expensive one.
MAX_PROMPT_CHARS = 20000

EDITABLE_PROMPTS = [
    {
        "id": "participant_system",
        "group": "participant",
        "role": "system",
        "label": "Participant system prompt",
        "description": (
            "Sets up the model as one participant. Sent at the start of every "
            "persona's conversation and applies to every step."
        ),
        "default": PARTICIPANT_SYSTEM_PROMPT,
        "variables": [],
    },
    {
        "id": "study_introduction_turn",
        "group": "participant",
        "role": "user",
        "label": "Study introduction",
        "description": (
            "The first user message, sent before the persona. Left out "
            "entirely when the study has no introduction."
        ),
        "default": STUDY_INTRODUCTION_TURN_TEMPLATE,
        "variables": [
            {"name": "study_introduction", "description": "The study introduction you wrote", "required": True},
        ],
    },
    {
        "id": "persona_turn",
        "group": "participant",
        "role": "user",
        "label": "Persona",
        "description": (
            "Tells the model who it is. Sent once, at the top of the first "
            "step's message."
        ),
        "default": PERSONA_TURN_TEMPLATE,
        "variables": [
            {"name": "persona", "description": "The persona's attributes, e.g. \"a person with Age: 42, Gender: Female\"", "required": True},
        ],
    },
    {
        "id": "step_turn",
        "group": "participant",
        "role": "user",
        "label": "Step",
        "description": (
            "Sent for each step on the persona's path. The model's answer to "
            "it is the response recorded for that step."
        ),
        "default": STEP_TURN_TEMPLATE,
        "variables": [
            {"name": "step_title", "description": "The step's title", "required": False},
            {"name": "step_instructions", "description": "The step's instructions", "required": True},
        ],
    },
    {
        "id": "evaluation_system",
        "group": "evaluator",
        "role": "system",
        "label": "Evaluator system prompt",
        "description": (
            "Instructs the rater that scores each response against the step's "
            "measures. The measures and the response follow in user messages."
        ),
        "default": EVALUATION_SYSTEM_PROMPT,
        "variables": [],
    },
]

DEFAULT_PROMPTS = {prompt["id"]: prompt["default"] for prompt in EDITABLE_PROMPTS}


def resolve_prompts(overrides=None) -> dict:
    """
    The prompts one run uses: the experiment's own versions where it has
    them, the defaults everywhere else.

    A blank or non-string override counts as unset, so clearing a prompt in
    the editor can never send the model an empty system prompt.

    Args:
        overrides: experiment_data.prompts, {prompt id: text}, or None

    Returns:
        dict: {prompt id: text} for every id in EDITABLE_PROMPTS
    """
    resolved = dict(DEFAULT_PROMPTS)
    if not isinstance(overrides, dict):
        return resolved
    for prompt_id in resolved:
        text = overrides.get(prompt_id)
        if isinstance(text, str) and text.strip():
            resolved[prompt_id] = text[:MAX_PROMPT_CHARS]
    return resolved


def customized_prompt_ids(resolved: dict) -> list:
    """The ids of the prompts in `resolved` that differ from the defaults."""
    return [pid for pid, text in resolved.items() if text != DEFAULT_PROMPTS.get(pid)]
