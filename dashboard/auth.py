"""Token store and the token-only auth provider for hermes-triage-intake.

Tokens are never logged and never returned. The store re-reads the file when its (mtime, size) changes, so editing or
deleting the file revokes immediately with no restart.
"""

from __future__ import annotations

import hmac
import logging
import os
import stat
from pathlib import Path
from typing import Optional

from hermes_cli.dashboard_auth import DashboardAuthProvider, TokenPrincipal

logger = logging.getLogger("hermes_plugins.hermes_triage_intake")

PLUGIN_NAME = "hermes-triage-intake"
INTAKE_PATH = f"/api/plugins/{PLUGIN_NAME}/intake"  # exact match is what register_token_route needs
SCOPE = "triage-intake"
PRINCIPAL = "ios-shortcut"
MIN_TOKEN_CHARS = 32
TOKEN_FILE_ENV = "TRIAGE_INTAKE_TOKEN_FILE"  # test/override hook; default is <HERMES_HOME>/secrets/triage-intake.tokens


def default_token_path() -> Path:
    override = os.environ.get(TOKEN_FILE_ENV, "").strip()
    if override:
        return Path(override)
    try:
        from hermes_constants import get_hermes_home

        home = Path(get_hermes_home())
    except Exception:
        home = Path.home() / ".hermes"
    return home / "secrets" / "triage-intake.tokens"


class TokenStore:
    """mtime-cached reader for a one-token-per-line file. Fails closed: a missing file, a file readable by group or
    others, or no line of at least ``MIN_TOKEN_CHARS`` all mean "no valid tokens"."""

    def __init__(self, path: Path | str | None = None):
        self._path = Path(path) if path is not None else None
        self._sig: Optional[tuple[int, int]] = None
        self._tokens: tuple[bytes, ...] = ()
        self._warned: Optional[str] = None

    @property
    def path(self) -> Path:
        return self._path if self._path is not None else default_token_path()

    def _warn_once(self, reason: str) -> None:
        if self._warned != reason:  # never include token text; counts and paths only
            self._warned = reason
            logger.warning("triage-intake: %s (%s)", reason, self.path)

    def tokens(self) -> tuple[bytes, ...]:
        path = self.path
        try:
            st = path.stat()
        except OSError:
            self._sig, self._tokens = None, ()
            return ()
        if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
            self._sig, self._tokens = None, ()
            self._warn_once("token file is accessible to group/others; refusing all tokens (chmod 600)")
            return ()
        sig = (st.st_mtime_ns, st.st_size)
        if sig == self._sig:
            return self._tokens
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except (OSError, UnicodeDecodeError):
            self._sig, self._tokens = None, ()
            self._warn_once("token file unreadable")
            return ()
        good: list[bytes] = []
        short = 0
        for raw in lines:
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            if len(line) < MIN_TOKEN_CHARS:
                short += 1
                continue
            encoded = line.encode("utf-8")
            if encoded not in good:
                good.append(encoded)
        if short:
            self._warn_once(f"ignored {short} token line(s) shorter than {MIN_TOKEN_CHARS} chars")
        else:
            self._warned = None
        self._sig, self._tokens = sig, tuple(good)
        return self._tokens

    def matches(self, candidate: str) -> bool:
        probe = candidate.encode("utf-8")
        found = False
        for token in self.tokens():  # no early exit: compare against every token
            found |= hmac.compare_digest(probe, token)
        return found


_default_store: Optional[TokenStore] = None


def default_store() -> TokenStore:
    global _default_store
    if _default_store is None:
        _default_store = TokenStore()
    return _default_store


class TriageIntakeProvider(DashboardAuthProvider):
    """Token-only provider: a matching bearer is vouched for as ``ios-shortcut`` with the single scope
    ``triage-intake``. It never mints sessions, so it is invisible to the cookie login flow."""

    name = "triage-intake"
    display_name = "Triage Intake (iOS Shortcut)"
    supports_token = True
    supports_session = False

    def __init__(self, store: TokenStore) -> None:
        self._store = store

    def verify_token(self, *, token: str) -> Optional[TokenPrincipal]:
        if token and self._store.matches(token):
            return TokenPrincipal(principal=PRINCIPAL, provider=self.name, scopes=(SCOPE,))
        return None

    def start_login(self, *, redirect_uri: str):
        raise NotImplementedError("triage-intake is a non-interactive service credential")

    def complete_login(self, *, code: str, state: str, code_verifier: str, redirect_uri: str):
        raise NotImplementedError("triage-intake is a non-interactive service credential")

    def verify_session(self, *, access_token: str):
        return None  # stacks harmlessly in the cookie-verify loop

    def refresh_session(self, *, refresh_token: str):
        raise NotImplementedError("triage-intake is a non-interactive service credential")

    def revoke_session(self, *, refresh_token: str) -> None:
        return None
