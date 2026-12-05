# hermes-triage-intake

A Hermes dashboard plugin that lets an iOS Shortcut drop a card into **Triage** with one authenticated request. No model calls, no board reads, no new server.

```
POST https://<dashboard host>/api/plugins/hermes-triage-intake/intake
Authorization: Bearer <token>
Content-Type: application/json

{"title": "Call the plumber", "body": "optional", "idempotency_key": "optional"}
```

Response (only these three fields): `{"id": "t_xxx", "status": "triage", "deduped": false}`.

| Status | Meaning |
| --- | --- |
| 401 | No or unknown token (answered by core's token seam) |
| 403 | Token is valid but not a triage-intake token |
| 413 | Request body over 16 KB |
| 422 | Bad or unknown field (title 1-200 chars, no control characters; body ≤ 8 KB; key ≤ 128 chars) |
| 429 | More than 10/minute or 100/hour; `Retry-After` says when to retry |

Every card is created with `triage=true`, no assignee, `created_by=ios-shortcut`, on the default board. `idempotency_key` is stored as `ios:<key>`; replaying it returns the same id with `deduped: true`.

## Install (Mason's steps, on the Mac mini)

```sh
git clone https://github.com/masonfox/hermes-triage-intake ~/.hermes/plugins/hermes-triage-intake
hermes plugins enable hermes-triage-intake      # or add it to plugins.enabled in ~/.hermes/config.yaml
mkdir -p ~/.hermes/secrets && (umask 177; python3 -c "import secrets;print(secrets.token_urlsafe(32))" >> ~/.hermes/secrets/triage-intake.tokens)
hermes gateway restart                          # from a separate shell; loads the plugin and its auth provider
```

Read the token with `cat ~/.hermes/secrets/triage-intake.tokens` and paste it into the Shortcut. Never paste it into chat.

## Tokens

`~/.hermes/secrets/triage-intake.tokens`: one token per line, at least 32 characters, `#` comments and blank lines ignored. The file must not be readable by group or others (`chmod 600`), or every token is refused. It reloads when it changes, so **no restart is needed** to add, rotate or revoke:

- Rotate: append a new line, update the Shortcut, delete the old line.
- Kill switch: delete the file (or empty it). Requests get 401 immediately.

Tokens are never logged or returned.

## Security notes

- The core token seam asks every token provider to verify a bearer, so a valid token from another provider reaches this route; the handler rejects it with 403 unless it carries the `triage-intake` scope.
- The reverse is **not** guaranteed: core's `/api/gateway/drain` handler does not check token scopes. While the bundled drain plugin is disabled (the default) that route is not token-authable. Do not enable the drain plugin until core enforces the drain scope (tracked in `openspec/changes/triage-intake-endpoint/design.md`; `test_triage_token_is_rejected_on_drain_route` is a strict xfail that flips when core is fixed).
- A leaked token can create junk Triage cards, bounded by the rate limit. It cannot read or assign anything.
- With `plugins.isolation: host` the request principal is not forwarded and the route returns 403 (fail closed).

## Develop

Tests run against the real hermes-agent source (kanban database, token seam):

```sh
uv venv venv && uv pip install --python venv/bin/python --override core-overrides.txt -e <hermes-agent> -r requirements-dev.txt
venv/bin/python -m pytest                    # 38 tests, 1 expected failure (core drain-scope gap)
venv/bin/python -m pytest tests/py/test_smoke.py   # after every `hermes update`
```

`core-overrides.txt` is the `[tool.uv] override-dependencies` list from hermes-agent's `pyproject.toml` (see `.github/workflows/ci.yml`). Work in a clone, never in the live plugin directory.

Spec: `openspec/changes/triage-intake-endpoint/`. MIT license.
