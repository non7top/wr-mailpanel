# relayd (wr-mailpanel)

Addon services (`policyd`, `controld`, `collector`, `alerter`) and an Rspamd Lua rule running beside Mailu (`2024.06.66`) to provide per-identity outgoing rate caps, queue limits, holds, audit logging, and delivery telemetry.

## Components

- `relayd.policyd`: Postfix policy service (`:10040`) enforcing per-login rolling-hour caps (`HOLD cap`), active holds/suspensions (`HOLD hold`), and per-login queue limits (`450 4.7.1`). Fail-closed on Postfix (`451 4.3.5`).
- `relayd.controld`: FastAPI control API (`/api/v1`) and minimal operator panel (`/panel`) managing sending domains, identities, passwords, holds, held-message release/delete through [postfix-queue-rpc](https://github.com/non7top/postfix-queue-rpc), DNS checks, alerts, and `/messages/feed`. Writes Mailu state through Mailu's REST API only.
- `relayd.alerter`: Watches `policyd` (`policyd_down` alerts) and sends open alerts to `ALERT_WEBHOOK`.
- `relayd.collector`: Reads Postfix and Rspamd logs incrementally (container logs through an allowlisting proxy, or journald) and writes body-free delivery records into SQLite WAL.
- `relayd/rspamd/from_login.lua`: Rspamd prefilter rejecting authenticated submissions whose `From` header does not match `sasl_username`.

## Configuration

Settings can be provided via an optional TOML config file (`RELAY_CONFIG=/path/to/relayd.toml` with a `[relayd]` table or top-level keys), environment variables, or `<ENV>_FILE` secret files (environment overrides TOML):

- `RELAY_DB`: SQLite database path (default `/data/relay.db`)
- `MAILU_URL`: Mailu admin/front base URL (default `http://admin`)
- `MAILU_API_TOKEN` / `MAILU_API_TOKEN_FILE`: Mailu REST API token
- `RELAY_IP`, `RELAY_HOSTNAME`: Public relay IP and hostname required by `GET /api/v1/domains/{domain}/dns`
- `POLICYD_HOST`, `POLICYD_PORT`, `POLICYD_CHECK`: Policy daemon bind/healthcheck target (default `0.0.0.0:10040`, `policyd:10040`)
- `POSTFIX_QUEUE_URL` (required by `controld`; `http://...` or `unix:///...`), `POSTFIX_QUEUE_TOKEN` / `POSTFIX_QUEUE_TOKEN_FILE`
- `COLLECTOR_CONTAINERS` with `DOCKER_LOGS_URL` (container logs, see [deploy/docker-logs.conf.template](deploy/docker-logs.conf.template)), or `JOURNAL_MATCH` (journald, see [deploy/compose.journal.yml](deploy/compose.journal.yml))
- `CAP_WINDOW`, `DEFAULT_CAP`, `DEFAULT_QUEUE_LIMIT`, `MESSAGE_RETENTION_DAYS`, `CALLER_HEADER`, `ALERT_WEBHOOK`

See [deploy/compose.addons.yml](deploy/compose.addons.yml), [docker/compose.addons.example.yml](docker/compose.addons.example.yml), and [deploy/salt-fragments/README.md](deploy/salt-fragments/README.md) for deployment wiring.

## Development and tests

Tooling runs in disposable non-root containers via `Makefile`:

```sh
make lint       # ruff check relayd tests
make test       # pytest unit and contract suites
make lua-test   # lua tests for from_login.lua
make image      # build runtime container image
```

## Documentation

- [Control API contract](docs/control-api.md)
- [Policy daemon contract](docs/policy-daemon.md)
- [SQLite data model](docs/data-model.md)
- [Client integration guide](docs/integration.md)

## License

GNU General Public License v3.0 or later. See [LICENSE](LICENSE).
