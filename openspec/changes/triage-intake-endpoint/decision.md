# Decision record

Disposition: **proceed** (Mason approved the design on t_dd491e8e; the build card t_ac9ea5dd is the apply).

## Verdicts
- Design author (dev, t_dd491e8e): recommend the plugin design.
- Reviewer (dev, same card, second run): approved; caveats were the route prefix, the missing `deduped`, and the proxy/Authorization conflict.
- Build run (t_ac9ea5dd): re-verified against hermes-agent v0.23.6. Confirmed attributes and prefix; corrected four points (below). No Orca fan-out: the plugin is tested against the live hermes-agent checkout on the Mac mini.

## Material changes from the approved design
1. The drain route does not check scope, so "a triage-intake token is rejected on drain's route" cannot be delivered from the plugin. Recorded as a strict xfail plus a recommended core patch. Latent while the drain plugin is disabled.
2. `deduped` is computed by a key lookup before `create_task`.
3. The 16 KB cap is enforced on the streamed body, not only on Content-Length.
4. The handler does not use the kanban plugin's `_board_conn`; it uses `kanban_db` and `kanban_db_connect` directly.
5. Empty `body` and `idempotency_key` are treated as absent; the token file is refused when group/others can read it.

## Evidence
`pytest` 38 passed, 1 xfailed (the drain-scope gap). See the PR for CI.
