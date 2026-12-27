export DOCKER_UID := $(shell id -u)
export DOCKER_GID := $(shell id -g)
RUN := docker compose -f docker/compose.dev.yml run --rm tool

.PHONY: build lint test shell image image-tar

build:
	docker compose -f docker/compose.dev.yml build

lint: build
	$(RUN) ruff check relayd tests

test: build
	$(RUN) pytest -q

shell: build
	$(RUN) bash

.PHONY: lua-test
lua-test:
	docker run --rm --user $(DOCKER_UID):$(DOCKER_GID) -v $(CURDIR):/w -w /w nickblah/lua:5.4 lua tests/lua/test_from_login.lua

VERSION := $(shell sed -n 's/^version = "\(.*\)"/\1/p' pyproject.toml)

image:
	docker build -f docker/Dockerfile --target runtime -t relayd:$(VERSION) .

image-tar: image
	mkdir -p dist
	docker save relayd:$(VERSION) | gzip > dist/relayd-$(VERSION).tar.gz
