# Changelog

## [0.4.0](https://github.com/non7top/wr-mailpanel/compare/v0.3.0...v0.4.0) (2026-12-30)


### ⚠ BREAKING CHANGES

* take the Docker socket away from the collector (log proxy or journald)

### Features

* take the Docker socket away from the collector (log proxy or journald) ([d8fce7b](https://github.com/non7top/wr-mailpanel/commit/d8fce7b40a7c6485b2efb60e5f7fd124d3f23c39))

## [0.3.0](https://github.com/non7top/wr-mailpanel/compare/v0.2.0...v0.3.0) (2026-12-30)


### ⚠ BREAKING CHANGES

* move the alert watcher from controld into its own alerter service
* run Postfix queue commands through postfix-queue-rpc

### Features

* move the alert watcher from controld into its own alerter service ([143b2fe](https://github.com/non7top/wr-mailpanel/commit/143b2fed06bb53084841b18b7a82b8471f14a488))
* run Postfix queue commands through postfix-queue-rpc ([0e0bbc0](https://github.com/non7top/wr-mailpanel/commit/0e0bbc0568432308d6fd7ff253f0ea2a204da180))


### Bug Fixes

* **domains:** delete from Mailu only the domains relayd created ([d930204](https://github.com/non7top/wr-mailpanel/commit/d93020458b7bab3531ce733f362f1d22ee4ee759))
* **holds:** never release mail of a suspended identity ([5aade3d](https://github.com/non7top/wr-mailpanel/commit/5aade3d6336092c3e243ce2c89f9bde939c3a248))
* **holds:** re-hold queued mail when hold or suspend is repeated ([22a30e4](https://github.com/non7top/wr-mailpanel/commit/22a30e468755e90e6281ed5e1dbf46fecd0c1404))
* **identities:** let resume release or delete the mail suspension held ([99da8d8](https://github.com/non7top/wr-mailpanel/commit/99da8d8a27114340635d171efc5a5fb7572c3756))
* **identities:** refuse to take over a mailbox relayd did not create ([f2903ae](https://github.com/non7top/wr-mailpanel/commit/f2903ae199194bc0cff55886dbbadd87ad12646e))
* **identities:** set the Mailu displayed name when creating a mailbox ([b826640](https://github.com/non7top/wr-mailpanel/commit/b826640ba3cdf614d294080b9b93c329a1cd4078))
* **identities:** set the Mailu displayed name when creating a mailbox ([aa6c36d](https://github.com/non7top/wr-mailpanel/commit/aa6c36d6fbb27d266d9f09674739e5c06eae6a58))
* **lint:** satisfy ruff 0.17 and mark FastAPI dependency calls as immutable ([2161d1a](https://github.com/non7top/wr-mailpanel/commit/2161d1af8a9a36b8968302098bf5731e361771e8))
* **release:** bump the image tag in compose files with each release ([aa01f08](https://github.com/non7top/wr-mailpanel/commit/aa01f089ef16868e39040dab9cd5ebe9374356d8))
* **release:** bump the image tag in compose files with each release ([99773b1](https://github.com/non7top/wr-mailpanel/commit/99773b163fdf996252f8ed4a00c3743f6ee2fea1))
* **scratch:** create certs/ before generating the certificate ([f007b43](https://github.com/non7top/wr-mailpanel/commit/f007b43d86c9377f8bebacab73583053f4051a28))
* stop the control API damaging mailboxes or releasing suspended mail ([e7fce60](https://github.com/non7top/wr-mailpanel/commit/e7fce6091ef6cd3a8b363b34fc3effb901dc61fa))


### Dependencies

* bump actions/setup-python from 6 to 7 in the github-actions group ([f952695](https://github.com/non7top/wr-mailpanel/commit/f952695c501a5ae4d7b2526887557cc05e9eaace))
* bump python in /docker in the docker group ([e0118ff](https://github.com/non7top/wr-mailpanel/commit/e0118ff082dfa581d8e7acca1b9c1921be401525))
* bump the pip group across 1 directory with 5 updates ([c290f02](https://github.com/non7top/wr-mailpanel/commit/c290f0257e7f30dda44609d32249be6ec620f237))
