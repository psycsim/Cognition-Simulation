"""
Runs a simulation: routes each persona down its own path through the step graph
and collects an LLM response for every step on that path.

This module holds the run mechanics only. The prompt text it sends lives in
utils/prompts.py alongside every other prompt in the backend.
"""

import pandas as pd
import concurrent.futures

from langchain_core.messages import SystemMessage, HumanMessage, AIMessage

from .llm import (
    invoke_structured,
    create_prompt_cache,
    delete_prompt_cache,
    BaseResponse,
    EvaluationMetrics,
)
from .graph import assign_persona_paths, is_measure_step, measure_items
from .prompts import (
    resolve_prompts,
    format_anchor_points,
    get_study_introduction_turn,
    get_persona_block,
    get_step_turn,
    get_scale_turn,
)


def _snap_to_anchor(raw, legal_values):
    """
    Pull an answer onto one of the scale's anchor points.

    The model is asked for one of the values it was given, but nothing stops
    it returning 3.5 or a string; the nearest legal answer is the honest
    reading of what it meant.
    """
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not legal_values:
        return value
    return min(legal_values, key=lambda option: abs(option - value))


def _match_scale_answers(items, anchors, parsed):
    """
    Line a scale's answers up with its items, one value each.

    The model can answer out of order, skip an item or repeat one, so answers
    are matched on the item text first and fall back to position. An item with
    no usable answer comes back as None rather than borrowing its neighbour's.

    Returns:
        list: (item_text, value, anchor_label) per item, in the order asked.
    """
    legal_values = []
    label_of = {}
    for anchor in anchors or []:
        try:
            value = float(anchor.get('value'))
        except (TypeError, ValueError):
            continue
        legal_values.append(value)
        label_of[value] = str(anchor.get('label') or '')

    metrics = list(getattr(parsed, 'metric', None) or []) if parsed else []
    scores = list(getattr(parsed, 'score', None) or []) if parsed else []

    by_text = {}
    for idx, name in enumerate(metrics):
        if idx < len(scores):
            by_text.setdefault(str(name).strip().lower(), scores[idx])

    answers = []
    for idx, item in enumerate(items):
        raw = by_text.get(item.strip().lower())
        if raw is None and idx < len(scores):
            raw = scores[idx]
        value = _snap_to_anchor(raw, legal_values)
        answers.append((item, value, label_of.get(value, '') if value is not None else ''))
    return answers


def _format_scale_summary(answers):
    """The persona's answers as one readable line, for the Responses sheet."""
    parts = []
    for item, value, label in answers:
        if value is None:
            parts.append(f"{item}: no answer")
            continue
        shown = int(value) if float(value).is_integer() else value
        parts.append(f"{item}: {shown}" + (f" ({label})" if label else ""))
    return "; ".join(parts)


def resolve_temperature(value, default=0.5):
    """
    Return a step's temperature as a 0-1 fraction.

    Steps are saved as a fraction (the editor's 1-100 slider is divided by 100
    before storage), so the value is used as-is. Anything above 1 is read as a
    step that was saved on the raw slider scale.
    """
    try:
        temperature = float(value)
    except (TypeError, ValueError):
        return default

    if temperature != temperature:  # NaN
        return default
    if temperature > 1.0:
        temperature = temperature / 100.0

    return max(0.0, min(1.0, temperature))


def persona_dict_to_string(persona):
    """
    Convert a persona dictionary to a readable string format.
    
    Args:
        persona (dict or str): The persona data to convert
    
    Returns:
        str: A formatted string representation of the persona
    
    Example:
        Input: {'Age': '42', 'Nationality (UK)': 'Northern Ireland', 'First Language': 'Somali'}
        Output: "a person with Age: 42, Nationality (UK): Northern Ireland, First Language: Somali"
    """
    if isinstance(persona, str):
        return persona
    
    if isinstance(persona, dict):
        # Create a readable string from the dictionary
        attributes = ", ".join([f"{key}: {value}" for key, value in persona.items()])
        return f"a person with {attributes}"
    
    return str(persona)


def build_shared_prefix(system_prompt, study_introduction="", prompts=None):
    """
    The messages every persona's conversation in a run starts with.

    They are identical across personas, so the run stores them once as an
    explicit prompt cache and each request reads them at the cached rate.

    `prompts` is the run's resolve_prompts() result; None means the defaults.
    """
    prompts = prompts or resolve_prompts()
    prefix = [SystemMessage(content=system_prompt)]
    intro_turn = get_study_introduction_turn(
        study_introduction, prompts['study_introduction_turn']
    )
    if intro_turn:
        prefix.append(HumanMessage(content=intro_turn))
    return prefix


def process_row_with_chat(row_idx, df, prompt, model_name, system_prompt, persona,
                          path_step_ids=None, steps_by_id=None, study_introduction="",
                          prompt_cache=None, prompts=None):
    """
    Run one persona through its path as a single multi-turn conversation.

    Under a branching design each persona travels exactly one path through the
    graph, so this only runs the steps on that persona's path. Columns for
    steps the persona never reached are left blank.

    Each step is a user turn and each answer a model turn, and earlier turns
    are never rewritten, so every request is the previous request plus one
    answer and one new step. The conversation opens with the run's shared
    prefix (build_shared_prefix); when the run has cached it, every request
    reads that part at the cached rate.

    Args:
        row_idx (int): Index of the row to process
        df (pd.DataFrame): DataFrame containing the data to process
        prompt (list): List containing prompt configuration and steps
        model_name (str): LLM model identifier (e.g. "gemini-2.0-flash")
        system_prompt (str): System-level instructions for the AI model. Must
            be the same for every step, or the cached prefix breaks.
        persona (dict or str): The persona to use for this row (can be dict or string)
        path_step_ids (list): Ids of the steps this persona travels, in order
        steps_by_id (dict): Step id -> step dict
        study_introduction (str): Participant-facing study introduction, stated
            once at the top of the conversation
        prompt_cache (PromptCache, optional): The run's cache of the shared
            prefix, from create_prompt_cache. None sends requests uncached.
        prompts (dict, optional): The run's turn templates, from
            resolve_prompts. None uses the defaults.

    Returns:
        tuple: (row_data, tokens_dict) where:
            - row_data (dict): Processed response data for the row
            - tokens_dict (dict): Token usage statistics
    """
    # Convert persona to string if it's a dictionary
    persona_str = persona_dict_to_string(persona)

    # Initialize row data based on whether seed column exists
    if "seed" in df.columns:
        row_data = {'seed': df.iloc[row_idx]['seed']}
    else:
        row_data = {}

    # Every step column starts blank; only the ones on this persona's path are
    # filled in. Blank cells are what tell the Excel report and the analysis
    # page that this persona was routed down a different branch.
    for col_name in df.columns:
        if col_name != 'seed':
            row_data[col_name] = ""

    steps_by_id = steps_by_id or {}
    path_step_ids = path_step_ids or []

    # The conversation so far. It opens with the run's shared prefix (system
    # prompt and study introduction), then the persona leads the first step's
    # user turn; after that each step adds one user turn and its answer one
    # model turn.
    prompts = prompts or resolve_prompts()
    conversation = build_shared_prefix(system_prompt, study_introduction, prompts)
    opening = get_persona_block(persona_str, prompts['persona_turn'])

    # Initialize token usage tracking
    tokens_dict = {
        'prompt_tokens': 0,
        'response_tokens': 0,
        'total_tokens': 0,
        'cached_tokens': 0,
    }

    def ask(turn_text, schema, temperature):
        """Send one turn on this persona's conversation and count its tokens."""
        nonlocal opening
        conversation.append(HumanMessage(content=opening + turn_text))
        opening = ""
        parsed, usage = invoke_structured(
            model_name, schema, conversation, temperature=temperature,
            cache=prompt_cache,
        )
        tokens_dict['prompt_tokens'] += usage['input_tokens']
        tokens_dict['response_tokens'] += usage['output_tokens']
        tokens_dict['total_tokens'] += usage['total_tokens']
        tokens_dict['cached_tokens'] += usage['cached_tokens']
        return parsed

    def remember(answer_text):
        """Record the answer as this persona's model turn."""
        # Gemini rejects an empty model turn, so a blank answer is marked.
        conversation.append(AIMessage(content=answer_text or "(no answer)"))

    # Answers to the scales on this path, keyed "{label}_{item}". Carried out
    # of here on a non-column key so the DataFrame still has exactly one column
    # per step.
    scale_answers = {}

    # Walk this persona's own path through the graph
    for step_id in path_step_ids:
        matching_step = steps_by_id.get(step_id)
        if not matching_step:
            continue

        col_name = matching_step['label']
        instructions = matching_step['instructions']
        temperature = resolve_temperature(matching_step.get('temperature'))

        # A measure node puts a scale to the persona rather than asking it to
        # do something in its own words: one answer per item, and those
        # answers stay in the conversation the later steps are conditioned on.
        if is_measure_step(matching_step):
            measure = (matching_step.get('measures') or [{}])[0] or {}
            items = measure_items(matching_step)
            if not items:
                # Nothing to ask - validation already reported this.
                continue

            parsed = ask(
                get_scale_turn(
                    col_name,
                    instructions,
                    str(measure.get('citation') or ''),
                    format_anchor_points(measure),
                    items,
                ),
                EvaluationMetrics,
                temperature,
            )

            answers = _match_scale_answers(items, measure.get('desiredValues'), parsed)
            summary = _format_scale_summary(answers)

            row_data[col_name] = summary
            for item, value, _label in answers:
                scale_answers[f"{col_name}_{item}"] = value
            remember(summary)
            continue

        parsed = ask(
            get_step_turn(col_name, instructions, prompts['step_turn']),
            BaseResponse, temperature,
        )

        if parsed is not None:
            response = parsed.response
        else:
            response = "Error processing row ignore in simulation"

        row_data[col_name] = response
        remember(response)

    # Add persona information to the row data (store the original persona, not the string version)
    row_data['persona'] = persona
    row_data['__scale'] = scale_answers

    return row_data, tokens_dict


def cache_usage_entry(cache_cost):
    """A token-usage entry for a prompt cache's own write and storage."""
    return {
        'prompt_tokens': cache_cost['write_tokens'],
        'response_tokens': 0,
        'total_tokens': cache_cost['write_tokens'],
        'cached_tokens': 0,
        'cache_storage_token_seconds': cache_cost['storage_token_seconds'],
    }


def baseline_prompt(prompt, model_name, sample=None, progress_callback=None,
                    parents=None, children=None):
    """
    Process multiple rows in parallel using threading and combine results into a DataFrame.

    Args:
        prompt (list): List containing prompt configuration including seed, steps, and iterations
        model_name (str): LLM model identifier (e.g. "gemini-2.0-flash")
        sample (dict): Sample data containing persona array (list of 10 persona dicts)
        progress_callback (callable, optional): Called after each row completes for progress tracking
        parents (dict): Step id -> parent ids, from normalize_graph
        children (dict): Step id -> child ids, from normalize_graph

    Returns:
        tuple: (final_df, tokens_ls) where:
            - final_df (pd.DataFrame): DataFrame containing all processed responses
            - tokens_ls (list): List of token usage dictionaries for each row
    """
    # The experiment's own prompts where the researcher rewrote them, the
    # defaults everywhere else. The system prompt is shared by steps and
    # scales, and is the same for every request of the run.
    prompts = resolve_prompts(prompt.get('prompts'))
    system_prompt = prompts['participant_system']

    seed = prompt['seed']
    iterations = prompt['iters']
    # The researcher's setup for the participant. The steps refer back to it,
    # so it has to reach the model or they ask about material nobody was given.
    # Older records store it under 'introduction', as the loader on the
    # simulation page also allows for.
    study_introduction = prompt.get('study_introduction') or prompt.get('introduction') or ''

    # Get the persona array from the sample (should be a list of 10 persona dicts)
    sample_persona_array = sample.get('persona', []) if sample else []
    
    # If persona is not an array or is empty, create default personas
    if not isinstance(sample_persona_array, list) or len(sample_persona_array) == 0:
        sample_persona_array = [{}] * iterations
    
    # Ensure we have enough personas for the iterations (should always be 10)
    selected_personas = sample_persona_array[:iterations]
    
    # If we don't have enough personas, repeat the last one or use empty dict
    while len(selected_personas) < iterations:
        selected_personas.append(sample_persona_array[-1] if sample_persona_array else {})

    # Steps arrive already normalized and topologically ordered, so array order
    # still defines column order.
    steps = prompt['steps']
    step_parents = parents or {}
    step_children = children or {}

    repeated_steps = {}
    cols = []

    # First pass: count occurrences of each label
    for step in steps:
        label = step['label']
        repeated_steps[label] = repeated_steps.get(label, 0) + 1

    # Second pass: create unique labels and update steps
    label_counts = {}
    for i, step in enumerate(steps):
        original_label = step['label']
        if repeated_steps[original_label] > 1:
            # This label appears multiple times, need to make it unique
            label_counts[original_label] = label_counts.get(original_label, 0) + 1
            unique_label = f"{original_label}_{label_counts[original_label]}"
            step['label'] = unique_label
            cols.append(unique_label)
        else:
            # This label appears only once, keep as is
            cols.append(original_label)

    # Route each persona down its own path through the branching graph.
    step_lookup = {step['id']: step for step in steps}
    persona_paths = assign_persona_paths(steps, step_parents, step_children, iterations)

    # Add seed column if specified
    if seed != "no-seed":
        cols.insert(0, "seed")

    # Initialize DataFrame
    df = pd.DataFrame(columns=cols)

    # Create rows based on iteration count
    for i in range(iterations):
        if seed != "no-seed":
            new_row = {'seed': seed}
            # Special handling for problem representation column
            for col in cols:
                if col == "problem or task representation":
                    new_row[col] = seed
        else:
            new_row = {}

        df = pd.concat([df, pd.DataFrame([new_row])], ignore_index=True)

    # Every persona's conversation opens with the same system prompt and study
    # introduction. Store that once as a prompt cache when it is long enough
    # to qualify; otherwise create_prompt_cache returns None and requests go
    # uncached.
    total_requests = sum(len(persona_paths.get(i, [])) for i in range(iterations))
    prompt_cache = create_prompt_cache(
        model_name,
        build_shared_prefix(system_prompt, study_introduction, prompts),
        expected_uses=total_requests,
    )

    # Process rows in parallel
    results = []
    tokens_ls = []
    try:
        with concurrent.futures.ThreadPoolExecutor() as executor:
            futures = {
                executor.submit(
                    process_row_with_chat, row_idx, df, prompt, model_name, system_prompt,
                    selected_personas[row_idx], persona_paths.get(row_idx, []), step_lookup,
                    study_introduction, prompt_cache, prompts
                ): row_idx
                for row_idx in range(df.shape[0])
            }

            for future in concurrent.futures.as_completed(futures):
                try:
                    row_data, tokens_dict = future.result()
                    results.append(row_data)
                    tokens_ls.append(tokens_dict)
                    if progress_callback:
                        progress_callback()
                except Exception:
                    pass
    finally:
        cache_cost = delete_prompt_cache(prompt_cache)

    # The cache's own write and storage are billed on top of the requests
    # that read it, so they are reported as one more usage entry.
    if prompt_cache is not None:
        tokens_ls.append(cache_usage_entry(cache_cost))

    # Lift the scale answers off before the frame is built, in the same order
    # the rows were collected, so scale_answers[i] belongs to row i whichever
    # order the threads happened to finish in.
    scale_answers = [row.pop('__scale', {}) or {} for row in results]

    # Convert results to DataFrame
    final_df = pd.DataFrame(results)
    
    # Reorder columns to make persona the first column
    if 'persona' in final_df.columns:
        cols = ['persona'] + [col for col in final_df.columns if col != 'persona']
        final_df = final_df[cols]

    return final_df, tokens_ls, scale_answers
