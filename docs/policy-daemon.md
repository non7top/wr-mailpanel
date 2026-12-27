# Contract: policy daemon (`policyd`)

The protocol is Postfix's policy delegation: Postfix sends `name=value` lines for one request ended by an empty line, and the service answers `action=<text>` followed by an empty line. Relevant Postfix 3.8+ settings are `smtpd_policy_service_timeout = 100s` and `smtpd_policy_service_default_action = 451 4.3.5 Server configuration problem`.

## Where it is attached

On Mailu's internal submission service (port 10025, where authenticated mail from the front proxy arrives), through `overrides/postfix`:

- at the recipient stage, to refuse a login that is at its queue limit before any message data is sent;
- at the end of message, to count the message and to hold it when needed.

Whether one policy service serves both stages and preserves Mailu's restriction list is covered by the scratch integration tests.

## Input used

`sasl_username` (the login), `sender`, `recipient_count`, `queue_id` (end of message), `protocol_state`, `size`. Requests without a `sasl_username` are answered `DUNNO` (no opinion); the From check and the rest of the restriction list still apply.

## Decisions

| Situation | Answer |
|---|---|
| Login unknown to `policyd`, or `sasl_username` differs from `sender` | `DUNNO` (Mailu's envelope check handles the mismatch; unknown logins are not our identities) |
| Login has an active hold or is suspended | `HOLD hold` (accepted, queued, not delivered) |
| Messages accepted in the last 3600 seconds are at or above `cap_per_hour` | `HOLD cap`, create a hold of source `cap` and raise an alert |
| Login already has `queue_limit` or more messages queued (recipient stage) | `450 4.7.1 queue limit reached, retry later`, raise an alert |
| Otherwise | `DUNNO`, and write one counter row at end of message |

## Failure behavior

- `policyd` down, slow or answering with an error: Postfix applies its default action, `451 4.3.5`, so mail is deferred and retried by the site and never accepted uncapped (fail closed).
- `policyd` answers from its SQLite state with no network calls, so one request takes well under the Postfix timeout.
- A health check (`GET /health` on the control API reports it) and an alert `policyd_down` cover the case where it has stopped; the sites' mail is only delayed while it is down.

## Queue count

The number of queued messages for a login is the number of its unfinished message records in the shared database. The `collector` creates a record when it reads the Postfix queue line for a new message and closes it on the final delivery status, so the count follows the log and lags it slightly; the limit is therefore approximate. `policyd` runs in its own container and has no access to `postqueue`.

## What the tests must show

- 61 messages in one minute from one login with `cap_per_hour = 60`: all 61 are accepted, the 61st and later are held, one alert is raised, another login's mail is delivered normally (SC-002, SC-003).
- A login with 1,000 messages queued gets a 4xx on the next submission and the other logins are unaffected.
- Stop `policyd`: submissions get a 451, nothing is delivered uncapped; start it and mail flows.
- Restart `policyd`: the counters survive (SQLite), so the cap is not reset by a restart.
