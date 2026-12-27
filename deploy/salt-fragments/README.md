# Override fragments for the Mailu relay (verified on the local scratch stack, Mailu 2024.06.66)

Appended in order to Mailu's `overrides/postfix/postfix.cf` and `postfix.master` during deployment
(for example via Salt's `fragments` hook). Mailu applies these files line by line
with `os.system('postconf -e "<line>"')` and `os.system('postconf -Me "<line>"')`, so:

- every `$` must be written `\$` (the shell would otherwise expand it to nothing);
- a master override line is `service/type=<full master.cf fields>` and restates the whole service
  (here `10025/inet=10025 inet n - n - - smtpd -o ...`), it does not append one option.

`postfix.cf.frag` adds the policy daemon to Mailu's own `check_ratelimit` macro, which the internal
submission service (10025) already evaluates, and `postfix.master.frag` restates that service with
an end-of-data policy check added. The rest of the 10025 line is Mailu's own (copy it again when
the Mailu version changes: `docker compose exec smtp postconf -M 10025/inet`).

The Rspamd rule `relayd/rspamd/from_login.lua` is bind-mounted into the antispam container as
`/etc/rspamd/rspamd.local.lua` (Rspamd's own `dofile` hook). It is NOT placed in `overrides/rspamd`:
Mailu copies override files into `local.d`, which Rspamd does not load as Lua.
