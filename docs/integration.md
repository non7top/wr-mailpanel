# Integrating an inventory client with the mail relay

The full API contract is `docs/control-api.md` in this repository.

## What the server is

- Mailu (Postfix, Dovecot, Rspamd, Roundcube) in Docker, plus `policyd` (per-login cap and queue limit, holds), `controld` (this API and the operator panel), `collector` (delivery log), and `alerter` (webhook alerts).
- Bitrix `webprostor.smtp` module: set Secure to `SSL`, not `TLS` (STARTTLS hangs against port 465).
- Outgoing first. Submission for sites: `<relay-hostname>` port 465, implicit TLS (587 is not served), login and password per site.
- Rules enforced by the relay: one login per site, and the login IS its one fixed From address (the envelope sender and the From header must equal it, otherwise the message is refused); at most 60 accepted messages per rolling hour per login by default (over that, the mail is accepted and paused, not refused); at most 1,000 queued messages per login (over that, a temporary refusal); mail over the cap or on hold waits in the queue until released or deleted.
- DKIM: one key per sending domain, selector `dkim`, signing automatic.

## API access

- Base URL: `https://<relay-hostname>:8080/api/v1` (TLS listener on the panel port, behind an IP allow-list).
- Authentication: `Authorization: Bearer <token>`. nginx checks the token and passes the caller name (`X-Relay-Caller`) on; there is no second credential.
- Tokens are generated on the node once and are never committed to git. Register the caller with `python -m relayd.controld.admin add-client <name>`.
- All calls are repeat-safe: create returns `changed: false` when the object already exists as requested, 409 when it exists differently.

## Typical client workflow

1. Per site: `POST /domains` once per sending domain (creates the domain and its DKIM key; the records to publish come from `GET /domains/{domain}/dns`), then `POST /identities` with `login` (the fixed From address), `password`, optional `cap_per_hour`, `queue_limit`, `owner`, `notes`, `display_name`. Change a cap with `PATCH /identities/{login}`; reset a password with `PUT /identities/{login}/password`; remove with `DELETE /identities/{login}?queued=release|delete` (required when mail is queued).
2. Per site status: `GET /overview` (all identities in one call) and `GET /identities/{login}/status`.
3. Holds: `PUT /identities/{login}/hold` with `reason`, `indicator`, `indicator_value`; `DELETE /identities/{login}/hold?disposition=release|delete`; list with `GET /identities/{login}/held-messages`. A hold affects only that login and is recorded with caller, reason and indicator.
4. Statistics: `GET /messages?login=&since=&status=` and `GET /messages/feed?after_seq=&epoch=` return the delivery log (no bodies, recipient domains only); `GET /alerts`, `GET /history`, and `GET /stats` expose events and bucketed counts.
