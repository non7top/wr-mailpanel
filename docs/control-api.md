# Contract: control API (version 1)

Draft, 2026-10-22. One API for the inventory system and the operator panel; the panel uses it too (FR-026). Served by `controld`. Mailu's own REST API is never exposed; `controld` calls it server-side.

## Transport and authentication

- Reachable only through the reverse proxy (TLS, IP allow-list ending in `deny all`). Any other source address is refused before a credential is checked (FR-027).
- nginx checks a per-caller bearer token (`Authorization: Bearer ...`) and passes the caller's name to `controld` in `X-Relay-Caller`. `controld` listens only to nginx and trusts that header from nowhere else. Tokens are generated on the node and kept in nginx's configuration, never in the database, logs or responses.
- Each caller has a permission set in the `api_clients` table. A request outside it gets `403` and is recorded (US-9 scenario 4). A revoked caller gets `401`. Revoking one caller does not touch the others.
- Base path `/api/v1`. Within v1 only additive changes are made; a removal needs `/api/v2` and a deprecation period (FR-030). A machine-readable description (OpenAPI) is generated from the code and served at `/api/v1/openapi.json`.

## Conventions

- JSON in and out. Errors: `{"error": "<code>", "detail": "<text>"}`.
- Safe to repeat (FR-028): creating an object that already exists in the requested state returns `200` with `"changed": false`; creating one that exists in a different state returns `409` with the current state. Deleting an absent object returns `200` with `"changed": false`.
- Concurrent edits: every identity has an `ETag`; `PATCH` takes `If-Match`, a mismatch returns `412`.
- Passwords are accepted in request bodies only, are never returned, and never appear in logs or history (FR-029).
- Every change is written to the history with caller, time, object and outcome.

## Operations

| Method and path | Permission | Purpose |
|---|---|---|
| `GET /identities`, `GET /identities/{login}` | `identities:read` | List or read identities |
| `POST /identities` | `identities:write` | Create identity and its Mailu mailbox: `login`, `password`, `cap_per_hour`, `queue_limit`, `owner`, `notes`, optional `display_name` (the Mailu displayed name, set only on create and not stored by the relay). A mailbox that already exists and was not made here is refused with `409` |
| `PATCH /identities/{login}` | `identities:write` | Change cap, queue limit, owner, notes |
| `DELETE /identities/{login}?queued=release\|delete` | `identities:write` | Remove identity and mailbox; the caller says what happens to queued mail |
| `PUT /identities/{login}/password` | `identities:write` | Set or reset the password; the old one stops working |
| `GET /identities/{login}/status` | `identities:read` | Counts in the last hour and day against the cap, queue size against the limit, queued messages with age and last error, held count, effective state, last error (FR-014) |
| `POST /identities/{login}/suspend`, `.../resume?disposition=release\|delete` | `identities:write` | Operator suspension with `reason`; recorded. `resume` needs `disposition` when mail is held and no hold is active |
| `PUT /identities/{login}/hold` | `holds:write` | Put on hold: `reason`, `indicator`, `indicator_value`. Repeat changes nothing (FR-023) |
| `DELETE /identities/{login}/hold` | `holds:write` | Lift the hold; query `disposition`: `release` or `delete` for the held mail. Lifting with no hold returns `changed: false`. No call releases mail of a suspended identity (`409`) |
| `GET /identities/{login}/held-messages` | `holds:read` | Held messages with score, reasons, recipients, size, age (FR-011) |
| `POST /held-messages/{queue_id}/release`, `.../delete` | `holds:write` | Act on one held message |
| `GET /mailboxes`, `POST /mailboxes`, `PATCH`, `DELETE`, `PUT .../password` | `mailboxes:read`, `mailboxes:write` | Non-sending mailboxes for webmail users |
| `GET /domains`, `POST /domains`, `DELETE /domains/{domain}` | `domains:read`, `domains:write` | Sending domains; creation makes the DKIM key through Mailu. `DELETE` removes the domain from Mailu only if this API created it, otherwise it is only unregistered |
| `GET /domains/{domain}/dns` | `domains:read` | Records to publish and each one's check against public DNS (FR-015) |
| `GET /messages?login=&since=&status=` | `messages:read` | Delivery log: message records, no bodies (FR-017) |
| `GET /alerts`, `POST /alerts/{id}/ack` | `alerts:read`, `alerts:write` | Open and acknowledged alerts |
| `GET /history?object=&since=` | `history:read` | Audit trail (FR-009, FR-024) |
| `GET /health` | none (nginx only) | Liveness of `controld`, `policyd` and the Mailu services; used by the node's monitoring |

## Behavior the tests must show

- Creating an identity twice returns `changed: false` the second time (SC-010).
- A hold on one identity leaves another identity's delivery unchanged (SC-009, FR-024).
- Setting a password makes the old one fail and the new one work, and no log line contains either.
- A caller without `holds:write` gets `403` on `PUT .../hold` and the refusal is in the history.
- A request from an address outside the allow-list never reaches `controld` (nginx refuses it).
