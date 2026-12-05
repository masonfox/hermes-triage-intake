"""Post-`hermes update` smoke test. Pins nothing: it checks that the core seams this plugin depends on still exist with
the shapes it uses, then runs one request end to end against the CURRENT hermes-agent checkout in a temp HERMES_HOME.

    <venv-with-hermes-agent>/bin/python -m pytest tests/py/test_smoke.py
"""

from __future__ import annotations

import inspect

from conftest import GOOD, bearer


def test_core_seams_still_have_the_shapes_we_use():
    from hermes_cli import kanban_db, kanban_db_connect
    from hermes_cli.dashboard_auth import DashboardAuthProvider, TokenPrincipal, token_auth

    params = inspect.signature(kanban_db.create_task).parameters
    for name in ("title", "body", "assignee", "created_by", "triage", "idempotency_key", "board"):
        assert name in params, f"kanban_db.create_task lost parameter {name!r}"
    assert callable(kanban_db.init_db) and callable(kanban_db_connect.connect)
    assert DashboardAuthProvider.supports_token is False and DashboardAuthProvider.supports_session is True
    assert {"principal", "provider", "scopes"} <= set(TokenPrincipal.__dataclass_fields__)
    for fn in ("register_token_route", "is_token_route", "authenticate_token", "token_auth_middleware"):
        assert callable(getattr(token_auth, fn)), f"token_auth.{fn} is gone"


def test_end_to_end_create_through_real_middleware(client, home):
    r = client.post("/api/plugins/hermes-triage-intake/intake", json={"title": "smoke", "idempotency_key": "smoke-1"}, headers=bearer(GOOD))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "triage"
    again = client.post("/api/plugins/hermes-triage-intake/intake", json={"title": "smoke", "idempotency_key": "smoke-1"}, headers=bearer(GOOD))
    assert again.json()["deduped"] is True and again.json()["id"] == r.json()["id"]
    assert client.post("/api/plugins/hermes-triage-intake/intake", json={"title": "smoke"}).status_code == 401
