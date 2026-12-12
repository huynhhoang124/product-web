#!/usr/bin/env bash
set -euo pipefail

image=${1:?Usage: smoke-test.sh IMAGE EXPECTED_SHA}
expected_sha=${2:?Expected application SHA is required}
prefix="product-smoke-$$-$RANDOM"
db="$prefix-db"
web="$prefix-web"
password=$(python -c 'import secrets; print(secrets.token_urlsafe(24))')

cleanup() {
  local status=$?
  if (( status != 0 )); then
    docker logs "$web" >&2 || true
    docker logs "$db" >&2 || true
  fi
  docker rm -fv "$web" "$db" >/dev/null 2>&1 || true
  docker network rm "$prefix" >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker network create "$prefix" >/dev/null
docker run -d --name "$db" --network "$prefix" \
  -e POSTGRES_USER=product -e POSTGRES_DB=product -e "POSTGRES_PASSWORD=$password" \
  postgres:16-alpine >/dev/null
docker run -d --name "$web" --network "$prefix" -p 127.0.0.1::8000 \
  -e "DB_HOST=$db" -e DB_PORT=5432 -e DB_USER=product \
  -e "DB_PASSWORD=$password" -e DB_NAME=product "$image" >/dev/null

test "$(docker exec "$web" id -u)" = 10001
address=$(docker port "$web" 8000/tcp)
python - "http://$address" "$expected_sha" <<'PY'
import json
import sys
import time
from urllib.request import Request, urlopen

base_url, sha = sys.argv[1:]

def request(path, method="GET", payload=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = Request(base_url + path, data=data, method=method,
                  headers={"Content-Type": "application/json"})
    with urlopen(req, timeout=3) as response:
        body = response.read()
        return response.status, json.loads(body) if body else None

deadline = time.monotonic() + 60
while True:
    try:
        assert request("/health/ready")[0] == 200
        break
    except OSError:
        if time.monotonic() >= deadline:
            raise
        time.sleep(1)

assert request("/health/live")[0] == 200
assert request("/version") == (200, {"sha": sha})
status, product = request("/products", "POST", {"name": "Smoke", "price": "1.25"})
assert status == 201
path = f"/products/{product['id']}"
assert request(path) == (200, product)
assert request(path, "DELETE") == (204, None)
print("Smoke test passed: health, version, PostgreSQL CRUD and UID 10001.")
PY
