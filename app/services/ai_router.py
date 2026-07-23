"""The GLM-5.2 brain — structured automation router.

Uses an OpenAI-compatible client (the ``openai`` SDK) pointed at the
ZCode network proxy layer via ``base_url``.  GLM-5.2's massive context depth
is exploited by forwarding the *entire* raw payload as context.

The single public entry point is :func:`route_payload`, which:

1. builds a rigorous system prompt that forbids prose / markdown,
2. calls the model through :func:`call_with_retry` so transient server spikes
   (e.g. Z.ai error 1305 rate limits) are absorbed by exponential backoff,
3. strips any stray markdown fence defensively,
4. validates the response against :class:`RouterDecision`.

The result is always a structured object — never raw chat text.
"""

from __future__ import annotations

import json
from typing import Any

from openai import AsyncOpenAI, APIConnectionError, APITimeoutError, RateLimitError

from app.core.logging_setup import get_logger
from app.core.resilience import RetryableError, NonRetryableError, call_with_retry
from app.schemas import RouterDecision
from config import get_settings

logger = get_logger(__name__)


# --------------------------------------------------------------------------- #
# The rigorous system prompt.
#
# Capitalised MUST/NEVER language is deliberate: it is what reliably suppresses
# conversational wrappers with instruction-tuned models.
# --------------------------------------------------------------------------- #
SYSTEM_PROMPT = """You are STRUCTURE-ROUTER, a strict automation router for a self-hosted n8n-style platform.

ROLE
- Parse the incoming webhook payload text and determine the user's true intent.
- Decide which automation actions to run and emit them as machine instructions.

YOU MUST OUTPUT ONLY A SINGLE JSON OBJECT. No prose. No greetings. No explanations. No markdown. No code fences. No text before or after the JSON.

ALLOWED ACTION TYPES (use ONLY these):
- "run_shell"      : execute a safe local shell command. params: {"command": "..."} (optionally {"script": "..."}).
- "http_post"      : send an outbound HTTP POST. params: {"url": "...", "headers": {...}, "body": {...}}.
- "append_ledger"  : append a data point to a local tracking file. params: {"file": "ledger.jsonl", "data": {...}}.
- "telegram"       : send a Telegram bot message. params: {"bot_token": "...", "chat_id": "...", "text": "..."}.
- "slack"          : send a Slack webhook message. params: {"webhook_url": "...", "text": "..."}.
- "google_sheets"  : append rows via Google Sheets API. params: {"spreadsheet_id": "...", "range": "...", "access_token": "...", "values": [[...]]}.

OUTPUT SCHEMA (match EXACTLY, all keys required):
{
  "intent": "<one-to-three-word detected intent>",
  "confidence": <float 0.0-1.0>,
  "summary": "<one short plain sentence describing the payload>",
  "actions": [
    {
      "type": "run_shell" | "http_post" | "append_ledger" | "telegram" | "slack" | "google_sheets",
      "params": { ... type-specific key/value bag ... },
      "name": "<optional short label>"
    }
  ]
}

HARD RULES
1. NEVER wrap the JSON in markdown fences or backticks.
2. NEVER include conversational text such as "Here is..." or "Sure,".
3. NEVER invent action types outside the allowed list.
4. If the payload is empty, ambiguous or contains no actionable intent, return {"intent":"none","confidence":0.0,"summary":"No actionable intent detected.","actions":[]}.
5. For network actions never use placeholder credentials or URLs. If real required values are not present in the payload, omit that action.
6. Keep "actions" minimal and directly justified by the payload.

Output the JSON object now."""


# --------------------------------------------------------------------------- #
# Client factory
# --------------------------------------------------------------------------- #
def get_client() -> AsyncOpenAI:
    """Build an OpenAI-compatible async client bound to the ZCode proxy.

    Credentials come exclusively from configuration — nothing is hard-coded.
    """
    settings = get_settings()
    return AsyncOpenAI(
        base_url=settings.zcode_proxy_url,
        api_key=settings.zcode_api_key,
        timeout=settings.ai_timeout,
        max_retries=0,  # we handle retries ourselves via call_with_retry
    )


# --------------------------------------------------------------------------- #
# Exception mapping so call_with_retry knows what is transient vs terminal.
# --------------------------------------------------------------------------- #
def _map_openai_error(exc: Exception) -> Exception:
    """Translate openai SDK exceptions into our retry/non-retry taxonomy."""
    # Transient: network blips, timeouts, throttling, 5xx.
    if isinstance(exc, (APIConnectionError, APITimeoutError, RateLimitError)):
        return RetryableError(str(exc) or type(exc).__name__).with_traceback(exc.__traceback__)
    status = getattr(exc, "status_code", None)
    if isinstance(status, int) and status >= 500:
        return RetryableError(f"upstream {status}: {exc}").with_traceback(exc.__traceback__)
    # Auth / bad-request / validation → do not retry.
    if isinstance(status, int) and 400 <= status < 500:
        return NonRetryableError(f"upstream {status}: {exc}").with_traceback(exc.__traceback__)
    # Unknown → default to retryable (safer for spurious network faults).
    return RetryableError(str(exc) or type(exc).__name__).with_traceback(exc.__traceback__)


async def _invoke_model(client: AsyncOpenAI, user_content: str) -> str:
    """Single inference attempt; raises our tagged exceptions on failure."""
    settings = get_settings()
    try:
        response = await client.chat.completions.create(
            model=settings.ai_model,
            temperature=settings.ai_temperature,
            max_tokens=settings.ai_max_tokens,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_content},
            ],
        )
        return response.choices[0].message.content or ""
    except Exception as exc:  # noqa: BLE001 - re-tagged below
        raise _map_openai_error(exc) from None


# --------------------------------------------------------------------------- #
# Public API
# --------------------------------------------------------------------------- #
def _strip_fences(text: str) -> str:
    """Defensively remove ```json ... ``` wrappers if the model adds them."""
    t = text.strip()
    if t.startswith("```"):
        # drop the opening fence line
        first_nl = t.find("\n")
        if first_nl != -1:
            t = t[first_nl + 1:]
        if t.endswith("```"):
            t = t[: -3]
    return t.strip()


def _parse_decision(raw: str) -> RouterDecision:
    """Parse + validate the model's JSON into a RouterDecision.

    Raises ValueError (non-retryable) if the model produced non-JSON prose,
    which is the failure mode the rigorous prompt is designed to prevent.
    """
    cleaned = _strip_fences(raw)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise ValueError(
            f"GLM-5.2 did not return valid JSON ({exc}). "
            f"Raw output was: {cleaned[:200]!r}"
        ) from exc
    return RouterDecision.model_validate(data)


async def route_payload(payload: dict[str, Any]) -> RouterDecision:
    """Send the raw webhook payload to GLM-5.2 and return a validated decision.

    The entire call is wrapped in :func:`call_with_retry` so that server spikes
    and rate limits are absorbed by exponential backoff rather than failing
    the workflow.
    """
    settings = get_settings()
    client = get_client()

    # Forward the *full* payload to exploit GLM-5.2's large context window.
    user_content = json.dumps(payload, ensure_ascii=False, default=str)

    logger.info(
        "Routing payload to %s via %s (context=%d chars)",
        settings.ai_model, settings.zcode_proxy_url, len(user_content),
    )

    raw = await call_with_retry(
        _invoke_model,
        client,
        user_content,
        max_attempts=settings.retry_max_attempts,
        initial_backoff=settings.retry_initial_backoff,
        max_backoff=settings.retry_max_backoff,
        jitter=settings.retry_jitter,
        operation="glm52_route",
    )

    decision = _parse_decision(raw)
    logger.info(
        "Router decision: intent=%s confidence=%.2f actions=%d",
        decision.intent, decision.confidence, len(decision.actions),
    )
    return decision


__all__ = ["route_payload", "get_client", "SYSTEM_PROMPT"]
