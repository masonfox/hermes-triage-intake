# triage-intake Specification

## Purpose

Let an iOS Shortcut capture a Triage card using a long-lived, revocable bearer token that can do exactly one thing: create a Triage card. The dashboard's own session token is per process and login-gated, so it cannot serve this role.

## Requirements

### Requirement: Authenticated capture only
The plugin SHALL expose `POST /api/plugins/hermes-triage-intake/intake`, reachable only with `Authorization: Bearer <token>` where the token is a line of the token file. Any other request SHALL be answered 401 by the core token seam before the handler runs. A token whose principal lacks the `triage-intake` scope, or a request with no token principal, SHALL be answered 403 and SHALL create nothing.

#### Scenario: No or wrong token
- **WHEN** the request has no bearer or an unknown bearer
- **THEN** the response is 401 and no card exists

#### Scenario: Another provider's token
- **WHEN** a valid token from a different provider (for example drain) is presented
- **THEN** the response is 403 and no card exists

### Requirement: Fixed card shape
Every accepted request SHALL create one card with `triage=True`, no assignee, `created_by="ios-shortcut"`, on the default board. The request body SHALL accept only `title`, `body` and `idempotency_key`; any other field SHALL be answered 422.

#### Scenario: Smuggled field
- **WHEN** the body contains `assignee`, `triage`, `parents`, `created_by` or `board`
- **THEN** the response is 422 and no card exists

### Requirement: Input limits
`title` SHALL be 1-200 characters after stripping and contain no control characters. `body` SHALL be at most 8 KB (UTF-8 bytes). `idempotency_key` SHALL be at most 128 characters. A request body over 16 KB SHALL be answered 413, whether or not Content-Length was sent. Malformed JSON SHALL be answered 400 and failed validation 422; neither response echoes submitted values.

#### Scenario: Oversized body
- **WHEN** a chunked request without Content-Length exceeds 16 KB
- **THEN** the response is 413 and no card exists

### Requirement: Idempotent replay
When `idempotency_key` is given the plugin SHALL store it as `ios:<key>`. A later request with the same key SHALL return the existing card's id with `deduped: true` and SHALL NOT create another card.

#### Scenario: Replay
- **WHEN** the same key is posted twice
- **THEN** both responses carry the same id, the second has `deduped: true`, and one card exists

### Requirement: Minimal response
A successful response SHALL contain exactly `id`, `status` and `deduped`.

#### Scenario: No board data
- **WHEN** a card is created
- **THEN** the response keys are exactly `id`, `status`, `deduped`

### Requirement: Rate limit
The plugin SHALL allow at most 10 requests per minute and 100 per hour and SHALL answer further requests 429 with a `Retry-After` header, creating nothing.

#### Scenario: Eleventh request in a minute
- **WHEN** eleven requests arrive within 60 seconds
- **THEN** the first ten succeed and the eleventh is 429 with Retry-After

### Requirement: Revocable tokens without restart
Tokens SHALL be read from `<HERMES_HOME>/secrets/triage-intake.tokens` (one per line, at least 32 characters), reloaded when the file changes. The plugin SHALL accept no token if the file is missing or readable by group or others. Tokens SHALL NOT be logged or returned.

#### Scenario: Rotation and kill switch
- **WHEN** a new token line is added, the old line removed, or the file deleted
- **THEN** the next request reflects it with no restart

### Requirement: Fail closed
The route SHALL be registered as a token route only when core accepted the plugin's auth provider.

#### Scenario: Provider refused
- **WHEN** core rejects the provider registration
- **THEN** the intake path is not a token route
