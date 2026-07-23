"""Tests: retry / exponential-backoff resilience layer."""

from __future__ import annotations

import asyncio
import re

import pytest

from app.core.resilience import (
    NonRetryableError,
    RetryableError,
    _compute_backoff,
    call_with_retry,
)


def test_backoff_is_exponential_and_capped():
    # attempt 0 -> base, attempt 1 -> ~2x, ... capped at max_backoff.
    assert _compute_backoff(0, 0.5, 30, 0.0) == pytest.approx(0.5)
    assert _compute_backoff(1, 0.5, 30, 0.0) == pytest.approx(1.0)
    assert _compute_backoff(2, 0.5, 30, 0.0) == pytest.approx(2.0)
    assert _compute_backoff(3, 0.5, 30, 0.0) == pytest.approx(4.0)
    # cap applied
    assert _compute_backoff(20, 0.5, 30, 0.0) == pytest.approx(30.0)


def test_backoff_jitter_stays_in_range():
    for attempt in range(6):
        delay = _compute_backoff(attempt, 0.5, 30, 0.1)
        assert delay >= 0.0


async def test_retries_then_succeeds():
    """A flaky callable that fails twice then wins should ultimately succeed."""
    calls = {"n": 0}

    async def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RetryableError("transient spike")
        return "ok"

    result = await call_with_retry(
        flaky,
        max_attempts=5,
        initial_backoff=0.001,  # keep the test fast
        max_backoff=0.01,
        jitter=0.0,
        operation="flaky",
    )
    assert result == "ok"
    assert calls["n"] == 3


async def test_non_retryable_errors_raise_immediately():
    calls = {"n": 0}

    async def bad():
        calls["n"] += 1
        raise NonRetryableError("bad request — do not retry")

    with pytest.raises(NonRetryableError):
        await call_with_retry(
            bad, max_attempts=5, initial_backoff=0.001, operation="bad"
        )
    assert calls["n"] == 1  # never retried


async def test_exhausts_attempts_and_raises_last():
    calls = {"n": 0}

    async def always_fails():
        calls["n"] += 1
        raise RetryableError("server down")

    with pytest.raises(RetryableError):
        await call_with_retry(
            always_fails,
            max_attempts=4,
            initial_backoff=0.001,
            max_backoff=0.01,
            jitter=0.0,
            operation="down",
        )
    assert calls["n"] == 4


async def test_sync_callable_supported():
    """The retry wrapper must accept plain (non-async) callables too."""

    def sync_ok():
        return 42

    assert await call_with_retry(sync_ok, operation="sync") == 42


async def test_retry_after_header_honoured(monkeypatch):
    """If an exception carries retry_after, the backoff uses it."""
    slept = []

    async def fake_sleep(seconds):
        slept.append(seconds)

    monkeypatch.setattr("app.core.resilience._async_sleep", fake_sleep)

    class Throttled(RetryableError):
        def __init__(self):
            super().__init__("429")
            self.retry_after = 5.0

    async def throttled():
        raise Throttled()

    with pytest.raises(RetryableError):
        await call_with_retry(
            throttled,
            max_attempts=2,
            initial_backoff=0.1,
            max_backoff=100,
            jitter=0.0,
            operation="throttled",
        )
    # The computed delay should reflect the server hint (5s), capped at max.
    assert slept and slept[0] == pytest.approx(5.0)
