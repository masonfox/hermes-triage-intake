"""hermes-triage-intake backend: ``POST /api/plugins/hermes-triage-intake/intake``.

Mounted by the plugin host once the plugin is in ``plugins.enabled``. The path is registered with the core token-auth
seam in ``__init__.register``, so a valid bearer reaches this handler with ``request.state.token_principal`` set; every
other request is answered 401 by the seam before it gets here.

Contract (spec: ``openspec/changes/triage-intake-endpoint``): body ``{title, body?, idempotency_key?}`` (unknown fields rejected); always creates
a triage card on the default board with no assignee and ``created_by="ios-shortcut"``; responds ``{id, status, deduped}``
and nothing else. Order of checks: scope 403 -> body size 413 -> rate limit 429 -> JSON 400 -> validation 422.
"""

from __future__ import annotations

import importlib.util
import json
import logging
import sys
import unicodedata
from contextlib import closing
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, StrictStr, ValidationError, field_validator

router = APIRouter()
logger = logging.getLogger("hermes_plugins.hermes_triage_intake")

MAX_REQUEST_BYTES = 16 * 1024
MAX_TITLE_CHARS = 200
MAX_BODY_BYTES = 8 * 1024
MAX_KEY_CHARS = 128
KEY_PREFIX = "ios:"
CREATED_BY = "ios-shortcut"
BOARD = "default"


def _auth():
    name = "hermes_triage_intake_auth"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("auth.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def _limits():
    name = "hermes_triage_intake_limits"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name("limits.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


limiter = _limits().RateLimiter(per_minute=10, per_hour=100)


def _has_control_chars(value: str) -> bool:
    return any(unicodedata.category(ch) == "Cc" for ch in value)


class Intake(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: StrictStr
    body: Optional[StrictStr] = None
    idempotency_key: Optional[StrictStr] = None

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        value = value.strip()
        if not 1 <= len(value) <= MAX_TITLE_CHARS:
            raise ValueError(f"title must be 1-{MAX_TITLE_CHARS} characters")
        if _has_control_chars(value):
            raise ValueError("title must not contain control characters")
        return value

    @field_validator("body")
    @classmethod
    def _body(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None
        if len(value.encode("utf-8")) > MAX_BODY_BYTES:
            raise ValueError(f"body must be at most {MAX_BODY_BYTES} bytes")
        return value

    @field_validator("idempotency_key")
    @classmethod
    def _key(cls, value: Optional[str]) -> Optional[str]:
        if value is None or not value.strip():
            return None  # an empty key from a Shortcut variable means "no key"
        value = value.strip()
        if len(value) > MAX_KEY_CHARS or _has_control_chars(value):
            raise ValueError(f"idempotency_key must be at most {MAX_KEY_CHARS} characters, no control characters")
        return value


def _err(status: int, code: str, headers: Optional[dict] = None) -> JSONResponse:
    return JSONResponse({"error": code}, status_code=status, headers=headers)


async def _read_capped(request: Request) -> Optional[bytes]:
    """Body bytes, or None once it exceeds ``MAX_REQUEST_BYTES`` (holds for chunked bodies with no Content-Length)."""
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > MAX_REQUEST_BYTES:
                return None
        except ValueError:
            return None
    chunks, total = [], 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > MAX_REQUEST_BYTES:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def _create(payload: Intake) -> tuple[str, str, bool]:
    from hermes_cli import kanban_db
    from hermes_cli.kanban_db_connect import connect

    key = f"{KEY_PREFIX}{payload.idempotency_key}" if payload.idempotency_key else None
    kanban_db.init_db(board=BOARD)
    with closing(connect(board=BOARD)) as conn:
        existing = None
        if key:  # create_task returns only an id, so look the key up first to report `deduped`
            row = conn.execute(
                "SELECT id FROM tasks WHERE idempotency_key = ? AND status != 'archived' "
                "ORDER BY created_at DESC LIMIT 1", (key,)).fetchone()
            existing = row["id"] if row else None
        task_id = kanban_db.create_task(
            conn, title=payload.title, body=payload.body, assignee=None, created_by=CREATED_BY, triage=True,
            idempotency_key=key, board=BOARD)
        status = conn.execute("SELECT status FROM tasks WHERE id = ?", (task_id,)).fetchone()["status"]
    return task_id, status, existing is not None and existing == task_id


@router.post("/intake")
async def intake(request: Request):
    principal = getattr(request.state, "token_principal", None)
    if principal is None or _auth().SCOPE not in getattr(principal, "scopes", ()):
        return _err(403, "forbidden")
    raw = await _read_capped(request)
    if raw is None:
        return _err(413, "payload_too_large")
    retry_after = limiter.check()
    if retry_after:
        return _err(429, "rate_limited", {"Retry-After": str(retry_after)})
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        return _err(400, "invalid_json")
    try:
        payload = Intake.model_validate(data)
    except ValidationError as exc:  # report field names only; never echo submitted values
        fields = sorted({str(e["loc"][0]) if e["loc"] else "body" for e in exc.errors()})
        return JSONResponse({"error": "invalid_request", "fields": fields}, status_code=422)
    try:
        task_id, status, deduped = await run_in_threadpool(_create, payload)
    except Exception:
        logger.exception("triage-intake: card creation failed")
        return _err(500, "create_failed")
    logger.info("triage-intake: %s %s (principal=%s)", "deduped to" if deduped else "created", task_id, principal.principal)
    return {"id": task_id, "status": status, "deduped": deduped}
