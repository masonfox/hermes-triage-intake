## 1. Verify assumptions
- [x] 1.1 Check provider attributes, route prefix, `create_task`, drain scope handling against live source; record findings (card t_ac9ea5dd and design.md)

## 2. Build
- [x] 2.1 Scaffold plugin (plugin.yaml, manifest, `register`)
- [x] 2.2 Token store and token-only provider
- [x] 2.3 Rate limiter
- [x] 2.4 Intake route (scope, size cap, validation, idempotency, response)

## 3. Verify
- [x] 3.1 Tests: auth, scope, limits, idempotency, extra fields, reload/revocation, rate limit, wiring
- [x] 3.2 Smoke test for use after `hermes update`
- [x] 3.3 CI: pytest against pinned hermes-agent, `hermes plugins validate`, `openspec validate --strict`

## 4. Ship
- [x] 4.1 README with install, Shortcut and rotation steps
- [x] 4.2 HKB how-to and rotation doc (hermes repo)
- [ ] 4.3 Mason: install, enable, generate token, restart (see PR) — not verified at archive; owned by Mason
