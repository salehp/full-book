#!/bin/sh
# Check that traces arrive at the local viewer. Run through `make traces`,
# which starts the stack with the traces profile and the export address set.
#
# It asks the Ask agent one question, so that there is a run to trace without
# changing any plan. Then it asks Jaeger for a trace with a span for the run,
# for a graph node, for a tool call and for a model call, and fails if one is
# missing.
set -eu

APP_URL="${APP_URL:-http://localhost:8000}"
JAEGER_URL="${JAEGER_URL:-http://localhost:16686}"
COMPOSE="${COMPOSE:-docker compose}"

fail() { echo "FAIL: $1" >&2; exit 1; }

$COMPOSE exec -T app env | grep -q '^OTEL_EXPORTER_OTLP_ENDPOINT=http' \
    || fail "the app was started with no OTEL_EXPORTER_OTLP_ENDPOINT. Use: make traces"

curl --fail --silent --show-error -X POST "$APP_URL/api/ask" \
    -H 'Content-Type: application/json' \
    -d '{"question": "What is the cash position?", "household_id": "HH-0007"}' >/dev/null \
    || fail "the Ask question did not go through"
echo "ok    asked one question, to have a run to trace"

tries=0
until curl --fail --silent "$JAEGER_URL/api/services" | grep -q 'fullbook-app'; do
    tries=$((tries + 1))
    [ "$tries" -lt 30 ] || fail "Jaeger has seen no span from fullbook-app"
    sleep 2
done
echo "ok    Jaeger lists the service fullbook-app"

# The app sends spans in batches every few seconds, and the span of the whole
# run is the last to end, so each name is asked for until it is there.
for operation in ask.run "node ask.model" tool.call model.call; do
    encoded="$(printf '%s' "$operation" | sed 's/ /%20/g')"
    tries=0
    found=0
    while [ "$tries" -lt 20 ]; do
        found="$(curl --fail --silent "$JAEGER_URL/api/traces?service=fullbook-app&operation=$encoded&limit=1" \
            | $COMPOSE exec -T app python -c 'import json,sys; print(len(json.load(sys.stdin)["data"]))')"
        [ "$found" -ge 1 ] && break
        tries=$((tries + 1))
        sleep 2
    done
    [ "$found" -ge 1 ] || fail "no trace holds a span named $operation"
    echo "ok    a trace holds a span named \"$operation\""
done
echo "Traces arrive. Open $JAEGER_URL and pick the service fullbook-app."
