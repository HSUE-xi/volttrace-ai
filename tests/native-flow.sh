#!/bin/sh
# Run on Linux as an ordinary user with PostgreSQL 16, OpenSSL and Mosquitto on PATH.
set -eu
test "$(id -u)" -ne 0
umask 077
export TMPDIR="$(mktemp -d)"
export VT_ROOT="$TMPDIR/secrets" VT_SECRETS="$TMPDIR/secrets/db"
export VT_PG_HOST=127.0.0.1 VT_PG_PORT=55437 MQTT_HOST=127.0.0.1 MQTT_PORT=58883
export PGUSER=vt_owner PGHOST="$TMPDIR" PGPORT="$VT_PG_PORT" PGDATABASE=volttrace
mkdir -p "$VT_ROOT/db" "$VT_ROOT/broker" "$VT_ROOT/reader" "$VT_ROOT/writer" "$VT_ROOT/api"
sh infrastructure/bootstrap.sh
sh infrastructure/bootstrap.sh
initdb -D "$TMPDIR/pg" -U vt_owner -A scram-sha-256 \
    --pwfile="$VT_SECRETS/owner.password" --locale=C.UTF-8 >/dev/null
pg_ctl -D "$TMPDIR/pg" -l "$TMPDIR/database.log" \
    -o "-p $PGPORT -h 127.0.0.1 -k $TMPDIR" -w start
cleanup() {
    if test -n "${api:-}"; then kill -TERM "$api" 2>/dev/null || true; wait "$api" || true; fi
    if test -n "${worker:-}"; then kill -TERM "$worker" 2>/dev/null || true; wait "$worker" || true; fi
    if test -n "${broker:-}"; then kill -TERM "$broker" 2>/dev/null || true; wait "$broker" || true; fi
    pg_ctl -D "$TMPDIR/pg" -m fast -w stop
}
trap cleanup EXIT
trap 'exit 1' TERM INT
export PGPASSWORD="$(cat "$VT_SECRETS/owner.password")"
createdb volttrace
for script in infrastructure/postgres/*.sql tests/constraints.sql; do
    psql -Xq -v ON_ERROR_STOP=1 -f "$script" >/dev/null
done
python3 -m tests.check_isolation
python3 -m tests.auth_http seed | psql -Xq -v ON_ERROR_STOP=1 >/dev/null
unset PGPASSWORD
sed -e "s|listener 8883|listener $MQTT_PORT 127.0.0.1|" \
    -e "s|/run/vt/broker|$VT_ROOT/broker|g" \
    -e "s|/etc/volttrace|$PWD/infrastructure|" \
    infrastructure/mosquitto.conf > "$TMPDIR/mosquitto.conf"
mosquitto -c "$TMPDIR/mosquitto.conf" > "$TMPDIR/broker.log" 2>&1 &
broker=$!
sleep 1
kill -0 "$broker"
start_worker() {
VT_CREDENTIALS="$VT_ROOT/writer" python3 -m backend.integrations.mqtt.consumer \
    > "$TMPDIR/$1.log" 2>&1 &
worker=$!
for i in $(seq 1 80); do
    if grep -q Subscribed "$TMPDIR/$1.log"; then break; fi
    kill -0 "$worker"
    sleep 0.2
done
grep -q Subscribed "$TMPDIR/$1.log"
}
start_worker worker
VT_CREDENTIALS="$VT_ROOT/reader" timeout 75 python3 -m tests.live_flow
test "$(grep -c 'Discarded telemetry: conflict' "$TMPDIR/worker.log")" -eq 1
test "$(grep -c 'Discarded telemetry: rejected' "$TMPDIR/worker.log")" -eq 2
VT_CREDENTIALS="$VT_ROOT/api" python3 -m uvicorn backend.modules.events.api:app \
    --host 127.0.0.1 --port 58491 --no-access-log > "$TMPDIR/api.log" 2>&1 &
api=$!
for i in $(seq 1 80); do
    if grep -q 'Uvicorn running' "$TMPDIR/api.log"; then break; fi
    kill -0 "$api"
    sleep 0.2
done
grep -q 'Uvicorn running' "$TMPDIR/api.log"
VT_CREDENTIALS="$VT_ROOT/reader" timeout 45 python3 -m tests.live_events start "$TMPDIR/events.json"
kill -TERM "$worker"
wait "$worker" || true
worker=
start_worker restarted
VT_CREDENTIALS="$VT_ROOT/reader" timeout 45 python3 -m tests.live_events finish "$TMPDIR/events.json"
pg_ctl -D "$TMPDIR/pg" -l "$TMPDIR/database.log" -w restart
export PGPASSWORD="$(cat "$VT_SECRETS/owner.password")"
test "$(psql -XAtc 'SELECT count(DISTINCT message_id) FROM telemetry')" -eq 130
test "$(psql -XAtc 'SELECT count(*) FROM events')" -eq 3
test "$(psql -XAtc "SELECT count(*) FROM pg_tables WHERE schemaname='public'")" -eq 21
unset PGPASSWORD
echo 'PASS: 21 public tables, approval constraints, 130 unique readings and 3 events after restart.'
