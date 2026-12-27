# Data Model: Outgoing Mail Relay and Panel

Our state lives in one SQLite database (WAL mode) on a volume shared by `policyd`, `controld` and `collector`. Mailu keeps its own data (users, domains, tokens, DKIM keys, mail); we hold a reference to it and change it only through its REST API.

## Identity

An identity is a sending site's rules. Its key is the fixed From address, which is also the Mailu mailbox address and the SASL login.

| Field | Notes |
|---|---|
| `login` | Primary key. Lower-case address, for example `site@example.test`. Equals the fixed From address (FR-004) |
| `owner`, `notes` | Free text for the operator |
| `cap_per_hour` | Default 60 (FR-003). Counted per accepted message over a sliding hour |
| `queue_limit` | Default 1000 (FR-035). Waiting, deferred and held messages together |
| `state` | `active` or `suspended` |
| `created_at`, `updated_at` | |

Rules: `login` must belong to a sending domain we control (edge case in the spec). Creating an identity creates the Mailu mailbox through Mailu's API; deleting one removes it there and decides what happens to its queued mail (the caller chooses release or delete). No aliases may point at the mailbox.

## Hold

A hold pauses one identity's delivery: new mail is accepted and queued, already queued mail is held by the controller, nothing is delivered.

| Field | Notes |
|---|---|
| `id` | |
| `login` | Foreign key to identity |
| `source` | `cap` (created by `policyd`), `spam` (assessment), `system` (abuse rules), `caller` (external system), `operator` |
| `caller` | Name of the API client or operator |
| `reason`, `indicator`, `indicator_value` | The triggering indicator and its value (FR-023) |
| `created_at`, `lifted_at`, `lifted_by` | An active hold has no `lifted_at` |
| `disposition` | On lift: `release` or `delete` for the queued mail |

State: an identity's effective state is `deliver` or `paused`. It is `paused` when it is suspended or has at least one active hold (the stricter state wins, both recorded, per the edge case). Crossing the cap creates a hold with source `cap` and an alert; it stays until an operator or the external system lifts it (FR-021, FR-022). Repeating a hold request, or lifting an identity that has no active hold, changes nothing and says so (FR-023).

## Suspension record

`id`, `login`, `kind` (`suspend` or `resume`), `actor` (`system`, an operator, or an API client name), `reason`, `created_at`. Append only (FR-009).

## Held message

A message awaiting a decision. Exists only while it is held.

| Field | Notes |
|---|---|
| `queue_id` | Primary key, the Postfix queue id |
| `login` | |
| `reason` | `cap`, `hold`, `spam`, `manual` |
| `score`, `symbols` | Rspamd result, for review (FR-011) |
| `recipients`, `size`, `held_at` | Recipient addresses are kept only for held messages, deleted when the message is released or deleted |

No subject or body is stored. The operator can view a held message's content only through a controller action that reads it from the queue, and that action is recorded.

## Message record (delivery log)

One row per accepted message, written by the `collector`. No body, no subject (FR-017).

| Field | Notes |
|---|---|
| `queue_id`, `message_id` | Join keys across Postfix and Rspamd lines |
| `login`, `sender` | Equal by FR-004; both kept so a violation is visible |
| `recipient_count`, `recipient_domains` | Domains only |
| `size`, `score`, `action`, `symbols` | From Rspamd |
| `received_at`, `status`, `last_dsn`, `last_reply`, `attempts`, `finished_at` | From Postfix: sent, deferred, bounced, expired, held |

Full recipient addresses appear only in the statistics feature's failure samples, with the short retention defined there.

## Counter (policy hot path)

`login`, `ts`: one row per accepted message, written by `policyd`, pruned after two hours. The count of rows in the last 3600 seconds is the rolling-hour count. The queue count per login comes from unfinished `message_records` rows.

## Sending domain

`domain` (primary key), `dkim_selector`, `mailu_ref`, `dns_status` (per record: expected value, found value, pass or fail), `checked_at`. Created through Mailu's API, which generates the DKIM key; the panel shows the records to publish (FR-015).

## Alert

`id`, `kind` (`suspension`, `cap_hold`, `queue_limit`, `queue_age`, `blocklisted`, `delivery_failures`, `policyd_down`), `login` (may be empty), `state` (`open`, `acknowledged`, `resolved`), `detail`, `created_at`, `delivered_at` (webhook push). Raised by `controld` from the message records and the Postfix queue (FR-016).

## API client

`name` (primary key), `permissions` (a list from the API's operation set), `revoked_at`, `last_used_at`. The bearer token is held in nginx (generated on the node), never in this database. The client name arrives in a header set by nginx.

## History (audit)

`id`, `ts`, `caller`, `action`, `object_type`, `object_id`, `outcome`, `detail`. Written for every API change, suspension, resumption, hold, release and limit change (FR-009, FR-029). Passwords and tokens never appear in `detail`.

## Relationships

```text
identity 1 --- * hold
identity 1 --- * suspension record
identity 1 --- * held message
identity 1 --- * message record
identity 1 --- * counter row
identity * --- 1 sending domain (by the domain part of the login)
API client 1 --- * history
```
