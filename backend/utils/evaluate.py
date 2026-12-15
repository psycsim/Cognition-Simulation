"""
This module provides functionality for evaluating AI model responses using both Gemini and GPT-4 models.
It includes utilities for processing evaluation results and generating Excel reports with detailed metrics.
"""

import pandas as pd
import concurrent.futures
import os
from datetime import datetime
from supabase import create_client, Client

from langchain_core.messages import SystemMessage, HumanMessage

from .llm import (
    invoke_structured,
    create_prompt_cache,
    delete_prompt_cache,
    EvaluationMetrics,
    get_llm,
    DEFAULT_MODEL,
)
from .graph import is_measure_step, measure_items
from .summary_sheet import write_summary_sheet
from .prompts import (
    get_persona_generation_user_prompt,
    EVALUATION_SYSTEM_PROMPT,
    get_evaluation_step_prompt,
    get_evaluation_user_prompt,
    get_evaluation_rubric_prompt,
    get_evaluation_request_prompt,
    parse_range
)


def generate_persona_from_attributes(sample, key_g, supabase_client=None):
    """
    Generate a persona using Gemini based on sample attributes when persona is 'NA'.
    
    Args:
        sample (dict): Sample data containing attributes and persona
        key_g (str): Gemini API key
        supabase_client: Supabase client for database updates
        
    Returns:
        str: Generated persona or original persona if not 'NA'
    """
    # Check if persona is 'NA'
    if sample.get('persona', '').upper() != 'NA':
        return sample.get('persona', '')
    
    # Extract attributes for persona generation
    attributes = sample.get('attributes', [])
    
    # Build attributes description for the prompt
    attributes_text = ""
    for attr in attributes:
        label = attr.get('label', '')
        category = attr.get('category', '')
        values = attr.get('values', [])
        if values:
            values_str = ', '.join(values)
            attributes_text += f"- {label} ({category}): {values_str}\n"
    
    # Create prompt for persona generation
    persona_prompt = get_persona_generation_user_prompt(attributes_text)

    try:
        llm = get_llm(DEFAULT_MODEL, temperature=0.7)
        response = llm.invoke([HumanMessage(content=persona_prompt)])
        generated_persona = response.content.strip()

        # Update the sample in the database if supabase client is provided
        if supabase_client and generated_persona:
            try:
                supabase_client.table("samples").update({
                    "persona": generated_persona
                }).eq("id", sample.get('id')).execute()
            except Exception:
                pass
        
        return generated_persona
        
    except Exception:
        return sample.get('persona', '')




def dataframe_to_excel(df_response, df_gemini, steps=None, summary_spec=None):
    """
    Converts evaluation results into an Excel file with multiple sheets.
    
    Args:
        df_response (pd.DataFrame): Original response dataframe
        df_gemini (pd.DataFrame): Gemini evaluation results
        steps (list): List of step dictionaries containing 'label' and 'instructions' keys
        summary_spec (dict): Run details for the Summary sheet (see write_summary_sheet)
        
    Returns:
        str: Filename of the generated Excel file
    """
    timestamp = datetime.now().strftime("%Y%m%d%H%M%S")
    fn = f'multiple_sheets_{timestamp}.xlsx'

    with pd.ExcelWriter(fn, engine='openpyxl') as writer:
        # The full spec the run used - sample, measures and steps - goes
        # first, since samples and measures can be edited after the run.
        if steps or summary_spec:
            write_summary_sheet(writer.book, {**(summary_spec or {}), 'steps': steps or []})

        # Determine sort order based on persona "number" field
        sort_indices = None
        if 'persona' in df_response.columns:
            # Extract persona numbers and create sort order
            persona_numbers = []
            for idx in range(len(df_response)):
                persona = df_response.iloc[idx]['persona']
                if isinstance(persona, dict) and 'number' in persona:
                    persona_numbers.append((idx, persona['number']))
                else:
                    # If no number field, use index + 1 as fallback
                    persona_numbers.append((idx, idx + 1))
            
            # Sort by number and get the sorted indices
            persona_numbers.sort(key=lambda x: x[1])
            sort_indices = [x[0] for x in persona_numbers]
        
        # Sort dataframes by persona number order
        if sort_indices:
            df_response_sorted = df_response.iloc[sort_indices].reset_index(drop=True)
            if not df_gemini.empty and len(df_gemini) == len(df_response):
                df_gemini_sorted = df_gemini.iloc[sort_indices].reset_index(drop=True)
            else:
                df_gemini_sorted = df_gemini.copy()
        else:
            df_response_sorted = df_response.copy()
            df_gemini_sorted = df_gemini.copy()
        
        # Create Personas sheet
        personas_data = []
        all_keys = set()
        
        if 'persona' in df_response_sorted.columns:
            # First pass: collect all unique keys from all personas (excluding 'number')
            for idx in range(len(df_response_sorted)):
                persona = df_response_sorted.iloc[idx]['persona']
                if isinstance(persona, dict):
                    # Collect all keys except 'number' since we'll remove it from display
                    keys = {k for k in persona.keys() if k != 'number'}
                    all_keys.update(keys)
            
            # Second pass: build rows with all columns
            for idx in range(len(df_response_sorted)):
                persona = df_response_sorted.iloc[idx]['persona']
                row = {'ID': idx + 1}
                
                if isinstance(persona, dict):
                    # Add each attribute as its own column (excluding 'number')
                    for key in all_keys:
                        row[key] = persona.get(key, 'N/A')
                else:
                    # If persona is not a dict, put it in a single column
                    row['Persona'] = str(persona) if persona else 'N/A'
                
                personas_data.append(row)
        
        if personas_data:
            # Ensure consistent column order: ID first, then sorted attribute keys (excluding 'number')
            if all_keys:
                column_order = ['ID'] + sorted(all_keys)
                personas_df = pd.DataFrame(personas_data)
                # Reorder columns to match desired order
                personas_df = personas_df.reindex(columns=column_order, fill_value='N/A')
            else:
                personas_df = pd.DataFrame(personas_data)
            personas_df.to_excel(writer, sheet_name='Personas', index=False)
        
        # Add ID column to responses sheet (1-10, matching persona index)
        # Remove persona column from Responses sheet (it's in Personas sheet)
        df_response_with_id = df_response_sorted.copy()
        if 'persona' in df_response_with_id.columns:
            df_response_with_id = df_response_with_id.drop(columns=['persona'])
        df_response_with_id.insert(0, 'ID', range(1, len(df_response_sorted) + 1))
        df_response_with_id.to_excel(writer, sheet_name='Responses', index=False)
        
        # Add ID column to metrics sheet (1-10, matching persona index)
        # Unwrap single-element list cells so numbers display without brackets
        if not df_gemini_sorted.empty:
            df_gemini_with_id = df_gemini_sorted.copy()
            df_gemini_with_id.insert(0, 'ID', range(1, len(df_gemini_sorted) + 1))
            for col in df_gemini_with_id.columns:
                if col == 'ID':
                    continue
                # An empty list means the persona never reached that step, so
                # leave the cell blank rather than writing "[]".
                df_gemini_with_id[col] = df_gemini_with_id[col].apply(
                    lambda x: (x[0] if len(x) > 0 else None) if isinstance(x, list) else x
                )
            df_gemini_with_id.to_excel(writer, sheet_name='Metrics', index=False)
    
    return fn


def _format_measures(step):
    """A step's measures as the rater sees them: definition, range, anchors."""
    measures = ""
    for measure in step.get('measures', []):
        min_val, max_val = parse_range(measure['range'])

        measures += f"\n### {measure['title']}\n"
        measures += f"**Description:** {measure['description']}\n"
        measures += f"**Range:** {measure['range']} (minimum: {min_val}, maximum: {max_val})\n"
        if measure.get('desiredValues'):
            measures += f"**Scoring Reference Points:**\n"
            for desiredValue in measure['desiredValues']:
                measures += f"  - {desiredValue['label']}: Use value {desiredValue['value']} as an anchor point for this quality level\n"
        else:
            measures += f"**Scoring:** Use the full range from {min_val} to {max_val} based on quality\n"
    return measures


def _format_measures_list(step):
    """The step's measure titles, numbered in the order scores come back."""
    return "".join(
        f"{idx + 1}. {measure['title']}\n" for idx, measure in enumerate(step.get('measures', []))
    )


def build_step_prefix(step_label, step):
    """
    The messages an uncached evaluation of one step starts with: the rubric
    and that step's measures only. The response follows in its own turn.
    """
    return [
        SystemMessage(content=EVALUATION_SYSTEM_PROMPT),
        HumanMessage(content=get_evaluation_step_prompt(
            _format_measures(step), step_label, step.get('instructions', ''),
            _format_measures_list(step),
        )),
    ]


def _scored_steps(steps):
    """(label, step) for each step whose responses the rater scores."""
    scored = []
    for step_idx, step in enumerate(steps or []):
        if is_measure_step(step) or not step.get('measures'):
            continue
        scored.append((step.get('label', f'Step_{step_idx + 1}'), step))
    return scored


def build_rubric_prefix(steps):
    """
    The messages every evaluation in a run starts with when the run's
    evaluation is cached as a whole: the rubric and every scored step's
    measures. Each request then only names its step and carries the response.
    """
    sections = [
        (label, step.get('instructions', ''), _format_measures(step))
        for label, step in _scored_steps(steps)
    ]
    return [
        SystemMessage(content=EVALUATION_SYSTEM_PROMPT),
        HumanMessage(content=get_evaluation_rubric_prompt(sections)),
    ]


def _is_blank(value):
    """A cell with nothing to score: the persona never reached that step."""
    return (
        value is None
        or (isinstance(value, float) and pd.isna(value))
        or (isinstance(value, str) and value.strip() == "")
    )


def process_row(row_idx, df_row, steps, model_name, progress_callback=None, scale_answers=None,
                rubric_cache=None, rubric_prefix=None):
    """
    Processes a single row by evaluating responses using Gemini model.
    
    Args:
        row_idx (int): Index of the row being processed
        df_row (pd.Series): Row of data to evaluate
        steps (list): List of step dictionaries containing measures
        model_name (str): LLM model identifier (e.g. "gemini-2.0-flash")
        progress_callback (callable, optional): Called after each column completes for progress tracking
        scale_answers (dict, optional): This persona's own answers to the
            measure nodes it passed through, keyed "{step_label}_{item}".
            Those are taken as given - the evaluator rates what a persona
            produced, never the persona itself.
        rubric_cache (PromptCache, optional): The run's cache of
            rubric_prefix. When given, each request is rubric_prefix plus a
            turn naming the step; otherwise each request carries only its own
            step's measures (build_step_prefix) and goes uncached.
        rubric_prefix (list, optional): build_rubric_prefix(steps), the
            messages rubric_cache holds.

    Returns:
        tuple: Contains:
            - dict: Gemini evaluation scores
            - dict: Token usage statistics
    """

    scale_answers = scale_answers or {}
    row_scores = {}
    all_token_usage = {
        'gemini_prompt_tokens': 0,
        'gemini_response_tokens': 0,
        'gemini_total_tokens': 0,
        'gemini_cached_tokens': 0,
    }

    # Initialize row_scores with all possible metrics
    if steps:
        for step_idx, step in enumerate(steps):
            step_label = step.get('label', f'Step_{step_idx + 1}')
            # A measure node scores one column per item - the answers are the
            # persona's own, not a rating of what it wrote.
            if is_measure_step(step):
                for item in measure_items(step):
                    row_scores[f"{step_label}_{item}"] = []
                continue
            measures = step.get('measures', [])
            for measure in measures:
                step_metric_name = f"{step_label}_{measure.get('title', '')}"
                row_scores[step_metric_name] = []
    
    # Match columns to steps by label rather than by position: under a
    # branching design a persona only fills the columns on its own path, so
    # column position no longer lines up with the steps array.
    step_by_label = {}
    for step_idx, step in enumerate(steps or []):
        step_by_label[step.get('label', f'Step_{step_idx + 1}')] = step

    # Process each column individually
    print(f"[process_row {row_idx}] len(df_row)={len(df_row)}, has_callback={progress_callback is not None}", flush=True)
    for col in range(1, len(df_row)):
        step_label = df_row.index[col]
        step_output = df_row.iloc[col]  # This is the actual output/response

        current_step = step_by_label.get(step_label)

        # Blank means this persona was routed down a different branch, so
        # there is nothing to score for this step.
        is_blank = _is_blank(step_output)

        if current_step is not None and not is_blank and is_measure_step(current_step):
            # The persona already answered this scale during the run. Take its
            # answers as they are and make no call to the rater.
            for item in measure_items(current_step):
                key = f"{step_label}_{item}"
                if key in row_scores:
                    value = scale_answers.get(key)
                    row_scores[key].append(value if value is not None else 'No answer')

        elif current_step is not None and not is_blank:
            current_measures = current_step.get('measures', [])

            if rubric_cache is not None and rubric_prefix:
                # Every step's measures are already in the run's cache; this
                # request only names the step and carries the response.
                messages = rubric_prefix + [HumanMessage(content=get_evaluation_request_prompt(
                    step_label, _format_measures_list(current_step), step_output
                ))]
            else:
                messages = build_step_prefix(step_label, current_step) + [
                    HumanMessage(content=get_evaluation_user_prompt(step_output)),
                ]

            try:
                parsed, usage = invoke_structured(
                    model_name, EvaluationMetrics, messages, temperature=1.0,
                    cache=rubric_cache,
                )

                # Track token usage
                all_token_usage['gemini_prompt_tokens'] += usage['input_tokens']
                all_token_usage['gemini_response_tokens'] += usage['output_tokens']
                all_token_usage['gemini_total_tokens'] += usage['total_tokens']
                all_token_usage['gemini_cached_tokens'] += usage['cached_tokens']

                # Process scores for this step's measures
                for idx, measure in enumerate(current_measures):
                    step_metric_name = f"{step_label}_{measure.get('title', '')}"

                    if step_metric_name in row_scores:
                        try:
                            if parsed is not None and idx < len(parsed.score):
                                row_scores[step_metric_name].append(parsed.score[idx])
                            else:
                                row_scores[step_metric_name].append('Poorly Defined Criteria')
                        except (IndexError, KeyError):
                            row_scores[step_metric_name].append('Error in scoring')

            except Exception:
                # Add error scores for this step's measures
                for measure in current_measures:
                    step_metric_name = f"{step_label}_{measure.get('title', '')}"
                    if step_metric_name in row_scores:
                        row_scores[step_metric_name].append('API Error')

        if progress_callback:
            progress_callback()

    # If row had no step columns (only persona), still report completion
    if progress_callback and len(df_row) <= 1:
        progress_callback()

    return row_scores, None, all_token_usage

def _create_rubric_cache(df, steps, model_name):
    """
    Cache the run's whole rubric when it pays.

    Returns (cache, prefix). The cache is None - and evaluation keeps the
    per-step layout, which sends less - when fewer than two responses are to
    be scored or the rubric is under Gemini's minimum cache size.
    """
    uses = 0
    for label, _step in _scored_steps(steps):
        if label in df.columns:
            uses += int(sum(not _is_blank(value) for value in df[label]))
    if uses < 2:
        return None, None
    try:
        prefix = build_rubric_prefix(steps)
    except Exception:
        # A malformed measure is reported per row by process_row.
        return None, None
    return create_prompt_cache(model_name, prefix, expected_uses=uses), prefix


def evaluate(df, model_name, steps=None, progress_callback=None, scale_answers=None,
             summary_spec=None):
    """
    Evaluates multiple rows in parallel using threading and combines the results into a DataFrame.

    Args:
        df (pd.DataFrame): Input dataframe containing responses to evaluate
        model_name (str): LLM model identifier (e.g. "gemini-2.0-flash")
        steps (list): List of step dictionaries containing 'label', 'instructions', and 'measures' keys
        progress_callback (callable, optional): Called after each row completes for progress tracking
        scale_answers (list, optional): Per-row answers to the measure nodes,
            in the same order as `df`, as returned by `baseline_prompt`.
        summary_spec (dict, optional): Run details for the export's Summary sheet.

    Returns:
        tuple: Contains:
            - str: Filename of the generated Excel report
            - list: List of token usage statistics for each row
    """

    if steps:
        all_metrics_to_evaluate = []
        
        for step_idx, step in enumerate(steps):
            step_label = step.get('label', f'Step_{step_idx + 1}')
            measures = step.get('measures', [])

            # A scale reports one column per item, each answered by the persona.
            if is_measure_step(step):
                measure = measures[0] if measures else {}
                for item in measure_items(step):
                    all_metrics_to_evaluate.append({
                        'name': f"{step_label}_{item}",
                        'description': item,
                        'range': measure.get('range', '1-5'),
                        'desiredValues': measure.get('desiredValues', [])
                    })
                continue

            for measure_idx, measure in enumerate(measures):
                measure_title = measure.get('title', '')
                
                # Create step-specific metric name
                step_metric_name = f"{step_label}_{measure_title}"
                measure_obj = {
                    'name': step_metric_name,
                    'description': measure.get('description', ''),
                    'range': measure.get('range', '1-5'),
                    'desiredValues': measure.get('desiredValues', [])
                }
                all_metrics_to_evaluate.append(measure_obj)
        
        metrics_to_evaluate = [m["name"] for m in all_metrics_to_evaluate]
        metric_description = {m["name"]: m["description"] for m in all_metrics_to_evaluate}
    else:
        metrics_to_evaluate = []
        metric_description = {}

    # No need to build system prompt here - it will be built per column in process_row

    # Total work units = rows * columns per row (each column is a Gemini API call)
    num_cols_per_row = max(1, df.shape[1] - 1)  # exclude first column (seed/persona)
    total_units = df.shape[0] * num_cols_per_row

    # Debug: verify we have work to do and callback is passed
    print(f"[evaluate] df.shape={df.shape}, total_units={total_units}, has_callback={progress_callback is not None}", flush=True)

    # Process rows in parallel using ThreadPoolExecutor
    # progress_callback is called per column inside process_row for more frequent updates
    max_workers = 2
    # Keyed by row, not by finishing order: a row's scores have to stay with
    # the persona that produced them, and the threads finish out of order.
    results_gemini = [None] * df.shape[0]
    results_gpt4 = []
    tokens_ls = []

    # One prompt cache for the run, holding the rubric and every scored
    # step's measures, when it is long enough to cache.
    rubric_cache, rubric_prefix = _create_rubric_cache(df, steps, model_name)

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(
                    process_row, idx, df.iloc[idx], steps, model_name, progress_callback,
                    (scale_answers or [])[idx] if scale_answers and idx < len(scale_answers) else None,
                    rubric_cache, rubric_prefix,
                ): idx
                for idx in range(df.shape[0])
            }

            for future in concurrent.futures.as_completed(futures):
                try:
                    result = future.result()
                    results_gemini[futures[future]] = result[0]
                    # Handle None GPT-4 results since evaluation is commented out
                    gpt4_result = result[1]
                    if gpt4_result is not None:
                        results_gpt4.append(gpt4_result)
                    tokens_ls.append(result[2])
                except Exception:
                    pass
    finally:
        cache_cost = delete_prompt_cache(rubric_cache)

    # The cache's own write and storage are billed on top of the requests
    # that read it, so they are reported as one more usage entry.
    if rubric_cache is not None:
        tokens_ls.append({
            'gemini_prompt_tokens': cache_cost['write_tokens'],
            'gemini_response_tokens': 0,
            'gemini_total_tokens': cache_cost['write_tokens'],
            'gemini_cached_tokens': 0,
            'cache_storage_token_seconds': cache_cost['storage_token_seconds'],
        })

    # Convert results to DataFrames

    # A row whose evaluation raised is left out rather than shifting the rest.
    results_df_gemini = pd.DataFrame([row for row in results_gemini if row is not None])
    # Create empty DataFrame for GPT-4 since evaluation is commented out

    # Generate Excel report
    excel_file = dataframe_to_excel(df, results_df_gemini, steps, summary_spec)

    return excel_file, tokens_ls
