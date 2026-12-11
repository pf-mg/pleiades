#!/usr/bin/env bash
# Installs the Pleiades Worker on Linux as the systemd service "pleiades-worker".
#
# The worker opens one outbound WebSocket to the server and listens on no port. It talks to a
# local runtime (Ollama or vLLM) on loopback. It runs as an unprivileged service user.
#
# Usage (as root):
#   install.sh --server http://<server-address>:4001 --code pld_rc_<code> \
#              [--runtime auto|ollama|vllm] [--models a,b] [--name <name>] \
#              [--ollama-url URL] [--vllm-url URL] [--prefix DIR] [--user NAME]
#   install.sh --uninstall          # removes the service, keeps the registration and the state
#
# The vLLM API key, when the runtime needs one, is read from the PLEIADES_VLLM_API_KEY
# environment variable and written to the service environment file (mode 0640).
#
# Running it again is safe: files are replaced, the user and the unit are reused, a machine that
# is already registered is not registered twice, and the environment file is kept unless a
# setting is given again.
set -euo pipefail

SERVICE="pleiades-worker"
SERVER="" CODE="" NAME="" RUNTIME="" MODELS="" OLLAMA_URL="" VLLM_URL=""
PREFIX="/opt/pleiades-worker"
SVC_USER="pleiades-worker"
UNINSTALL=0

die() { echo "error: $*" >&2; exit 1; }

while [ $# -gt 0 ]; do
    case "$1" in
        --server) SERVER="${2:?}"; shift 2 ;;
        --code) CODE="${2:?}"; shift 2 ;;
        --name) NAME="${2:?}"; shift 2 ;;
        --runtime) RUNTIME="${2:?}"; shift 2 ;;
        --models) MODELS="${2:?}"; shift 2 ;;
        --ollama-url) OLLAMA_URL="${2:?}"; shift 2 ;;
        --vllm-url) VLLM_URL="${2:?}"; shift 2 ;;
        --prefix) PREFIX="${2:?}"; shift 2 ;;
        --user) SVC_USER="${2:?}"; shift 2 ;;
        --uninstall) UNINSTALL=1; shift ;;
        -h|--help) sed -n '2,19p' "$0"; exit 0 ;;
        *) die "unknown option: $1" ;;
    esac
done

[ "$(id -u)" -eq 0 ] || die "run as root."
command -v systemctl >/dev/null 2>&1 || die "systemd is required."

UNIT="/etc/systemd/system/${SERVICE}.service"
ENV_DIR="/etc/${SERVICE}"
ENV_FILE="${ENV_DIR}/worker.env"
STATE_DIR="/var/lib/${SERVICE}"

if [ "$UNINSTALL" -eq 1 ]; then
    systemctl disable --now "${SERVICE}.service" 2>/dev/null || true
    rm -f "$UNIT"
    systemctl daemon-reload
    echo "Service removed. The registration (${STATE_DIR}) and ${ENV_FILE} were kept."
    exit 0
fi

case "${RUNTIME:-auto}" in auto|ollama|vllm) ;; *) die "--runtime must be auto, ollama or vllm." ;; esac
case "$SERVER" in ""|http://*|https://*) ;; *) die "--server must start with http:// or https://." ;; esac
# Values go into an environment file: refuse anything that could break a line.
for value in "$SERVER" "$NAME" "$MODELS" "$OLLAMA_URL" "$VLLM_URL" "$PREFIX" "$SVC_USER"; do
    case "$value" in *[[:cntrl:]]*|*\"*|*\'*|*\\*|*" "*) die "invalid character in an option value." ;; esac
done

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
[ -d "$SRC_DIR/cli" ] && [ -d "$SRC_DIR/runtimes" ] || die "worker sources not found next to this script."
command -v uv >/dev/null 2>&1 || die "uv is required (https://docs.astral.sh/uv/)."

# 1. Service user without a login shell, and its state directory.
if ! id "$SVC_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$STATE_DIR" --shell /usr/sbin/nologin "$SVC_USER"
fi
install -d -m 0700 -o "$SVC_USER" -g "$SVC_USER" "$STATE_DIR"

# 2. Code and virtual environment (uv, no pip).
install -d -m 0755 "$PREFIX" "$PREFIX/app"
rm -rf "$PREFIX/app/cli" "$PREFIX/app/runtimes"
cp -R "$SRC_DIR/cli" "$SRC_DIR/runtimes" "$PREFIX/app/"
find "$PREFIX/app" -name __pycache__ -type d -prune -exec rm -rf {} +
[ -d "$PREFIX/venv" ] || uv venv --quiet "$PREFIX/venv"
uv pip install --quiet --python "$PREFIX/venv/bin/python" -r "$SRC_DIR/requirements.txt"
chown -R root:root "$PREFIX"

# 3. Environment file, readable by the service user only. Kept unless a setting is given.
install -d -m 0750 -o root -g "$SVC_USER" "$ENV_DIR"
if [ ! -f "$ENV_FILE" ] || [ -n "$RUNTIME$MODELS$OLLAMA_URL$VLLM_URL" ]; then
    umask 077
    {
        echo "PLEIADES_WORKER_HOME=${STATE_DIR}"
        echo "PLEIADES_WORKER_RUNTIME=${RUNTIME:-auto}"
        [ -z "$MODELS" ] || echo "PLEIADES_WORKER_MODELS=${MODELS}"
        [ -z "$OLLAMA_URL" ] || echo "OLLAMA_URL=${OLLAMA_URL}"
        [ -z "$VLLM_URL" ] || echo "PLEIADES_VLLM_URL=${VLLM_URL}"
        [ -z "${PLEIADES_VLLM_API_KEY:-}" ] || echo "PLEIADES_VLLM_API_KEY=${PLEIADES_VLLM_API_KEY}"
    } > "${ENV_FILE}.new"
    chown "root:${SVC_USER}" "${ENV_FILE}.new"
    chmod 0640 "${ENV_FILE}.new"
    mv "${ENV_FILE}.new" "$ENV_FILE"
fi

run_cli() {
    PYTHONPATH="${PREFIX}/app" PLEIADES_WORKER_HOME="${STATE_DIR}" \
        runuser -p -u "$SVC_USER" -- "${PREFIX}/venv/bin/python" -m cli "$@"
}

# 4. Register once. The code and the server go by environment, not by command line.
if [ -s "${STATE_DIR}/worker.token" ]; then
    echo "Already registered; keeping the current registration."
else
    [ -n "$SERVER" ] && [ -n "$CODE" ] || die "--server and --code are required to register this machine."
    export PLEIADES_SERVER_URL="$SERVER" PLEIADES_REGISTRATION_CODE="$CODE"
    if [ -n "$NAME" ]; then run_cli register --name "$NAME"; else run_cli register; fi
    unset PLEIADES_SERVER_URL PLEIADES_REGISTRATION_CODE
fi

# 5. systemd unit.
cat > "${UNIT}.new" <<EOF
[Unit]
Description=Pleiades Worker
Wants=network-online.target
After=network-online.target ollama.service

[Service]
Type=simple
User=${SVC_USER}
Group=${SVC_USER}
EnvironmentFile=${ENV_FILE}
Environment=PYTHONPATH=${PREFIX}/app
ExecStart=${PREFIX}/venv/bin/python -m cli run
Restart=always
RestartSec=10
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths=${STATE_DIR}
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX

[Install]
WantedBy=multi-user.target
EOF
chmod 0644 "${UNIT}.new"
mv "${UNIT}.new" "$UNIT"

systemctl daemon-reload
systemctl enable "${SERVICE}.service" >/dev/null
systemctl restart "${SERVICE}.service"
echo "Service '${SERVICE}' started. Logs: journalctl -u ${SERVICE} -f. Status: runuser -u ${SVC_USER} -- env PYTHONPATH=${PREFIX}/app PLEIADES_WORKER_HOME=${STATE_DIR} ${PREFIX}/venv/bin/python -m cli status"
