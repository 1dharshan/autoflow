"""Modular action executor — the n8n-style nodes.

Interprets the validated ``RouterDecision`` produced by GLM-5.2 and runs each
``ActionInstruction``.  Three node types are supported (the spec set):

1. ``run_shell``     — execute a safe local shell command/script.
2. ``http_post``     — dispatch an outbound HTTP POST to an external webhook.
3. ``append_ledger`` — append a data point to a local JSON-Lines / CSV ledger.
4. ``telegram``      — send a Telegram bot message.
5. ``slack``         — send a Slack webhook message.
6. ``google_sheets`` — append rows to a Google Sheet via the REST API.
7. ``set``           — create or merge data fields.
8. ``if``            — evaluate a simple condition.

Every external-touching action (HTTP POST) and the per-command shell run is
wrapped in :func:`call_with_retry` so transient failures don't break the run.

Safety guard rails for ``run_shell``:
* disabled entirely unless ``ALLOW_SHELL_COMMANDS=true`` (off by default),
* a configurable deny-list of destructive substrings (rm -rf, mkfs, dd, fork
  bomb, shutdown, reboot …) is enforced before execution.
"""

from __future__ import annotations

import asyncio
import csv
import json
import time
from pathlib import Path
from typing import Any

import httpx

from app.core.logging_setup import get_logger
from app.core.resilience import RetryableError, NonRetryableError, call_with_retry
from app.schemas import ActionInstruction, ActionResult, RouterDecision
from config import DEFAULT_LEDGER_PATH, get_settings

logger = get_logger(__name__)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #
def _now_ms(t0: float) -> int:
    return int((time.perf_counter() - t0) * 1000)


def _blocked(command: str) -> str | None:
    """Return the first blocked pattern found in ``command``, else None."""
    settings = get_settings()
    lowered = command.lower()
    for pat in settings.shell_blocked_patterns:
        if pat and pat.lower() in lowered:
            return pat
    return None


# --------------------------------------------------------------------------- #
# Node 1: run_shell
# --------------------------------------------------------------------------- #
async def _run_shell(action: ActionInstruction) -> ActionResult:
    t0 = time.perf_counter()
    settings = get_settings()

    if not settings.allow_shell_commands:
        return ActionResult(
            type="run_shell",
            success=False,
            error="Shell execution disabled (set ALLOW_SHELL_COMMANDS=true to enable).",
            duration_ms=_now_ms(t0),
        )

    command = str(action.params.get("command") or "").strip()
    if not command:
        return ActionResult(
            type="run_shell", success=False,
            error="Missing 'command' parameter.", duration_ms=_now_ms(t0),
        )

    blocked = _blocked(command)
    if blocked:
        return ActionResult(
            type="run_shell", success=False,
            error=f"Blocked pattern detected: {blocked!r}.", duration_ms=_now_ms(t0),
        )

    async def _exec() -> tuple[int, str]:
        proc = await asyncio.create_subprocess_shell(
            command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            raise
        return proc.returncode or 0, (stdout.decode(errors="replace") + stderr.decode(errors="replace"))

    try:
        rc, output = await call_with_retry(
            _exec,
            max_attempts=2,             # shell: don't hammer; quick retry only
            initial_backoff=0.2,
            max_backoff=2.0,
            jitter=0.1,
            operation=f"shell:{command[:40]}",
        )
    except Exception as exc:  # noqa: BLE001
        return ActionResult(
            type="run_shell", success=False, error=str(exc),
            duration_ms=_now_ms(t0),
        )

    return ActionResult(
        type="run_shell",
        success=(rc == 0),
        output={"returncode": rc, "output": output[:4000]},
        error=None if rc == 0 else f"exit code {rc}",
        duration_ms=_now_ms(t0),
    )


# --------------------------------------------------------------------------- #
# Node 2: http_post  (wrapped in retry/backoff)
# --------------------------------------------------------------------------- #
def _http_retryable(exc: Exception) -> Exception:
    """Tag httpx errors so call_with_retry classifies them correctly."""
    if isinstance(exc, (httpx.TimeoutException, httpx.NetworkError)):
        return RetryableError(str(exc) or type(exc).__name__).with_traceback(exc.__traceback__)
    status = getattr(getattr(exc, "response", None), "status_code", None)
    if isinstance(status, int) and (status == 429 or status >= 500):
        return RetryableError(f"HTTP {status}").with_traceback(exc.__traceback__)
    if isinstance(status, int) and 400 <= status < 500:
        return NonRetryableError(f"HTTP {status}").with_traceback(exc.__traceback__)
    return RetryableError(str(exc) or type(exc).__name__).with_traceback(exc.__traceback__)


async def _run_http_post(action: ActionInstruction) -> ActionResult:
    t0 = time.perf_counter()
    settings = get_settings()

    url = str(action.params.get("url") or "").strip()
    if not url or not url.lower().startswith(("http://", "https://")):
        return ActionResult(
            type="http_post", success=False,
            error="Missing or invalid 'url'.", duration_ms=_now_ms(t0),
        )

    headers = action.params.get("headers") or {}
    body = action.params.get("body")

    async def _post() -> httpx.Response:
        async with httpx.AsyncClient(timeout=settings.http_timeout) as client:
            try:
                resp = await client.post(url, json=body, headers=dict(headers))
            except Exception as exc:  # noqa: BLE001
                raise _http_retryable(exc) from None
            if resp.status_code == 429 or resp.status_code >= 500:
                raise _http_retryable(httpx.HTTPStatusError(
                    f"{resp.status_code}", request=resp.request, response=resp,
                ))
            if 400 <= resp.status_code < 500:
                raise _http_retryable(httpx.HTTPStatusError(
                    f"{resp.status_code}", request=resp.request, response=resp,
                ))
            return resp

    try:
        resp = await call_with_retry(
            _post,
            max_attempts=settings.retry_max_attempts,
            initial_backoff=settings.retry_initial_backoff,
            max_backoff=settings.retry_max_backoff,
            jitter=settings.retry_jitter,
            operation=f"http_post:{url[:50]}",
        )
    except NonRetryableError as exc:
        return ActionResult(
            type="http_post", success=False, error=str(exc),
            duration_ms=_now_ms(t0),
        )
    except Exception as exc:  # noqa: BLE001 - exhausted retries
        return ActionResult(
            type="http_post", success=False, error=str(exc),
            duration_ms=_now_ms(t0),
        )

    text = resp.text[:4000]
    try:
        parsed: Any = resp.json()
    except Exception:  # noqa: BLE001
        parsed = text

    return ActionResult(
        type="http_post",
        success=True,
        output={"status_code": resp.status_code, "body": parsed},
        duration_ms=_now_ms(t0),
    )


# --------------------------------------------------------------------------- #
# Node 3: append_ledger  (local append, JSON-Lines or CSV)
# --------------------------------------------------------------------------- #
async def _run_append_ledger(action: ActionInstruction) -> ActionResult:
    t0 = time.perf_counter()
    settings = get_settings()

    file_param = str(action.params.get("file") or "").strip()
    file_path = Path(file_param) if file_param else DEFAULT_LEDGER_PATH
    data = action.params.get("data")
    if data is None:
        return ActionResult(
            type="append_ledger", success=False,
            error="Missing 'data' to append.", duration_ms=_now_ms(t0),
        )

    suffix = file_path.suffix.lower()
    file_path.parent.mkdir(parents=True, exist_ok=True)

    # Run blocking file I/O in a worker thread so we never stall the loop.
    def _write() -> str:
        if suffix == ".csv":
            flat = data if isinstance(data, dict) else {"value": data}
            exists = file_path.exists()
            with file_path.open("a", newline="", encoding="utf-8") as fh:
                writer = csv.DictWriter(fh, fieldnames=list(flat.keys()))
                if not exists:
                    writer.writeheader()
                writer.writerow(flat)
        else:  # default: JSON Lines (.jsonl / .json / anything else)
            with file_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(data, ensure_ascii=False, default=str) + "\n")
        return file_path.as_posix()

    try:
        written_to = await asyncio.to_thread(_write)
    except Exception as exc:  # noqa: BLE001
        return ActionResult(
            type="append_ledger", success=False, error=str(exc),
            duration_ms=_now_ms(t0),
        )

    return ActionResult(
        type="append_ledger",
        success=True,
        output={"file": written_to, "appended": data},
        duration_ms=_now_ms(t0),
    )


# --------------------------------------------------------------------------- #
# Integration nodes built on top of the HTTP node
# --------------------------------------------------------------------------- #
async def _run_slack(action: ActionInstruction) -> ActionResult:
    url = str(action.params.get("webhook_url") or action.params.get("url") or "").strip()
    text = str(action.params.get("text") or action.params.get("message") or "").strip()
    if not url:
        return ActionResult(type="slack", success=False, error="Missing 'webhook_url'.")
    if not text:
        return ActionResult(type="slack", success=False, error="Missing 'text'.")
    http_action = ActionInstruction(
        type="http_post",
        params={"url": url, "body": {"text": text}},
        name=action.name or "Slack message",
    )
    result = await _run_http_post(http_action)
    return ActionResult(
        type="slack",
        success=result.success,
        output=result.output,
        error=result.error,
        duration_ms=result.duration_ms,
    )


async def _run_telegram(action: ActionInstruction) -> ActionResult:
    token = str(action.params.get("bot_token") or "").strip()
    chat_id = str(action.params.get("chat_id") or "").strip()
    text = str(action.params.get("text") or action.params.get("message") or "").strip()
    if not token:
        return ActionResult(type="telegram", success=False, error="Missing 'bot_token'.")
    if not chat_id:
        return ActionResult(type="telegram", success=False, error="Missing 'chat_id'.")
    if not text:
        return ActionResult(type="telegram", success=False, error="Missing 'text'.")
    http_action = ActionInstruction(
        type="http_post",
        params={
            "url": f"https://api.telegram.org/bot{token}/sendMessage",
            "body": {"chat_id": chat_id, "text": text},
        },
        name=action.name or "Telegram message",
    )
    result = await _run_http_post(http_action)
    return ActionResult(
        type="telegram",
        success=result.success,
        output=result.output,
        error=result.error,
        duration_ms=result.duration_ms,
    )


async def _run_google_sheets(action: ActionInstruction) -> ActionResult:
    spreadsheet_id = str(action.params.get("spreadsheet_id") or "").strip()
    cell_range = str(action.params.get("range") or "Sheet1!A1").strip()
    access_token = str(action.params.get("access_token") or "").strip()
    values = action.params.get("values")
    if values is None and "row" in action.params:
        values = [action.params["row"]]
    if not spreadsheet_id:
        return ActionResult(type="google_sheets", success=False, error="Missing 'spreadsheet_id'.")
    if not access_token:
        return ActionResult(type="google_sheets", success=False, error="Missing 'access_token'.")
    if not values:
        return ActionResult(type="google_sheets", success=False, error="Missing 'values'.")
    if not isinstance(values, list):
        values = [[values]]
    elif values and not isinstance(values[0], list):
        values = [values]

    url = (
        "https://sheets.googleapis.com/v4/spreadsheets/"
        f"{spreadsheet_id}/values/{cell_range}:append?valueInputOption=USER_ENTERED"
    )
    http_action = ActionInstruction(
        type="http_post",
        params={
            "url": url,
            "headers": {"Authorization": f"Bearer {access_token}"},
            "body": {"values": values},
        },
        name=action.name or "Google Sheets append",
    )
    result = await _run_http_post(http_action)
    return ActionResult(
        type="google_sheets",
        success=result.success,
        output=result.output,
        error=result.error,
        duration_ms=result.duration_ms,
    )


async def _run_set(action: ActionInstruction) -> ActionResult:
    t0 = time.perf_counter()
    fields = action.params.get("fields") or action.params.get("data") or {}
    if not isinstance(fields, dict):
        fields = {"value": fields}
    return ActionResult(
        type="set",
        success=True,
        output={"fields": fields},
        duration_ms=_now_ms(t0),
    )


def _read_path(data: Any, path: str) -> Any:
    current = data
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


async def _run_if(action: ActionInstruction) -> ActionResult:
    t0 = time.perf_counter()
    context = action.params.get("context") or {}
    left_path = str(action.params.get("left") or action.params.get("path") or "").strip()
    operator = str(action.params.get("operator") or "exists").strip().lower()
    expected = action.params.get("right", action.params.get("value"))
    actual = _read_path(context, left_path) if left_path else context
    try:
        if operator in {"exists", "present"}:
            passed = actual is not None
        elif operator in {"missing", "not_exists"}:
            passed = actual is None
        elif operator in {"eq", "equals", "=="}:
            passed = actual == expected
        elif operator in {"ne", "not_equals", "!="}:
            passed = actual != expected
        elif operator == "contains":
            passed = str(expected) in str(actual)
        elif operator in {"gt", ">"}:
            passed = float(actual) > float(expected)
        elif operator in {"lt", "<"}:
            passed = float(actual) < float(expected)
        else:
            passed = bool(actual)
    except Exception as exc:  # noqa: BLE001
        return ActionResult(type="if", success=False, error=str(exc), duration_ms=_now_ms(t0))

    return ActionResult(
        type="if",
        success=True,
        output={"condition": passed, "actual": actual, "expected": expected},
        duration_ms=_now_ms(t0),
    )


# --------------------------------------------------------------------------- #
# Dispatch
# --------------------------------------------------------------------------- #
_DISPATCH: dict[str, Any] = {
    "run_shell": _run_shell,
    "http_post": _run_http_post,
    "append_ledger": _run_append_ledger,
    "telegram": _run_telegram,
    "slack": _run_slack,
    "google_sheets": _run_google_sheets,
    "set": _run_set,
    "if": _run_if,
}


async def execute_action(action: ActionInstruction) -> ActionResult:
    """Run one action node, always returning an ActionResult.

    Defense-in-depth: if the AI emits an unknown action type we must still
    return a result (never crash the run).  ``model_construct`` bypasses the
    Literal validation on ``type`` so the offending value is faithfully
    reported back to the caller / transaction log.
    """
    handler = _DISPATCH.get(action.type)
    if handler is None:
        return ActionResult.model_construct(
            type=action.type, success=False,
            error=f"Unknown action type: {action.type}",
            duration_ms=0, output=None,
        )
    try:
        return await handler(action)
    except Exception as exc:  # noqa: BLE001 - never let one node crash the run
        logger.exception("Unhandled error executing %s", action.type)
        return ActionResult(
            type=action.type, success=False, error=str(exc), duration_ms=0,
        )


async def execute_decision(decision: RouterDecision) -> list[ActionResult]:
    """Execute every action in a decision, sequentially and safely."""
    results: list[ActionResult] = []
    for action in decision.actions:
        logger.info("Executing action %s (%s)", action.name or action.type, action.type)
        result = await execute_action(action)
        results.append(result)
        if not result.success:
            logger.warning("Action %s failed: %s", action.type, result.error)
    return results


__all__ = ["execute_action", "execute_decision"]
