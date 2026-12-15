"""
LangChain LLM factory for multi-model support.

Provides a unified interface for creating LLM instances and invoking
structured outputs with token usage tracking.
"""

import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple, Type

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from pydantic import BaseModel

logger = logging.getLogger(__name__)


class BaseResponse(BaseModel):
    """Structured response for simulation steps."""
    response: str = ""


class EvaluationMetrics(BaseModel):
    """Structured response for evaluation metrics."""
    metric: List[str]
    score: List[float]


# Maps short/friendly names (sent from the frontend) to canonical API model IDs.
# NOTE: gemini-2.0-flash was retired by Google (generateContent now returns 404),
# so the legacy names are remapped to the current flash model.
MODEL_NAME_MAP: Dict[str, str] = {
    "gemini": "gemini-2.5-flash",
    "gemini-flash": "gemini-2.5-flash",
    "gemini-2.0": "gemini-2.5-flash",
    # Back-compat: experiments saved with the retired model still resolve.
    "gemini-2.0-flash": "gemini-2.5-flash",
    # Future entries:
    # "gpt4o": "gpt-4o",
    # "claude": "claude-3-5-sonnet-20241022",
}

DEFAULT_MODEL = "gemini-2.5-flash"


def resolve_model_name(model_name: str) -> str:
    """Normalize a model name to a canonical API model ID."""
    if not model_name:
        return DEFAULT_MODEL
    return MODEL_NAME_MAP.get(model_name, model_name)


def get_llm(model_name: str, temperature: float = 0.0, cached_content: Optional[str] = None):
    """
    Create a LangChain chat model instance for the given model name.

    Args:
        model_name: Model identifier or short name (e.g. "gemini", "gemini-2.0-flash")
        temperature: Sampling temperature (0.0 – 1.0)
        cached_content: Name of an explicit Gemini cache the request starts
            with (see create_prompt_cache)

    Returns:
        LangChain BaseChatModel instance
    """
    model_name = resolve_model_name(model_name)

    if model_name.startswith("gemini"):
        from langchain_google_genai import ChatGoogleGenerativeAI
        return ChatGoogleGenerativeAI(
            model=model_name,
            temperature=temperature,
            google_api_key=os.environ.get("GEMINI_KEY"),
            cached_content=cached_content,
        )
    # Future model support:
    # elif model_name.startswith("gpt"):
    #     from langchain_openai import ChatOpenAI
    #     return ChatOpenAI(model=model_name, temperature=temperature)
    # elif model_name.startswith("claude"):
    #     from langchain_anthropic import ChatAnthropic
    #     return ChatAnthropic(model=model_name, temperature=temperature)
    raise ValueError(f"Unsupported model: {model_name}")


def extract_usage(raw_message) -> Dict[str, int]:
    """
    Extract billable token usage from a LangChain AIMessage.

    Gemini bills thinking tokens at the output rate. Depending on the
    langchain-google-genai version, ``output_tokens`` may or may not include
    them, but ``total_tokens`` always does — so billable output is taken as
    ``max(output_tokens, total_tokens - input_tokens)``.

    ``cached_tokens`` is the part of ``input_tokens`` Gemini served from its
    implicit prompt cache (``input_token_details.cache_read``). It is a subset
    of ``input_tokens``, not an addition to it, and is billed at the cached
    input rate (see utils.pricing).
    """
    usage = {"input_tokens": 0, "output_tokens": 0, "total_tokens": 0, "cached_tokens": 0}
    meta = getattr(raw_message, "usage_metadata", None) if raw_message is not None else None
    if meta:
        input_tokens = meta.get("input_tokens", 0) or 0
        output_tokens = meta.get("output_tokens", 0) or 0
        total_tokens = meta.get("total_tokens", 0) or 0
        output_tokens = max(output_tokens, total_tokens - input_tokens)
        cached_tokens = (meta.get("input_token_details") or {}).get("cache_read", 0) or 0
        usage["input_tokens"] = input_tokens
        usage["output_tokens"] = output_tokens
        usage["total_tokens"] = max(total_tokens, input_tokens + output_tokens)
        usage["cached_tokens"] = min(cached_tokens, input_tokens)
    return usage


# Backwards-compatible alias
_extract_usage = extract_usage


# --- Explicit prompt caching -------------------------------------------------
#
# Gemini's implicit cache does not fire for this app: requests to
# gemini-2.5-flash are served by gemini-3.5-flash-lite, which reported zero
# cached tokens even for an identical 27k-token prompt sent repeatedly
# (checked 2026-12-15). Explicit caches do work there, so a prefix that many
# requests share - the participant instructions and study introduction of a
# run, or the evaluation rubric and measures of a step - is stored once as a
# cache and every request that starts with it reads it at the cached rate.
#
# A cache must hold at least CACHE_MIN_TOKENS tokens, costs a one-off write
# (billed here as ordinary input) and storage for as long as it lives, so it is
# only created for a prefix that is long enough and will be read several times,
# and it is deleted as soon as the run that made it is done.

CACHE_MIN_TOKENS = 1024
# Ceiling on a cache's life, in case it is never deleted. Runs that outlast it
# fall back to uncached requests (see invoke_structured).
CACHE_TTL_SECONDS = 3600
# Rough characters-per-token, used only to skip creating caches that are
# clearly under the minimum. Borderline prefixes are left for the API to judge.
_CHARS_PER_TOKEN = 4


@dataclass
class PromptCache:
    """An explicit Gemini cache holding the leading messages of some requests."""
    name: str
    model_name: str
    prefix: Tuple[Tuple[str, str], ...]  # (message type, content) of each cached message
    token_count: int
    created_at: float
    ttl_seconds: int


_genai_client = None
_genai_client_lock = threading.Lock()


def _get_genai_client():
    """One google-genai client for cache management, shared across threads."""
    global _genai_client
    with _genai_client_lock:
        if _genai_client is None:
            from google import genai
            _genai_client = genai.Client(api_key=os.environ.get("GEMINI_KEY"))
        return _genai_client


def _message_key(message: BaseMessage) -> Tuple[str, str]:
    return (message.type, message.content if isinstance(message.content, str) else repr(message.content))


def create_prompt_cache(
    model_name: str,
    prefix: Sequence[BaseMessage],
    expected_uses: int,
    ttl_seconds: int = CACHE_TTL_SECONDS,
) -> Optional[PromptCache]:
    """
    Store the shared leading messages of many requests as an explicit cache.

    Args:
        model_name: Model the requests will use
        prefix: The messages every request starts with: an optional
            SystemMessage first, then HumanMessages, all plain text
        expected_uses: How many requests will start with this prefix
        ttl_seconds: How long the cache may live if it is never deleted

    Returns:
        The cache, or None when caching would not pay or is not possible
        (fewer than two uses, prefix under the minimum size, a non-Gemini
        model, or any API error). None simply means "send requests uncached".
    """
    canonical = resolve_model_name(model_name)
    if expected_uses < 2 or not canonical.startswith("gemini") or not prefix:
        return None

    system_text = None
    user_texts = []
    for idx, message in enumerate(prefix):
        if not isinstance(message.content, str):
            return None
        if isinstance(message, SystemMessage) and idx == 0:
            system_text = message.content
        elif isinstance(message, HumanMessage):
            user_texts.append(message.content)
        else:
            return None

    approx_tokens = sum(len(text) for text in [system_text or "", *user_texts]) / _CHARS_PER_TOKEN
    if approx_tokens < CACHE_MIN_TOKENS * 0.8:
        return None

    try:
        from google.genai import types

        config = types.CreateCachedContentConfig(
            system_instruction=system_text,
            contents=[
                types.Content(role="user", parts=[types.Part(text=text)])
                for text in user_texts
            ] or None,
            ttl=f"{int(ttl_seconds)}s",
        )
        cache = _get_genai_client().caches.create(model=canonical, config=config)
    except Exception as exc:  # too small, unsupported model, network...
        logger.info("Prompt cache not created (%s); requests go uncached", str(exc)[:200])
        return None

    token_count = getattr(getattr(cache, "usage_metadata", None), "total_token_count", 0) or 0
    return PromptCache(
        name=cache.name,
        model_name=canonical,
        prefix=tuple(_message_key(m) for m in prefix),
        token_count=token_count,
        created_at=time.monotonic(),
        ttl_seconds=int(ttl_seconds),
    )


def delete_prompt_cache(cache: Optional[PromptCache]) -> Dict[str, float]:
    """
    Delete a cache and report what it cost beyond the requests that read it.

    Returns:
        dict with ``write_tokens`` (tokens stored, billed once at the input
        rate) and ``storage_token_seconds`` (tokens x seconds stored, billed at
        the storage rate; see utils.pricing). Both 0 when cache is None.
    """
    if cache is None:
        return {"write_tokens": 0, "storage_token_seconds": 0.0}

    lifetime = time.monotonic() - cache.created_at
    try:
        _get_genai_client().caches.delete(name=cache.name)
    except Exception as exc:
        # Left to expire on its own, so it is stored for its whole TTL.
        logger.warning("Could not delete prompt cache %s: %s", cache.name, str(exc)[:200])
        lifetime = max(lifetime, cache.ttl_seconds)

    return {
        "write_tokens": cache.token_count,
        "storage_token_seconds": cache.token_count * min(lifetime, cache.ttl_seconds),
    }


def _strip_cached_prefix(messages: List[BaseMessage], cache: PromptCache) -> Optional[List[BaseMessage]]:
    """The messages after the cached prefix, or None if they do not start with it."""
    n = len(cache.prefix)
    if len(messages) <= n:
        return None
    if tuple(_message_key(m) for m in messages[:n]) != cache.prefix:
        return None
    return list(messages[n:])


def invoke_structured(
    model_name: str,
    schema: Type[BaseModel],
    messages: List,
    temperature: float = 0.0,
    cache: Optional[PromptCache] = None,
) -> Tuple[Any, Dict[str, int]]:
    """
    Invoke an LLM with structured output and return (parsed_result, usage_dict).

    Args:
        model_name: Model identifier
        schema: Pydantic model class for structured output
        messages: List of LangChain message objects (SystemMessage, HumanMessage,
            AIMessage). Always the full request, including any part held in
            ``cache``. For a multi-turn conversation, pass the whole history.
        temperature: Sampling temperature
        cache: Optional explicit cache of the leading messages. Used only when
            ``messages`` really start with what it holds; if the cache cannot
            be used (expired, deleted, mismatched) the full request is sent
            uncached instead, so a cache never changes what the model sees.

    Returns:
        (parsed, usage) where:
            - parsed is the validated Pydantic object (or None on parse failure)
            - usage has keys: input_tokens, output_tokens, total_tokens,
              cached_tokens (the part of input_tokens served from cache)
    """
    if cache is not None:
        remainder = _strip_cached_prefix(messages, cache)
        if remainder is not None:
            try:
                llm = get_llm(model_name, temperature, cached_content=cache.name)
                structured_llm = llm.with_structured_output(schema, include_raw=True)
                result = structured_llm.invoke(remainder)
                return result.get("parsed"), _extract_usage(result.get("raw"))
            except Exception as exc:
                logger.info("Cached request failed (%s); retrying uncached", str(exc)[:200])

    llm = get_llm(model_name, temperature)
    structured_llm = llm.with_structured_output(schema, include_raw=True)
    result = structured_llm.invoke(messages)

    parsed = result.get("parsed")
    raw = result.get("raw")
    usage = _extract_usage(raw)

    return parsed, usage
