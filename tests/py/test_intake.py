from __future__ import annotations

import json
import sqlite3

import pytest
from conftest import DRAIN, GOOD, GOOD2, bearer

URL = "/api/plugins/hermes-triage-intake/intake"


def cards(home):
    from hermes_cli.kanban_db_connect import connect

    with connect(board="default") as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM tasks ORDER BY created_at, id")]


def post(client, payload, token=GOOD, **kw):
    return client.post(URL, json=payload, headers=bearer(token) if token else {}, **kw)


# ---- auth ----------------------------------------------------------------------------------------------------------

def test_no_token_is_401(client, home):
    assert post(client, {"title": "x"}, token=None).status_code == 401
    assert cards(home) == []


def test_wrong_token_is_401(client, home):
    assert post(client, {"title": "x"}, token="n" * 45).status_code == 401
    assert cards(home) == []


def test_valid_token_creates_triage_card_with_fixed_fields(client, home):
    r = post(client, {"title": "  Call the plumber  ", "body": "re: kitchen sink"})
    assert r.status_code == 200
    assert set(r.json()) == {"id", "status", "deduped"}  # nothing else leaks
    assert r.json()["status"] == "triage" and r.json()["deduped"] is False
    (card,) = cards(home)
    assert card["id"] == r.json()["id"]
    assert (card["title"], card["body"]) == ("Call the plumber", "re: kitchen sink")
    assert card["status"] == "triage" and card["assignee"] is None and card["created_by"] == "ios-shortcut"


# ---- scope ---------------------------------------------------------------------------------------------------------

def test_drain_token_gets_403_on_intake(client, home, seam):
    """A valid token from another provider authenticates at the shared seam but must not pass the scope check."""
    from plugins.dashboard_auth.drain import DrainSecretProvider

    registry, _ = seam
    registry.register_provider(DrainSecretProvider(secret=DRAIN))
    r = post(client, {"title": "x"}, token=DRAIN)
    assert r.status_code == 403
    assert cards(home) == []


def test_missing_principal_fails_closed(plugin, home):
    """plugins.isolation=host forwards requests without request.state.token_principal; the handler must not create."""
    import asyncio

    from fastapi import Request

    _, _, api = plugin
    request = Request({"type": "http", "method": "POST", "path": URL, "headers": [], "state": {}})
    assert asyncio.run(api.intake(request)).status_code == 403
    assert cards(home) == []


def test_triage_token_scope_is_only_triage_intake(app, seam):
    """What the core seam hands to every route for our token: one scope, a stable principal."""
    from hermes_cli.dashboard_auth.token_auth import authenticate_token
    from starlette.requests import Request

    request = Request({"type": "http", "method": "POST", "path": URL, "headers": [(b"authorization", f"Bearer {GOOD}".encode())]})
    principal, unreachable = authenticate_token(request)
    assert unreachable is None
    assert (principal.principal, principal.provider, principal.scopes) == ("ios-shortcut", "triage-intake", ("triage-intake",))


def _drain_app(seam):
    from fastapi import FastAPI
    from hermes_cli.dashboard_auth.token_auth import register_token_route, token_auth_middleware
    from hermes_cli.web_routers.actions import router as actions_router
    from plugins.dashboard_auth.drain import DRAIN_ROUTE_PATH, DrainSecretProvider

    registry, _ = seam
    registry.register_provider(DrainSecretProvider(secret=DRAIN))
    register_token_route(DRAIN_ROUTE_PATH)
    application = FastAPI()
    application.include_router(actions_router)
    application.middleware("http")(token_auth_middleware)
    return application


@pytest.mark.xfail(strict=True, reason=(
    "KNOWN CORE GAP: core's gateway_drain handler never checks token scopes, so once the drain plugin is enabled any "
    "token-provider's bearer (including ours) is accepted there. Plugin-side fix is impossible; needs a core patch. "
    "This xfail flips to a failure (XPASS) the day core starts enforcing scope, prompting removal of the marker."))
def test_triage_token_is_rejected_on_drain_route(app, seam, home, monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr("gateway.drain_control.write_drain_request", lambda **kw: {"suppress_notification": False})
    monkeypatch.setattr("gateway.drain_control.clear_drain_request", lambda: False)
    with TestClient(_drain_app(seam)) as c:
        assert c.post("/api/gateway/drain", json={"action": "cancel"}, headers=bearer(GOOD)).status_code in (401, 403)


def test_drain_token_still_works_on_drain_route(app, seam, monkeypatch):
    """Control for the xfail above: the drain route itself is reachable with the drain secret, so the xfail is about scope."""
    from fastapi.testclient import TestClient

    monkeypatch.setattr("gateway.drain_control.clear_drain_request", lambda: False)
    with TestClient(_drain_app(seam)) as c:
        assert c.post("/api/gateway/drain", json={"action": "cancel"}, headers=bearer(DRAIN)).status_code == 200
        assert c.post("/api/gateway/drain", json={"action": "cancel"}, headers=bearer("x" * 45)).status_code == 401


# ---- validation and limits -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("extra", [{"assignee": "dev"}, {"triage": False}, {"parents": ["t_1"]}, {"created_by": "me"}, {"board": "ops"}])
def test_extra_fields_rejected(client, home, extra):
    r = post(client, {"title": "x", **extra})
    assert r.status_code == 422
    assert cards(home) == []


@pytest.mark.parametrize("title", ["", "   ", "x" * 201, "line\nbreak", "tab\there", "nul\x00", 5, None])
def test_bad_titles_rejected(client, home, title):
    assert post(client, {"title": title}).status_code == 422
    assert cards(home) == []


def test_title_limits_inclusive_and_error_does_not_echo(client, home):
    assert post(client, {"title": "x" * 200}).status_code == 200
    r = post(client, {"title": "secret-ish\nvalue"})
    assert r.status_code == 422 and "secret-ish" not in r.text


def test_body_limit_8kb(client, home):
    assert post(client, {"title": "ok", "body": "b" * 8192}).status_code == 200
    assert post(client, {"title": "too big", "body": "b" * 8193}).status_code == 422
    assert post(client, {"title": "multibyte", "body": "é" * 4097}).status_code == 422  # 8194 bytes
    assert len(cards(home)) == 1


def test_body_over_16kb_is_413_with_content_length(client, home):
    r = client.post(URL, content=b'{"title":"x","body":"' + b"b" * 17000 + b'"}', headers={**bearer(GOOD), "content-type": "application/json"})
    assert r.status_code == 413 and cards(home) == []


def test_chunked_body_over_16kb_is_413_without_content_length(client, home):
    def chunks():
        yield b'{"title":"x","body":"'
        for _ in range(20):
            yield b"b" * 1000
        yield b'"}'

    r = client.post(URL, content=chunks(), headers={**bearer(GOOD), "content-type": "application/json"})
    assert r.status_code == 413 and cards(home) == []


def test_invalid_json_is_400(client, home):
    r = client.post(URL, content=b"{not json", headers=bearer(GOOD))
    assert r.status_code == 400 and cards(home) == []
    assert client.post(URL, content=b"[1,2]", headers=bearer(GOOD)).status_code == 422


# ---- idempotency ---------------------------------------------------------------------------------------------------

def test_idempotency_key_dedupes_and_is_prefixed(client, home):
    first = post(client, {"title": "once", "idempotency_key": "shortcut-run-1"}).json()
    second = post(client, {"title": "once again", "idempotency_key": "shortcut-run-1"}).json()
    assert first["deduped"] is False and second["deduped"] is True and first["id"] == second["id"]
    (card,) = cards(home)
    assert card["idempotency_key"] == "ios:shortcut-run-1" and card["title"] == "once"
    other = post(client, {"title": "different", "idempotency_key": "shortcut-run-2"}).json()
    assert other["id"] != first["id"] and other["deduped"] is False


def test_idempotency_key_limits(client, home):
    assert post(client, {"title": "x", "idempotency_key": "k" * 129}).status_code == 422
    assert post(client, {"title": "x", "idempotency_key": "k" * 128}).status_code == 200
    assert post(client, {"title": "x", "idempotency_key": "bad\nkey"}).status_code == 422
    # no key => never deduped
    a, b = post(client, {"title": "same"}).json(), post(client, {"title": "same"}).json()
    assert a["id"] != b["id"] and not b["deduped"]


# ---- token file: reload, revocation, hygiene -----------------------------------------------------------------------

def test_new_token_accepted_and_revoked_without_restart(client, home, token_file):
    assert post(client, {"title": "a"}, token=GOOD2).status_code == 401
    token_file.write_text(f"{GOOD}\n{GOOD2}\n", encoding="utf-8")  # rotation step 1: add the new token
    assert post(client, {"title": "b"}, token=GOOD2).status_code == 200
    token_file.write_text(f"{GOOD2}\n", encoding="utf-8")  # step 2: drop the old one
    assert post(client, {"title": "c"}, token=GOOD).status_code == 401
    assert post(client, {"title": "d"}, token=GOOD2).status_code == 200
    token_file.unlink()  # kill switch
    assert post(client, {"title": "e"}, token=GOOD2).status_code == 401


def test_short_tokens_and_comments_are_ignored(client, home, token_file):
    token_file.write_text("# a comment\n\nshort-token\n" + GOOD2 + "\n", encoding="utf-8")
    assert post(client, {"title": "x"}, token="short-token").status_code == 401
    assert post(client, {"title": "x"}, token=GOOD2).status_code == 200


def test_group_readable_token_file_is_refused(client, home, token_file):
    token_file.chmod(0o644)
    assert post(client, {"title": "x"}).status_code == 401
    token_file.chmod(0o600)
    assert post(client, {"title": "x"}).status_code == 200


def test_tokens_never_logged(client, home, caplog, token_file):
    import logging

    caplog.set_level(logging.DEBUG)
    post(client, {"title": "x"})
    post(client, {"title": "y"}, token="w" * 45)
    token_file.chmod(0o644)
    post(client, {"title": "z"})
    assert GOOD not in caplog.text and "w" * 45 not in caplog.text


# ---- rate limit ----------------------------------------------------------------------------------------------------

def test_rate_limit_429_with_retry_after(client, home):
    codes = [post(client, {"title": f"n{i}"}).status_code for i in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429
    r = post(client, {"title": "again"})
    assert r.status_code == 429 and 1 <= int(r.headers["retry-after"]) <= 60
    assert len(cards(home)) == 10


def test_limiter_windows(plugin):
    _, _, api = plugin
    now = [0.0]
    lim = api._limits().RateLimiter(per_minute=10, per_hour=100, clock=lambda: now[0])
    for _ in range(10):
        assert lim.check() == 0
    assert lim.check() == 60  # next slot opens when the oldest hit leaves the 60 s window
    served = 10
    for minute in range(1, 20):  # 10 per minute until the hourly cap of 100 is hit
        now[0] = minute * 61.0
        for _ in range(10):
            if lim.check() == 0:
                served += 1
    assert served == 100
    assert lim.check() >= 1


# ---- wiring --------------------------------------------------------------------------------------------------------

def test_register_wires_provider_and_exact_route(plugin, seam):
    registry, token_auth = seam
    pkg, auth, api = plugin
    from conftest import FakeCtx
    from hermes_cli.dashboard_auth.base import assert_protocol_compliance

    ctx = FakeCtx(registry)
    pkg.register(ctx)
    (provider,) = ctx.registered
    assert_protocol_compliance(type(provider))
    assert (provider.supports_token, provider.supports_session) == (True, False)
    assert token_auth.is_token_route(auth.INTAKE_PATH)
    mounted = {"/api/plugins/hermes-triage-intake" + r.path for r in api.router.routes}
    assert auth.INTAKE_PATH in mounted  # the seam path and the router path agree


def test_register_leaves_route_closed_when_provider_rejected(plugin, seam):
    _, token_auth = seam
    pkg, auth, _ = plugin

    class RefusingCtx:
        def register_dashboard_auth_provider(self, provider):
            return None

    pkg.register(RefusingCtx())
    assert not token_auth.is_token_route(auth.INTAKE_PATH)


def test_manifest_and_plugin_yaml_agree():
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    manifest = json.loads((root / "dashboard" / "manifest.json").read_text())
    version = re.search(r"^version: (\S+)", (root / "plugin.yaml").read_text(), re.M).group(1)
    assert manifest["name"] == "hermes-triage-intake" and manifest["api"] == "plugin_api.py"
    assert manifest["version"] == version
