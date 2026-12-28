#!/usr/bin/env bash
# Run from the repository root on an isolated Docker Compose validation host.
set -euo pipefail

docker version --format '{{.Server.Version}}'
docker compose version
work=$(mktemp -d)
project=evaluation-smoke-$(openssl rand -hex 6)
export EV_DB_PASSWORD="$(openssl rand -hex 24)"
export EV_OBJECT_PASSWORD="$(openssl rand -hex 24)"
export EV_SMOKE_CERTS="$work/certs"
compose=(docker compose --project-name "$project" -f apps/evaluation/compose.yaml)

cleanup() {
    local result=$?
    if [[ "$result" != 0 ]]; then
        "${compose[@]}" ps --all || true
    fi
    "${compose[@]}" down -v --remove-orphans || true
    rm -f -- "$work/tls.yaml" "$EV_SMOKE_CERTS/public.crt" "$EV_SMOKE_CERTS/private.key"
    rmdir -- "$EV_SMOKE_CERTS" "$work" || true
}
trap cleanup EXIT

check_ready() {
    "${compose[@]}" ps
    curl --noproxy 127.0.0.1 --fail --silent --show-error http://127.0.0.1:8916/api/evaluation/ready
    printf '\n'
}

echo "Validate standalone Compose and start PostgreSQL, MinIO and evaluation"
mkdir -p -- "$EV_SMOKE_CERTS"
"${compose[@]}" config --quiet
"${compose[@]}" up --build --detach --wait --wait-timeout 180
check_ready
echo "PASS: standalone Compose build, startup and ready"
"${compose[@]}" down -v --remove-orphans

openssl req -x509 -newkey rsa:2048 -nodes -sha256 -days 1 \
    -subj '/CN=objects' -addext 'subjectAltName=DNS:objects' \
    -keyout "$EV_SMOKE_CERTS/private.key" -out "$EV_SMOKE_CERTS/public.crt" 2>/dev/null
cat > "$work/tls.yaml" <<'YAML'
services:
  objects:
    command: ["server", "/data", "--certs-dir", "/tls"]
    volumes:
      - ${EV_SMOKE_CERTS:?}:/tls:ro
  evaluation:
    environment:
      EV_MINIO_TLS: "1"
      EV_MINIO_CA_FILE: /run/test-ca.pem
    volumes:
      - ${EV_SMOKE_CERTS:?}/public.crt:/run/test-ca.pem:ro
YAML
compose+=(-f "$work/tls.yaml")
"${compose[@]}" config --quiet
"${compose[@]}" up --detach --wait --wait-timeout 180
check_ready
"${compose[@]}" exec -T evaluation python - <<'PYTHON'
import os
from tempfile import TemporaryDirectory
from pathlib import Path
from urllib3.exceptions import SSLError
from apps.evaluation.storage import Storage

with TemporaryDirectory() as tmp:
    assert Storage(Path(tmp)).ready()
    os.environ.pop("EV_MINIO_CA_FILE")
    try:
        Storage(Path(tmp))
    except SSLError as exc:
        assert "CERTIFICATE_VERIFY_FAILED" in str(exc)
    else:
        raise AssertionError("self-signed certificate was accepted without the configured CA")
PYTHON
echo "PASS: MinIO TLS readiness with explicit CA, untrusted certificate rejected"
