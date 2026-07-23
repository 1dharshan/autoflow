"""Resilience primitives: retry-with-exponential-backoff for API calls.

This is the safety net for the entire background task runner.  Every external
API request (the GLM-5.2 inference call *and* the outbound HTTP node) is
funnelled through :func:`call_with_retry` so that transient server problems —
rate limits (e.g. Z.ai error 1305), connection resets, 5xx bursts, timeouts —
do not abort an automation workflow.  Instead the call is retried with
exponential backoff plus jitter until it either succeeds or exhausts its
attempt budget.

Design notes
------------
* **Exponential backoff**: ``delay = min(max_backoff, initial * 2**attempt)``
* **Full jitter**: a random fraction of the computed delay is actually used,
  which decorrelates parallel retries and avoids thundering herds.
* **Non-retryable errors** (e.g. ``401 Unauthorized``, validation errors) are
  re-raised immediately — retrying a bad API key only wastes time.
* **Honours ``Retry-After``** when the exception carries it (HTTP 429 / 503).
* All sleeps are ``async`` so the event loop stays responsive.
"""

from __future__ import annotations

import asyncio
import inspect
import random
from typing import Any, Awaitable, Callable, Iterable, Type

from app.core.logging_setup import get_logger

logger = get_logger(__name__)


# --------------------------------------------------------------------------- #
# Exception taxonomy
# --------------------------------------------------------------------------- #
class RetryableError(Exception):
    """Marker for errors that *should* be retried (transient faults)."""


class NonRetryableError(Exception):
    """Marker for errors that must **not** be retried (bad request / auth)."""


# Default exception types that trigger a retry. Callers may extend or replace.
DEFAULT_RETRYABLE: tuple[Type[BaseException], ...] = (
    RetryableError,
    ConnectionError,
    TimeoutError,
    asyncio.TimeoutError,
    OSError,
)

# Default exception types that short-circuit immediately.
DEFAULT_NON_RETRYABLE: tuple[Type[BaseException], ...] = (
    NonRetryableError,
    ValueError,
    TypeError,
    KeyError,
    AttributeError,
)


async def _async_sleep(seconds: float) -> None:
    await asyncio.sleep(seconds)


def _compute_backoff(
    attempt: int,
    initial: float,
    max_backoff: float,
    jitter: float,
) -> float:
    """Exponential backoff with full jitter.

    >>> 0 <= _compute_backoff(0, 0.5, 30, 0.1) <= 0.5
    True
    """
    exponential = initial * (2 ** attempt)
    capped = min(exponential, max_backoff)
    # full jitter: uniform in [capped*(1-jitter), capped]
    low = capped * (1.0 - jitter)
    return random.uniform(low, capped) if capped > 0 else 0.0


def _retry_after_seconds(exc: BaseException, default: float) -> float:
    """Extract a ``Retry-After`` hint from an exception if present."""
    retry_after = getattr(exc, "retry_after", None)
    if isinstance(retry_after, (int, float)) and retry_after > 0:
        return float(retry_after)
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers:
        val = headers.get("Retry-After") or headers.get("retry-after")
        if val:
            try:
                return float(val)
            except (TypeError, ValueError):
                pass
    return default


async def call_with_retry(
    func: Callable[..., Awaitable[Any]] | Callable[..., Any],
    *args: Any,
    max_attempts: int = 5,
    initial_backoff: float = 0.5,
    max_backoff: float = 30.0,
    jitter: float = 0.1,
    retryable: Iterable[Type[BaseException]] = DEFAULT_RETRYABLE,
    non_retryable: Iterable[Type[BaseException]] = DEFAULT_NON_RETRYABLE,
    operation: str = "operation",
    **kwargs: Any,
) -> Any:
    """Call ``func`` with exponential-backoff retry semantics.

    Works for both *sync* and *async* callables.  ``func`` is invoked with
    ``await`` only when it returns a coroutine.

    Parameters
    ----------
    func:
        The callable to execute. May be sync or async.
    max_attempts:
        Total number of attempts (1 == no retry).
    initial_backoff, max_backoff, jitter:
        Backoff knobs. ``delay = jittered(min(max, initial*2**n))``.
    retryable / non_retryable:
        Exception type tuples. ``non_retryable`` always wins: if an exception
        matches both, it is treated as non-retryable.
    operation:
        Human-readable label used in log lines.

    Returns
    -------
    The return value of ``func`` on success.

    Raises
    ------
    The last exception encountered if every attempt fails.
    """
    retry_types = tuple(retryable)
    non_retry_types = tuple(non_retryable)

    last_exc: BaseException | None = None

    for attempt in range(1, max_attempts + 1):
        try:
            result = func(*args, **kwargs)
            if inspect.isawaitable(result):
                result = await result
            if attempt > 1:
                logger.info(
                    "[%s] succeeded on attempt %d/%d",
                    operation, attempt, max_attempts,
                )
            return result

        except non_retry_types as exc:
            # Never retry these — fail fast with a clear message.
            logger.warning(
                "[%s] non-retryable error: %s: %s",
                operation, type(exc).__name__, exc,
            )
            raise

        except retry_types as exc:
            last_exc = exc
            if attempt >= max_attempts:
                logger.error(
                    "[%s] failed after %d attempts: %s: %s",
                    operation, max_attempts, type(exc).__name__, exc,
                )
                break

            server_hint = _retry_after_seconds(exc, _compute_backoff(
                attempt - 1, initial_backoff, max_backoff, jitter,
            ))
            delay = min(server_hint, max_backoff)

            logger.warning(
                "[%s] attempt %d/%d failed (%s: %s) — retrying in %.2fs",
                operation, attempt, max_attempts,
                type(exc).__name__, _truncate(str(exc), 160), delay,
            )
            await _async_sleep(delay)

        except BaseException as exc:  # noqa: BLE001 - last resort bucket
            # Unknown exception: treat as non-retryable to be safe.
            last_exc = exc
            logger.error(
                "[%s] unhandled error (not retried): %s: %s",
                operation, type(exc).__name__, exc,
            )
            raise

    assert last_exc is not None  # narrow type; loop only exits via break/raise
    raise last_exc


def _truncate(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1] + "…"


__all__ = [
    "RetryableError",
    "NonRetryableError",
    "call_with_retry",
    "_compute_backoff",
]
