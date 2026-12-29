#!/usr/bin/env bash
# Creates secrets once, a self-signed certificate, then starts the scratch stack.
set -euo pipefail
cd "$(dirname "$0")"
umask 077
if [ ! -s mailu.env ]; then
  sed -e "s/__SECRET__/$(openssl rand -hex 16)/" -e "s/__TOKEN__/$(openssl rand -hex 24)/" \
      -e "s/__ADMINPW__/$(openssl rand -hex 12)/" mailu.env.template > mailu.env
fi
mkdir -p certs
if [ ! -s certs/cert.pem ]; then
  openssl req -x509 -newkey rsa:2048 -nodes -days 30 -subj "/CN=mail.scratch.test" \
    -keyout certs/key.pem -out certs/cert.pem 2>/dev/null
fi
if [ ! -s relay.env ]; then
  printf 'MAILU_API_TOKEN=%s\nMAILU_URL=http://front\nRELAY_DB=/data/relay.db\nPOSTFIX_QUEUE_URL=unix:///run/pqrpc/rpc.sock\nRELAY_IP=127.0.0.1\nRELAY_HOSTNAME=mail.scratch.test\nPOLICYD_CHECK=policyd:10040\n' \
    "$(sed -n 's/^API_TOKEN=//p' mailu.env)" > relay.env
fi
export DOCKER_GID_HOST=$(stat -c %g /var/run/docker.sock)
docker compose -p mailscratch -f compose.yml up -d "$@"
