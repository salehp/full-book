#!/bin/sh
# Smoke test of the running Compose stack. Run it after `make up`:
#
#   make smoke          (starts the stack first)
#   sh infra/scripts/smoke.sh
#
# It checks what only a real start can show: the app is healthy, the queue was
# seeded with no model key, the app container holds no owner credential, and
# the gateways refuse a call that carries no caller token. It reads only. It
# approves nothing and changes no data.
set -eu

APP_URL="${APP_URL:-http://localhost:8000}"
COMPOSE="${COMPOSE:-docker compose}"
WANT_PLANS="${WANT_PLANS:-12}"

fail() { echo "FAIL: $1" >&2; exit 1; }
pass() { echo "ok    $1"; }

# 1. Health.
curl --fail --silent --show-error "$APP_URL/api/health" | grep -q '"status":"ok"' || fail "the app is not healthy"
pass "the app answers /api/health"

# 2. The migration job ran once and ended without an error.
state="$($COMPOSE ps --all --format '{{.Service}} {{.State}} {{.ExitCode}}' migrate)"
[ "$state" = "migrate exited 0" ] || fail "the migrate job did not finish cleanly: $state"
pass "the migrate job created the tables and exited 0"

# 3. The queue is seeded with no model key. The first start plans in the background.
count=0
tries=0
while [ "$tries" -lt 90 ]; do
    count="$(curl --fail --silent "$APP_URL/api/queue" | $COMPOSE exec -T app python -c 'import json,sys; print(len(json.load(sys.stdin)))')"
    [ "$count" -ge "$WANT_PLANS" ] && break
    tries=$((tries + 1))
    sleep 2
done
[ "$count" -ge "$WANT_PLANS" ] || fail "the queue has $count plans, expected at least $WANT_PLANS"
pass "the queue has $count plans"
curl --fail --silent "$APP_URL/api/status" | grep -q '"scripted":true' || fail "the app is not on the scripted model"
pass "the plans were made with the scripted model, with no key"

# 4. The app container has no owner connection and no admin secret.
held="$($COMPOSE exec -T app env | grep -c -E '^(ADMIN_DATABASE_URL|GATEWAYS_ADMIN_SECRET)=' || true)"
[ "$held" = "0" ] || fail "the app container holds an owner credential"
$COMPOSE exec -T app python -c '
from fullbook.config import get_settings
assert get_settings().admin_database_url is None, "the app has an owner connection"
' || fail "the app settings hold an owner connection"
pass "the app container holds no owner connection and no admin secret"

# 5. The app role cannot drop a table.
$COMPOSE exec -T app python -c '
import psycopg
from fullbook.config import get_settings
with psycopg.connect(get_settings().database_url.get_secret_value(), autocommit=True) as conn:
    assert conn.execute("SELECT current_user").fetchone()[0] == "fullbook_app"
    for statement in ("DROP TABLE audit_events", "DELETE FROM audit_events", "CREATE TABLE smoke (id int)"):
        try:
            conn.execute(statement)
        except psycopg.errors.InsufficientPrivilege:
            continue
        raise SystemExit(f"the app role was allowed to run: {statement}")
' || fail "the app role can change the schema or the audit trail"
pass "the app role cannot drop, create or empty a table"

# 6. The gateways are not on the host, and refuse a call with no caller token.
if curl --silent --max-time 2 http://localhost:8100/health >/dev/null 2>&1; then
    [ "${ALLOW_GATEWAYS_PORT:-0}" = "1" ] || fail "the gateways port is published on the host"
fi
pass "the gateways publish no port on the host"
$COMPOSE exec -T app python -c '
import asyncio
from fastmcp import Client

async def main():
    async with Client("http://gateways:8100/banking/mcp") as client:
        refused = await client.call_tool("get_accounts", {"household_id": "HH-0007"}, raise_on_error=False)
    assert refused.is_error and "Caller refused" in refused.content[0].text, refused

asyncio.run(main())
' || fail "the gateways answered a call with no caller token"
pass "the gateways refuse a call with no caller token"

# 7. There is no reset endpoint on the app.
code="$(curl --silent --output /dev/null --write-out '%{http_code}' -X POST "$APP_URL/api/demo/reset")"
case "$code" in 404|405) ;; *) fail "POST /api/demo/reset answered $code" ;; esac
pass "the app has no reset endpoint"

echo "Smoke test passed."
