#!/usr/bin/env bash
# Pleiades Worker update helper for Linux: swaps the app folder for a staged update and rolls back when the
# new build does not connect to the Gateway in time. Same steps as pleiades-worker-swap.ps1:
#
#   1. wait for the agent process (--wait-pid) to exit;
#   2. rename --app to --rollback (the previous build) and --staged to --app; if a rename fails, put the
#      previous build back and write the result "failed" (swap_failed);
#   3. restart the service: "systemctl restart <--unit>", or run --start-exe (with --start-arg) in tests;
#   4. wait up to --bound seconds for <--state>/update-ok.json with the target version (written by the new
#      build after the Gateway accepted its connection); seen: done;
#   5. not seen: stop the new build, move --app to --failed, move --rollback back to --app, write
#      <--state>/update-result.json (rolled_back, no_reconnect), restart, delete --failed.
#
# It needs write access to the folder that holds --app, and the right to restart the unit. The "install.sh
# --mode user" install has both (the app folder belongs to the account and the unit is a "systemd --user" unit, so
# the agent starts this script with --user-manager). The system install does not (the prefix belongs to root), and
# the agent does not start this script there: see docs/operations.md, "Worker auto-update". No prompt, no network
# access, and no secret in the log (<--state>/logs/update.log).
set -u

WAIT_PID="" APP="" STAGED="" ROLLBACK="" FAILED="" STATE="" TARGET="" BOUND=300 WAIT_SECONDS=120
UNIT="pleiades-worker.service" START_EXE="" START_ARG=""

SCTL=(systemctl)  # --user-manager: the unit belongs to the "systemd --user" manager of the account that runs this
usage() { echo "usage: $0 --wait-pid N --app DIR --staged DIR --rollback DIR --failed DIR --state DIR --target VERSION [--bound S] [--unit NAME] [--wait S] [--user-manager] [--start-exe PATH [--start-arg ARG]]" >&2; exit 64; }

while [ $# -gt 0 ]; do
    case "$1" in
        --wait-pid) WAIT_PID="${2:-}"; shift 2 ;;
        --app) APP="${2:-}"; shift 2 ;;
        --staged) STAGED="${2:-}"; shift 2 ;;
        --rollback) ROLLBACK="${2:-}"; shift 2 ;;
        --failed) FAILED="${2:-}"; shift 2 ;;
        --state) STATE="${2:-}"; shift 2 ;;
        --target) TARGET="${2:-}"; shift 2 ;;
        --bound) BOUND="${2:-}"; shift 2 ;;
        --unit) UNIT="${2:-}"; shift 2 ;;
        --wait) WAIT_SECONDS="${2:-}"; shift 2 ;;
        --start-exe) START_EXE="${2:-}"; shift 2 ;;
        --start-arg) START_ARG="${2:-}"; shift 2 ;;
        --user-manager) SCTL=(systemctl --user); shift ;;
        *) usage ;;
    esac
done
[ -n "$WAIT_PID" ] && [ -n "$APP" ] && [ -n "$STAGED" ] && [ -n "$ROLLBACK" ] && [ -n "$FAILED" ] && [ -n "$STATE" ] && [ -n "$TARGET" ] || usage
case "$WAIT_PID$BOUND$WAIT_SECONDS" in *[!0-9]*) usage ;; esac

OK_FILE="$STATE/update-ok.json"
RESULT_FILE="$STATE/update-result.json"
LOG_FILE="$STATE/logs/update.log"

log() { mkdir -p "$STATE/logs" 2>/dev/null && printf '%s %s\n' "$(date +%Y-%m-%dT%H:%M:%S)" "$1" >> "$LOG_FILE" 2>/dev/null; return 0; }

result() { printf '{"state":"%s","target":"%s","code":"%s","at":"%s"}\n' "$1" "$TARGET" "$2" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" > "$RESULT_FILE"; }

start_worker() {
    if [ -n "$START_EXE" ]; then
        if [ -n "$START_ARG" ]; then "$START_EXE" "$START_ARG" >/dev/null 2>&1 & else "$START_EXE" >/dev/null 2>&1 & fi
        return 0
    fi
    "${SCTL[@]}" restart "$UNIT" >/dev/null 2>&1
}

stop_worker() {
    if [ -z "$START_EXE" ]; then "${SCTL[@]}" stop "$UNIT" >/dev/null 2>&1; fi
    # Anything still running from the app folder.
    for exe in /proc/[0-9]*/exe; do
        target="$(readlink "$exe" 2>/dev/null)" || continue
        case "$target" in "$APP"/*) kill -9 "$(basename "$(dirname "$exe")")" 2>/dev/null ;; esac
    done
    sleep 1
}

log "update to $TARGET: waiting for process $WAIT_PID"
waited=0
while kill -0 "$WAIT_PID" 2>/dev/null; do
    if [ "$waited" -ge "$WAIT_SECONDS" ]; then
        log "the agent did not exit; nothing was changed"
        result failed agent_did_not_exit
        rm -rf "$STAGED"
        exit 1
    fi
    sleep 1
    waited=$((waited + 1))
done

rm -rf "$ROLLBACK" "$FAILED"
rm -f "$OK_FILE" "$RESULT_FILE"

if ! mv "$APP" "$ROLLBACK"; then
    log "the app folder could not be renamed; the previous build stays"
    result failed swap_failed
    rm -rf "$STAGED"
    start_worker
    exit 1
fi
if ! mv "$STAGED" "$APP"; then
    log "the staged folder could not be renamed; the previous build is put back"
    mv "$ROLLBACK" "$APP"
    result failed swap_failed
    rm -rf "$STAGED"
    start_worker
    exit 1
fi
log "swapped: $TARGET is in place, the previous build is in the rollback folder"
start_worker

elapsed=0
while [ "$elapsed" -lt "$BOUND" ]; do
    if [ -f "$OK_FILE" ] && grep -q "\"target\": *\"$TARGET\"" "$OK_FILE" 2>/dev/null; then
        log "the new build connected; the update to $TARGET is complete"
        exit 0
    fi
    sleep 1
    elapsed=$((elapsed + 1))
done

log "the new build did not connect within $BOUND seconds; rolling back"
stop_worker
if mv "$APP" "$FAILED" && mv "$ROLLBACK" "$APP"; then
    result rolled_back no_reconnect
    start_worker
    rm -rf "$FAILED"
    log "the previous build runs again"
    exit 2
fi
log "the rollback failed; the Admin must reinstall this worker"
result failed rollback_failed
exit 3
