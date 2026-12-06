## Why

Mason wants to capture a card from his iPhone with an iOS Shortcut. The dashboard is login-gated and its session token is per process, so a Shortcut needs a long-lived, revocable credential that can do exactly one thing: create a Triage card.

## What Changes

- New dashboard plugin `hermes-triage-intake` (own public repo, installed into `~/.hermes/plugins`).
- Capability `triage-intake`: `POST /api/plugins/hermes-triage-intake/intake` behind a bearer token, a token-only dashboard auth provider, an in-process rate limiter and a token file that reloads on change.
- A smoke test that re-checks the core seams the plugin depends on after `hermes update`.
- HKB how-to and rotation doc (written in the hermes repo, not here).

## Non-goals

Reading the board, setting an assignee, attachments, any model call, any change to hermes-agent core, a new tunnel hostname or proxy, token generation (Mason does that).

## Impact

- Adds one write-capable, token-authenticated route to the dashboard. A leaked token can create junk Triage cards (bounded by the rate limit); it cannot read data or assign work. Revocation is deleting the line.
- Known core gap (see design.md): core's drain route does not check token scopes, so enabling the drain plugin would let this plugin's token reach it. Latent today; needs a core patch before the drain plugin is enabled.
