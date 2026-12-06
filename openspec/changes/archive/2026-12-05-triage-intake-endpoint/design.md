## Context

Verified against hermes-agent v0.23.6 (a6d60eda): `hermes_cli/dashboard_auth/token_auth.py` lets a route opt in with `register_token_route(path)` (exact match). The middleware is outermost; it asks every provider with `supports_token` to `verify_token`, attaches `request.state.token_principal` on the first match, otherwise answers 401. The bundled drain plugin is the pattern for a token-only provider.

## Decisions

1. **Plugin, not webhook or proxy.** The webhook platform needs HMAC and routes to an agent or cron; a proxy needs a port, a service and a ~2.2 s CLI start. The token seam exists and runs in-process.
2. **Route path.** The plugin host mounts `plugin_api.py`'s router at `/api/plugins/<manifest name>/`, so the seam path is `/api/plugins/hermes-triage-intake/intake`. One constant feeds both, and a test asserts they agree.
3. **Scope check in the handler.** The seam tries every token provider, so any provider's token reaches this route. The handler requires `triage-intake` in `request.state.token_principal.scopes`, else 403. If the principal is missing (plugin host isolation forwards requests without it) the handler also returns 403.
4. **Direct `kanban_db`.** The handler calls `kanban_db.create_task` and `kanban_db_connect.connect(board="default")`. It does not import the kanban plugin's `plugin_api` (7 local edits). `deduped` is computed by looking up `ios:<key>` first, because `create_task` returns only an id.
5. **Body handling.** The handler reads the raw body with a 16 KB cap (Content-Length and chunked), then parses and validates itself. Order: 403, 413, 429, 400, 422. Validation errors name fields only and never echo values.
6. **Empty strings.** An empty `body` or `idempotency_key` (what a Shortcut sends for an empty variable) is treated as absent; an empty or whitespace `title` is rejected.
7. **Rate limit.** Sliding windows, 10 per 60 s and 100 per 3600 s, process-local; Retry-After is exact. It counts every request that passes the scope and size checks, including invalid ones, so a leaked token cannot probe unmetered.
8. **Token file.** `<HERMES_HOME>/secrets/triage-intake.tokens`, one token per line, `#` comments allowed, tokens under 32 chars ignored. The file is refused if group or others have any access. It is reloaded when (mtime, size) changes. Comparison is constant time against every token.
9. **Fail closed when the provider cannot register.** `register()` opens the route only if core accepted the provider.

## Core gap: drain route does not check scope

`gateway_drain` in `hermes_cli/web_routers/actions.py` reads only the principal's name. With the drain plugin enabled, a triage-intake bearer is accepted there. The plugin cannot prevent this. Today the drain plugin is not enabled (no `HERMES_DASHBOARD_DRAIN_SECRET`), so `/api/gateway/drain` is not a token route and a triage token gets 401. An `xfail(strict)` test records the gap and flips to a failure when core fixes it. Recommended follow-up: a core patch (through the patch queue) that requires the drain scope in `gateway_drain`, before the drain plugin is ever enabled.

## Risks

- Internals used: `kanban_db.create_task`, `kanban_db_connect.connect`, the token seam. `tests/py/test_smoke.py` checks their shapes after `hermes update`.
- Plugin API imports the hermes runtime; it only works inside Hermes.
- Rate limits reset on restart.
