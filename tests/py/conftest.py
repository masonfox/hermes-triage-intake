"""Fixtures: a real FastAPI app with the REAL core token-auth middleware and registry, an isolated HERMES_HOME (so the
kanban database is a temp file), and the plugin loaded the way the plugin host loads it (by file path)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GOOD = "A" * 10 + "b" * 10 + "C" * 10 + "d" * 10 + "E" * 5  # 45 chars, test-only value
GOOD2 = "z9" * 20  # 40 chars, test-only value
DRAIN = "k3Jd9XqLm2VbT7sWz0YpNc4RhGfE8aUoIxQvB1tMyKw"  # 43 chars, test-only value (clears the drain entropy gate)


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def home(tmp_path, monkeypatch):
    import os

    # A developer shell (or a Hermes worker) carries HERMES_KANBAN_DB, HERMES_DELEGATED_CHILD_CONTEXT, ... that would
    # point the tests at the real board or fence writes. Start from a clean HERMES_* slate.
    for var in [v for v in os.environ if v.startswith(("HERMES_", "_HERMES"))]:
        monkeypatch.delenv(var)
    h = tmp_path / "hermes-home"
    (h / "secrets").mkdir(parents=True)
    monkeypatch.setenv("HERMES_HOME", str(h))
    token_file = h / "secrets" / "triage-intake.tokens"
    monkeypatch.setenv("TRIAGE_INTAKE_TOKEN_FILE", str(token_file))
    return h


@pytest.fixture
def token_file(home):
    path = home / "secrets" / "triage-intake.tokens"
    path.write_text(GOOD + "\n", encoding="utf-8")
    path.chmod(0o600)
    return path


@pytest.fixture
def plugin(home):
    """(package module, auth module, plugin_api module), freshly loaded for each test."""
    for name in ("hermes_triage_intake_auth", "hermes_triage_intake_limits", "hermes_triage_intake_pkg",
                 "hermes_triage_intake_api"):
        sys.modules.pop(name, None)
    pkg = _load("hermes_triage_intake_pkg", ROOT / "__init__.py")
    auth = pkg._load_auth()
    api = _load("hermes_triage_intake_api", ROOT / "dashboard" / "plugin_api.py")
    return pkg, auth, api


@pytest.fixture
def seam():
    """Clean core registries around a test, restoring whatever was there."""
    from hermes_cli.dashboard_auth import registry, token_auth

    saved_providers = dict(registry._providers)
    saved_routes = set(token_auth._token_routes)
    registry._providers.clear()
    token_auth.clear_token_routes()
    yield registry, token_auth
    registry._providers.clear()
    registry._providers.update(saved_providers)
    token_auth.clear_token_routes()
    token_auth._token_routes.update(saved_routes)


class FakeCtx:
    """Just enough of PluginContext: delegates to the core registry like the real hook does."""

    def __init__(self, registry):
        self.registry = registry
        self.registered = []

    def register_dashboard_auth_provider(self, provider):
        self.registry.register_provider(provider)
        self.registered.append(provider)
        return object()


@pytest.fixture
def app(plugin, seam, token_file):
    from fastapi import FastAPI

    from hermes_cli.dashboard_auth.token_auth import token_auth_middleware

    registry, _ = seam
    pkg, auth, api = plugin
    pkg.register(FakeCtx(registry))
    api.limiter = api._limits().RateLimiter(per_minute=10, per_hour=100)
    application = FastAPI()
    application.include_router(api.router, prefix=f"/api/plugins/{auth.PLUGIN_NAME}")
    application.middleware("http")(token_auth_middleware)  # outermost, as in the dashboard
    return application


@pytest.fixture
def client(app):
    from fastapi.testclient import TestClient

    with TestClient(app) as c:
        yield c


def bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}
