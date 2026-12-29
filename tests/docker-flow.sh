#!/bin/sh
# Run from the repository root on a local Linux Docker engine.
set -eu
endpoint=${DOCKER_HOST:-}
if [ -n "${DOCKER_CONTEXT:-}" ] || [ -z "$endpoint" ]; then
    endpoint=$(docker context inspect --format '{{.Endpoints.docker.Host}}')
fi
case "$endpoint" in
    unix://*) ;;
    *) echo 'Use a local Unix socket for this test.' >&2; exit 1 ;;
esac

nonce=$(od -An -N8 -tx1 /dev/urandom | tr -d ' \n')
test "${#nonce}" -eq 16
project="vtqa-$nonce"
echo "Integration project: $project"
dc() { docker compose -f compose.yaml -p "$project" --profile test "$@"; }
sql() { dc exec -T db psql -XAtq -v ON_ERROR_STOP=1 -U vt_owner -d volttrace -c "$1"; }
restart_checked() {
    id=$(dc ps -q "$1")
    before=$(docker inspect -f '{{.State.StartedAt}}' "$id")
    dc restart --no-deps "$1"
    for i in $(seq 1 60); do
        if [ "$(docker inspect -f '{{.State.Health.Status}}' "$id")" = healthy ]; then
            after=$(docker inspect -f '{{.State.StartedAt}}' "$id")
            test "$before" != "$after"
            echo "PASS: $1 restarted ($before -> $after) and healthy"
            return 0
        fi
        sleep 1
    done
    echo "Timeout waiting for $1" >&2
    return 1
}

dc config --quiet
label="label=com.docker.compose.project=$project"
existing=$(docker ps -aq --filter "$label")
volumes=$(docker volume ls -q --filter "$label")
networks=$(docker network ls -q --filter "$label")
test -z "$existing$volumes$networks"
all_volumes=$(docker volume ls -q)
if printf '%s\n' "$all_volumes" | grep -q "^${project}_"; then exit 1; fi
dc pull --policy missing db broker
dc build probe

# Only stop this run. Never remove containers or volumes, even on failure.
trap 'dc stop --timeout 15 || exit 1' EXIT
trap 'exit 1' INT TERM HUP
dc up --no-build --pull never -d --wait --wait-timeout 120 api
for network in devices storage; do
    test "$(docker network inspect -f '{{.Internal}}' "${project}_$network")" = true
done
test "$(sql "SELECT count(*) FROM pg_tables WHERE schemaname='public'")" = 21
test "$(sql 'SELECT (SELECT count(*) FROM telemetry)+(SELECT count(*) FROM events)')" = 0
dc exec -T db psql -Xq -v ON_ERROR_STOP=1 -U vt_owner -d volttrace < tests/constraints.sql >/dev/null
dc exec -T probe python -m tests.auth_http seed | dc exec -T db psql -Xq -v ON_ERROR_STOP=1 -U vt_owner -d volttrace >/dev/null
test "$(sql 'SELECT count(*) FROM auth_accounts')" = 6
consumer_id=$(dc ps -q consumer)
started=$(docker inspect -f '{{.State.StartedAt}}' "$consumer_id")
subscriptions() { dc logs --no-color consumer | grep -c 'Subscribed to telemetry at QoS 1'; }
initial=$(subscriptions)
restart_checked broker
for i in $(seq 1 30); do
    if [ "$(subscriptions)" -gt "$initial" ]; then break; fi
    sleep 1
done
test "$(subscriptions)" -gt "$initial"
test "$(docker inspect -f '{{.State.StartedAt}}' "$consumer_id")" = "$started"
echo 'PASS: consumer re-subscribed after broker restart without process replacement'
dc exec -T probe timeout 120 python -m tests.docker_check start
test "$(sql "SELECT count(*) FROM rule_progress WHERE site_id='HOME-001' AND asset_id='CIR-003' AND fault_type='overload' AND candidate_at=last_at")" = 1
echo 'PASS: clean schema, constraints and durable pending recovery'
restart_checked consumer
dc exec -T probe timeout 60 python -m tests.docker_check finish
test "$(dc logs --no-color consumer | grep -c 'Discarded telemetry: conflict')" = 1
test "$(dc logs --no-color consumer | grep -c 'Discarded telemetry: rejected')" = 2
restart_checked db
dc exec -T probe timeout 30 python -m tests.docker_check compare
dc exec -T db psql -Xq -v ON_ERROR_STOP=1 -U vt_owner -d volttrace < tests/approval-fixture.sql >/dev/null
dc exec -T probe timeout 90 python -m tests.investigation_http first
dc exec -T probe timeout 90 python -m tests.auth_http reject
dc exec -T db psql -Xq -v ON_ERROR_STOP=1 -U vt_owner -d volttrace < tests/revised-draft.sql >/dev/null
dc exec -T probe timeout 90 python -m tests.investigation_http second
dc exec -T probe timeout 90 python -m tests.auth_http approve
restart_checked db
dc exec -T probe timeout 30 python -m tests.auth_http persisted
dc exec -T probe timeout 30 python -m tests.investigation_http persisted
dc exec -T db psql -Xq -v ON_ERROR_STOP=1 -U vt_owner -d volttrace < tests/approval-check.sql >/dev/null
dc exec -T probe timeout 30 python -m tests.auth_http revoked
echo 'PASS: decision ownership, audit, RLS, persisted order and revoked sessions'
sql "SELECT 'COUNTS: ' || string_agg(format('%s=%s',relname,n), ', ' ORDER BY relname)
    FROM (SELECT 'events' relname,count(*) n FROM events
          UNION ALL SELECT 'telemetry',count(*) FROM telemetry
          UNION ALL SELECT 'investigations',count(*) FROM investigations
          UNION ALL SELECT 'evidence',count(*) FROM evidence
          UNION ALL SELECT 'tool_calls',count(*) FROM tool_calls
          UNION ALL SELECT 'drafts',count(*) FROM drafts
          UNION ALL SELECT 'draft_evidence',count(*) FROM draft_evidence
          UNION ALL SELECT 'approvals',count(*) FROM approvals
          UNION ALL SELECT 'work_orders',count(*) FROM work_orders
          UNION ALL SELECT 'auth_sessions',count(*) FROM auth_sessions
          UNION ALL SELECT 'audit_logs',count(*) FROM audit_logs) counts"
dc stop --timeout 15
trap - EXIT
for service in consumer db broker probe init api; do
    test "$(docker inspect -f '{{.State.ExitCode}}' "$(dc ps -aq "$service")")" = 0
done
echo 'PASS: all six containers exited cleanly'
