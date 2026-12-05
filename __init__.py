"""hermes-triage-intake: bearer-token Triage card capture for an iOS Shortcut.

``register()`` adds a token-only dashboard auth provider (tokens read from a 0600 file, reloaded on change) and opts the
intake route into the core token-auth seam. The route itself lives in ``dashboard/plugin_api.py``.
"""

from __future__ import annotations

import importlib.util
import logging
import sys
from pathlib import Path

logger = logging.getLogger("hermes_plugins.hermes_triage_intake")
_AUTH_MODULE = "hermes_triage_intake_auth"


def _load_auth():
    """Load ``dashboard/auth.py`` once under a fixed module name, shared with plugin_api (the plugin host imports
    files standalone, so there is no package to import from)."""
    if _AUTH_MODULE not in sys.modules:
        path = Path(__file__).resolve().parent / "dashboard" / "auth.py"
        spec = importlib.util.spec_from_file_location(_AUTH_MODULE, path)
        module = importlib.util.module_from_spec(spec)
        sys.modules[_AUTH_MODULE] = module
        spec.loader.exec_module(module)
    return sys.modules[_AUTH_MODULE]


def register(ctx) -> None:
    auth = _load_auth()
    handle = ctx.register_dashboard_auth_provider(auth.TriageIntakeProvider(auth.default_store()))
    if handle is None:  # core warned (wrong type, duplicate name, or non-launch scope); do not open the route
        logger.warning("triage-intake: auth provider was not registered; the intake route stays closed")
        return
    from hermes_cli.dashboard_auth.token_auth import register_token_route

    register_token_route(auth.INTAKE_PATH)
    logger.info("triage-intake: registered token route %s", auth.INTAKE_PATH)


__all__ = ["register"]
