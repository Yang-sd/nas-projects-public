#!/bin/sh
set -eu

BASE_URL="${AI_HUB_BASE_URL:-http://127.0.0.1:8190}"
TOKEN_FILE="${AI_HUB_TOKEN_FILE:-./secrets/ai_hub_token}"
TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TEMP_DIR"' EXIT INT TERM

fail() {
    printf 'smoke test failed: %s\n' "$1" >&2
    exit 1
}

expect_code() {
    actual="$1"
    expected="$2"
    label="$3"
    [ "$actual" = "$expected" ] || fail "$label returned HTTP $actual, expected $expected"
}

[ -r "$TOKEN_FILE" ] || fail "cannot read token file $TOKEN_FILE"
TOKEN="$(tr -d '\r\n' < "$TOKEN_FILE")"
[ -n "$TOKEN" ] || fail "token file is empty"
AUTH_HEADER="Authorization: Bearer $TOKEN"

curl -fsS "$BASE_URL/healthz" | jq -e '.status == "ok"' >/dev/null
curl -fsS "$BASE_URL/readyz" \
    | jq -e '
        .status == "ready"
        and .database == true
        and .ccSwitch == true
        and .worker == true
    ' >/dev/null

UNAUTHORIZED_CODE="$(curl -sS -o "$TEMP_DIR/unauthorized.json" -w '%{http_code}' "$BASE_URL/v1/status")"
expect_code "$UNAUTHORIZED_CODE" "401" "unauthenticated status request"
jq -e '.error.code == "unauthorized"' "$TEMP_DIR/unauthorized.json" >/dev/null

curl -fsS "$BASE_URL/v1/status" -H "$AUTH_HEADER" > "$TEMP_DIR/status.json"
EXECUTOR="$(jq -r '.executor' "$TEMP_DIR/status.json")"
[ "$EXECUTOR" = "mock" ] || fail "job smoke test requires AI_HUB_EXECUTOR=mock"

IDEMPOTENCY_KEY="nas-smoke-$(date +%s)-$$"
PAYLOAD='{"taskType":"project_report","prompt":"Return a short deployment status for the NAS AI task hub."}'
FIRST_CODE="$(curl -sS -o "$TEMP_DIR/first.json" -w '%{http_code}' \
    "$BASE_URL/v1/jobs" -H "$AUTH_HEADER" -H 'Content-Type: application/json' \
    -H "Idempotency-Key: $IDEMPOTENCY_KEY" --data "$PAYLOAD")"
expect_code "$FIRST_CODE" "202" "initial job submission"

SECOND_CODE="$(curl -sS -o "$TEMP_DIR/second.json" -w '%{http_code}' \
    "$BASE_URL/v1/jobs" -H "$AUTH_HEADER" -H 'Content-Type: application/json' \
    -H "Idempotency-Key: $IDEMPOTENCY_KEY" --data "$PAYLOAD")"
expect_code "$SECOND_CODE" "200" "idempotent job submission"

JOB_ID="$(jq -r '.job.id' "$TEMP_DIR/first.json")"
[ "$JOB_ID" = "$(jq -r '.job.id' "$TEMP_DIR/second.json")" ] \
    || fail "idempotent submission returned a different job"
jq -e '.created == false' "$TEMP_DIR/second.json" >/dev/null

JOB_STATE=""
for _attempt in $(seq 1 60); do
    curl -fsS "$BASE_URL/v1/jobs/$JOB_ID" -H "$AUTH_HEADER" > "$TEMP_DIR/job.json"
    JOB_STATE="$(jq -r '.job.status' "$TEMP_DIR/job.json")"
    case "$JOB_STATE" in
        succeeded|failed|cancelled|timed_out) break ;;
    esac
    sleep 0.1
done
[ "$JOB_STATE" = "succeeded" ] || fail "job ended with state $JOB_STATE"

curl -fsS "$BASE_URL/v1/jobs/$JOB_ID/result" -H "$AUTH_HEADER" > "$TEMP_DIR/result.json"
jq -e '
    .job.status == "succeeded"
    and .job.result.taskType == "project_report"
    and ([.events[].type] == ["job.queued", "job.started", "job.succeeded"])
' "$TEMP_DIR/result.json" >/dev/null

CANCEL_CODE="$(curl -sS -o "$TEMP_DIR/cancel-job.json" -w '%{http_code}' \
    "$BASE_URL/v1/jobs" -H "$AUTH_HEADER" -H 'Content-Type: application/json' \
    --data '{"taskType":"document_summary","prompt":"[sleep] cancellation smoke test"}')"
expect_code "$CANCEL_CODE" "202" "cancellation job submission"
CANCEL_ID="$(jq -r '.job.id' "$TEMP_DIR/cancel-job.json")"
CANCEL_REQUEST_CODE="$(curl -sS -o "$TEMP_DIR/cancel-request.json" -w '%{http_code}' \
    "$BASE_URL/v1/jobs/$CANCEL_ID/cancel" -H "$AUTH_HEADER" \
    -H 'Content-Type: application/json' --data '{}')"
expect_code "$CANCEL_REQUEST_CODE" "202" "cancellation request"

CANCEL_STATE=""
for _attempt in $(seq 1 60); do
    curl -fsS "$BASE_URL/v1/jobs/$CANCEL_ID" -H "$AUTH_HEADER" > "$TEMP_DIR/cancel-status.json"
    CANCEL_STATE="$(jq -r '.job.status' "$TEMP_DIR/cancel-status.json")"
    case "$CANCEL_STATE" in
        succeeded|failed|cancelled|timed_out) break ;;
    esac
    sleep 0.1
done
[ "$CANCEL_STATE" = "cancelled" ] || fail "cancelled job ended with state $CANCEL_STATE"

jq -n \
    --arg executor "$EXECUTOR" \
    --arg jobId "$JOB_ID" \
    --arg jobStatus "$JOB_STATE" \
    --arg cancelledJobId "$CANCEL_ID" \
    --arg cancelledStatus "$CANCEL_STATE" \
    '{status:"passed",executor:$executor,job:{id:$jobId,status:$jobStatus},cancelledJob:{id:$cancelledJobId,status:$cancelledStatus},idempotency:true,unauthorizedRejected:true}'
