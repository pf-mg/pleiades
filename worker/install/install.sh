#!/usr/bin/env bash
# Installs the Pleiades Worker on Linux as the systemd service "pleiades-worker" (system or user mode).
#
# The worker opens one outbound WebSocket to the server and listens on no port. It runs as a dedicated
# system user from a self-contained Worker_Bundle (relocatable CPython plus the worker code and its
# dependencies) that this script downloads from the server. Nothing else is downloaded: no uv, no pip,
# no internet access is needed beyond the server.
#
# One command (the gateway fills in --server, --ca-fingerprint and --server-pin when it serves this script):
#   curl -fsSL https://<server>:4001/install.sh | bash
# The registration code is asked on the terminal (hidden, three tries), or read from PLEIADES_CODE:
#   export PLEIADES_CODE=pld_rc_<code> && curl -fsSL https://<server>:4001/install.sh | bash
# (a prefix "PLEIADES_CODE=... curl ... | bash" would set the variable for curl, not for bash)
#
# Usage:
#   install.sh [--server https://<server>:4001] [--runtime auto|ollama|vllm] [--name <name>]
#              [--mode user|system] [--models a,b] [--ollama-url URL] [--vllm-url URL] [--prefix DIR] [--user NAME]
#              [--ca-fingerprint SHA256] [--server-pin BASE64] [--yes|--no-system-trust] [--no-llamacpp]
#   install.sh --uninstall [--unregister]
#
# --mode system (default): a system unit that runs as a dedicated unprivileged user, files under
# /opt/pleiades-worker, state in /var/lib/pleiades-worker. --mode user: a "systemd --user" unit of the account that
# runs the script (no root, no sudo), files under ~/.local/share/pleiades-worker, state under
# ~/.local/state/pleiades-worker. A user unit stops at logout unless lingering is enabled; the script reports it and
# prints the command to enable it (it never enables it). User mode is also where the worker updates itself on
# Linux, because the system install belongs to root.
#
# In system mode, when it does not run as root the script runs itself again through sudo (the registration code and the
# certificate settings go by environment, never by command line). Re-running updates the bundle and
# restarts the service without asking for a code when the machine is already registered.
#
# --uninstall stops and removes the service, the installed files and the settings, and keeps the
# registration (the token in /var/lib/pleiades-worker). With --unregister the registration is revoked
# and the local state and the service user are removed as well.
#
# Platform certificate (HTTPS servers). With --ca-fingerprint (or PLEIADES_CA_FINGERPRINT) the script
# downloads <server>/platform-ca.crt, stops unless its SHA-256 fingerprint matches, asks before
# installing it in the system store (update-ca-certificates or update-ca-trust), and saves
# trust-bundle.pem in the worker state folder. --server-pin (or PLEIADES_SERVER_PIN) is the base64 SHA-256
# of the server public key, used as curl --pinnedpubkey for those downloads. Without a fingerprint the CA
# must already be trusted. --yes skips the question; --no-system-trust never touches the system store.
#
# llama.cpp is the default runtime. After the worker files are in place the script runs
# "python -m cli runtime install llamacpp": the official build pinned by the worker (CUDA 12 or 13 by the NVIDIA
# driver), downloaded over HTTPS and checked against its pinned SHA-256, under the state folder of the mode. It needs
# an NVIDIA driver; without one, or when the download fails, the script says so and goes on: the worker keeps using
# the runtimes it detects (Ollama, vLLM). --no-llamacpp skips this step. Run the command again to retry.
#
# The vLLM API key, when the runtime needs one, is read from the PLEIADES_VLLM_API_KEY
# environment variable and written to the service environment file (mode 0640).
# The registration code and the worker token are never printed.
set -euo pipefail

SERVICE="pleiades-worker"
SERVER="" CODE="" NAME="" RUNTIME="" MODELS="" OLLAMA_URL="" VLLM_URL=""
PREFIX="" MODE="system"
SVC_USER="pleiades-worker"
UNINSTALL=0 UNREGISTER=0 NO_LLAMACPP=0
CA_FINGERPRINT="${PLEIADES_CA_FINGERPRINT-}" SERVER_PIN="${PLEIADES_SERVER_PIN-}" ASSUME_YES=0 NO_SYSTEM_TRUST=0

# Defaults the gateway injects when it serves this script (GET /install.sh). An option or the environment
# variable wins over them. A copy that was not rendered still holds the placeholder text, which is ignored.
INJECTED_SERVER='{{WORKER_URL}}' INJECTED_CA_FINGERPRINT='{{CA_FINGERPRINT}}' INJECTED_SERVER_PIN='{{SERVER_PIN}}'
case "$INJECTED_SERVER" in "{{"*) INJECTED_SERVER="" ;; esac
case "$INJECTED_CA_FINGERPRINT" in "{{"*) INJECTED_CA_FINGERPRINT="" ;; esac
case "$INJECTED_SERVER_PIN" in "{{"*) INJECTED_SERVER_PIN="" ;; esac
SERVER="$INJECTED_SERVER"
[ -n "$CA_FINGERPRINT" ] || CA_FINGERPRINT="$INJECTED_CA_FINGERPRINT"
[ -n "$SERVER_PIN" ] || SERVER_PIN="$INJECTED_SERVER_PIN"

die() { echo "error: $*" >&2; exit 1; }

ORIGINAL_ARGS=("$@")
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
        --mode) MODE="${2:?}"; shift 2 ;;
        --user) SVC_USER="${2:?}"; shift 2 ;;
        --ca-fingerprint) CA_FINGERPRINT="${2:?}"; shift 2 ;;
        --server-pin) SERVER_PIN="${2:?}"; shift 2 ;;
        --yes) ASSUME_YES=1; shift ;;
        --no-system-trust) NO_SYSTEM_TRUST=1; shift ;;
        --no-llamacpp) NO_LLAMACPP=1; shift ;;
        --uninstall) UNINSTALL=1; shift ;;
        --unregister) UNREGISTER=1; shift ;;
        -h|--help) sed -n '2,/^set -euo/p' "$0" | sed '$d'; exit 0 ;;
        *) die "unknown option: $1" ;;
    esac
done

command -v systemctl >/dev/null 2>&1 || die "systemd is required."
case "${RUNTIME:-auto}" in auto|ollama|vllm) ;; *) die "--runtime must be auto, ollama or vllm." ;; esac
# HTTPS only; clear text is accepted for a loopback host (development).
case "$SERVER" in
    "") ;;
    https://*) ;;
    http://*)
        hostport="${SERVER#http://}"; hostport="${hostport%%/*}"
        [[ "$hostport" =~ ^(localhost|127(\.[0-9]{1,3}){3}|\[::1\])(:[0-9]+)?$ ]] \
            || die "--server must be an https:// URL (http:// only for localhost)." ;;
    *) die "--server must be an https:// URL." ;;
esac
case "$MODE" in user|system) ;; *) die "--mode must be user or system." ;; esac
if [ "$MODE" = "user" ]; then
    [ "$(id -u)" -ne 0 ] || die "--mode user must run as the account that will own the worker, not as root. Use --mode system for a service."
    [ -n "${HOME-}" ] || die "HOME is not set."
    DATA_ROOT="${HOME}/.local/share/${SERVICE}"
    [ -n "$PREFIX" ] || PREFIX="${DATA_ROOT}/app"
    UNIT_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/systemd/user"
    ENV_DIR="${XDG_CONFIG_HOME:-${HOME}/.config}/${SERVICE}"
    STATE_DIR="${XDG_STATE_HOME:-${HOME}/.local/state}/${SERVICE}"
    SCTL=(systemctl --user)
    NO_SYSTEM_TRUST=1 # a user install cannot write the system store; the worker uses its own trust bundle
    SVC_USER="$(id -un)"
else
    [ -n "$PREFIX" ] || PREFIX="/opt/pleiades-worker"
    UNIT_DIR="/etc/systemd/system"
    ENV_DIR="/etc/${SERVICE}"
    STATE_DIR="/var/lib/${SERVICE}"
    SCTL=(systemctl)
fi
case "$PREFIX" in /?*) ;; *) die "--prefix must be an absolute path." ;; esac
# Values go into an environment file: refuse anything that could break a line.
for value in "$SERVER" "$NAME" "$MODELS" "$OLLAMA_URL" "$VLLM_URL" "$PREFIX" "$SVC_USER"; do
    case "$value" in *[[:cntrl:]]*|*\"*|*\'*|*\\*|*" "*) die "invalid character in an option value." ;; esac
done

UNIT="${UNIT_DIR}/${SERVICE}.service"
ENV_FILE="${ENV_DIR}/worker.env"
PY="${PREFIX}/python/bin/python3"

WORK_TMP="" CA_TMP="" TRUST_BUNDLE_TMP=""
cleanup() {
    [ -z "$CA_TMP" ] || rm -rf "$CA_TMP"
    [ -z "$WORK_TMP" ] || rm -rf "$WORK_TMP"
}
trap cleanup EXIT

# Not root: run this script again through sudo. When it was piped (curl ... | bash) there is no file to
# run, so the rendered script is downloaded again from the server (pinned key when known). The code and the
# certificate settings travel by environment variables, not by arguments.
reexec_with_sudo() {
    command -v sudo >/dev/null 2>&1 || die "run as root, or install sudo."
    local script="${BASH_SOURCE[0]:-}" args=() skip=0 arg
    for arg in "${ORIGINAL_ARGS[@]+"${ORIGINAL_ARGS[@]}"}"; do
        if [ "$skip" -eq 1 ]; then skip=0; continue; fi
        if [ "$arg" = "--code" ]; then skip=1; continue; fi
        args+=("$arg")
    done
    [ -z "$CODE" ] || export PLEIADES_CODE="$CODE"
    if [ ! -f "$script" ]; then
        [ -n "$SERVER" ] || die "run this script as root (sudo bash install.sh ...)."
        command -v curl >/dev/null 2>&1 || die "curl is required."
        WORK_TMP="$(mktemp -d)"
        script="$WORK_TMP/install.sh"
        if [ -n "$SERVER_PIN" ]; then
            curl -fsSk --pinnedpubkey "sha256//${SERVER_PIN}" -o "$script" "${SERVER%/}/install.sh" \
                || die "cannot download ${SERVER%/}/install.sh to run it with sudo."
        else
            curl -fsS -o "$script" "${SERVER%/}/install.sh" \
                || die "cannot download ${SERVER%/}/install.sh over verified HTTPS to run it with sudo."
        fi
    fi
    echo "Root access is needed: running the installer through sudo."
    local status=0
    sudo --preserve-env=PLEIADES_CODE,PLEIADES_CA_FINGERPRINT,PLEIADES_SERVER_PIN,PLEIADES_VLLM_API_KEY \
        bash "$script" "${args[@]+"${args[@]}"}" || status=$?
    exit "$status"
}
[ "$MODE" = "user" ] || [ "$(id -u)" -eq 0 ] || reexec_with_sudo

as_root() { "$@"; }

# SHA-256 of the DER form of the first certificate in a PEM file, lowercase hex.
cert_fingerprint() {
    openssl x509 -in "$1" -outform DER -out "$CA_TMP/der" 2>/dev/null || return 1
    sha256sum "$CA_TMP/der" | cut -d' ' -f1
}

# Succeeds when any certificate in the PEM file has the expected fingerprint.
pem_has_fingerprint() {
    rm -f "$CA_TMP"/split-*.pem
    awk -v d="$CA_TMP" '/-----BEGIN CERTIFICATE-----/{n++} n{print > (d "/split-" n ".pem")}' "$1"
    for part in "$CA_TMP"/split-*.pem; do
        [ -e "$part" ] || continue
        [ "$(cert_fingerprint "$part" || true)" = "$CA_FINGERPRINT" ] && return 0
    done
    return 1
}

fetch_pinned() { # fetch_pinned <path> <output file>
    if [ -n "$SERVER_PIN" ]; then
        curl -fsSk --pinnedpubkey "sha256//${SERVER_PIN}" -o "$2" "${SERVER%/}/$1"
    else
        curl -fsSk -o "$2" "${SERVER%/}/$1"
    fi
}

prepare_platform_trust() {
    case "$SERVER" in https://*) ;; *) return 0 ;; esac
    command -v curl >/dev/null 2>&1 || die "curl is required to download the platform certificate."
    CA_TMP="$(mktemp -d)"
    if [ -z "$CA_FINGERPRINT" ]; then
        # The platform certificate must already be trusted on this machine: normal verified download.
        curl -fsS -o "$CA_TMP/trust-bundle.pem" "${SERVER%/}/trust-bundle.pem" \
            || die "cannot download ${SERVER%/}/trust-bundle.pem over verified HTTPS. Is the platform certificate trusted here? Otherwise use the Bootstrap_Command from the panel."
        TRUST_BUNDLE_TMP="$CA_TMP/trust-bundle.pem"
        return 0
    fi
    command -v openssl >/dev/null 2>&1 || die "openssl is required to check the platform certificate."
    command -v sha256sum >/dev/null 2>&1 || die "sha256sum is required to check the platform certificate."
    CA_FINGERPRINT="$(printf '%s' "$CA_FINGERPRINT" | tr -d ':' | tr 'A-F' 'a-f')"
    case "$CA_FINGERPRINT" in *[!0-9a-f]*) die "--ca-fingerprint must be 64 hexadecimal characters." ;; esac
    [ "${#CA_FINGERPRINT}" -eq 64 ] || die "--ca-fingerprint must be 64 hexadecimal characters."
    case "$SERVER_PIN" in *[!A-Za-z0-9+/=]*) die "--server-pin must be base64." ;; esac

    fetch_pinned platform-ca.crt "$CA_TMP/platform-ca.crt" || die "cannot download platform-ca.crt from the server."
    received="$(cert_fingerprint "$CA_TMP/platform-ca.crt" || true)"
    if [ "$received" != "$CA_FINGERPRINT" ]; then
        echo "error: the platform certificate fingerprint does not match." >&2
        echo "  expected: ${CA_FINGERPRINT}" >&2
        echo "  received: ${received:-<unreadable certificate>}" >&2
        exit 1
    fi
    echo "Platform certificate fingerprint verified (SHA-256 ${CA_FINGERPRINT})."

    # Trust_Bundle for the worker: the server bundle when it contains the verified CA, else the CA itself.
    TRUST_BUNDLE_TMP="$CA_TMP/platform-ca.crt"
    if fetch_pinned trust-bundle.pem "$CA_TMP/trust-bundle.pem" 2>/dev/null && pem_has_fingerprint "$CA_TMP/trust-bundle.pem"; then
        TRUST_BUNDLE_TMP="$CA_TMP/trust-bundle.pem"
    fi

    [ "$NO_SYSTEM_TRUST" -eq 0 ] || { echo "System trust store left unchanged (--no-system-trust)."; return 0; }
    if command -v update-ca-certificates >/dev/null 2>&1; then
        store_dest="/usr/local/share/ca-certificates/rocket-platform-ca.crt"; store_cmd="update-ca-certificates"
    elif command -v update-ca-trust >/dev/null 2>&1; then
        store_dest="/etc/pki/ca-trust/source/anchors/rocket-platform-ca.crt"; store_cmd="update-ca-trust extract"
    else
        echo "warning: no update-ca-certificates or update-ca-trust found; the system store is unchanged." >&2
        return 0
    fi
    if [ "$(id -u)" -ne 0 ]; then
        command -v sudo >/dev/null 2>&1 || die "sudo is required to install the certificate (or run as root)."
    fi
    if [ "$ASSUME_YES" -eq 0 ]; then
        answer=""
        # /dev/tty can exist without a controlling terminal (containers, services): then no answer is a "no".
        if { printf 'Install the platform certificate in the system trust store (%s)? [y/N] ' "$store_dest" >/dev/tty; } 2>/dev/null; then
            read -r answer </dev/tty 2>/dev/null || answer=""
        fi
        case "$answer" in
            y|Y|yes|YES) ;;
            *) echo "System trust store left unchanged. The worker will use its own trust bundle."; return 0 ;;
        esac
    fi
    as_root install -D -m 0644 "$CA_TMP/platform-ca.crt" "$store_dest"
    # shellcheck disable=SC2086
    as_root $store_cmd >/dev/null
    echo "Platform certificate installed in the system trust store."
}

# Download from the server only. After the certificate step the platform CA is checked by fingerprint, so
# the downloads trust the saved bundle (and the pinned key when known).
fetch() { # fetch <path> <output file>
    local args=(-fsS --max-time 900)
    if [ -n "$CA_FINGERPRINT" ] && [ -n "$TRUST_BUNDLE_TMP" ]; then args+=(--cacert "$TRUST_BUNDLE_TMP"); fi
    case "$SERVER" in https://*) [ -z "$SERVER_PIN" ] || args+=(--pinnedpubkey "sha256//${SERVER_PIN}") ;; esac
    curl "${args[@]}" -o "$2" "${SERVER%/}/$1"
}

run_cli() { # run_cli <command> [args]: the bundle python, as the service user (the current account in user mode)
    if [ "$MODE" = "user" ]; then
        PLEIADES_WORKER_HOME="${STATE_DIR}" PYTHONDONTWRITEBYTECODE=1 "$PY" -m cli "$@"
    else
        PLEIADES_WORKER_HOME="${STATE_DIR}" PYTHONDONTWRITEBYTECODE=1 \
            runuser -p -u "$SVC_USER" -- "$PY" -m cli "$@"
    fi
}

# User mode: a user systemd manager must answer, and lingering decides whether the worker outlives a logout.
require_user_manager() {
    "${SCTL[@]}" show-environment >/dev/null 2>&1 \
        || die "no systemd user session for this account (is XDG_RUNTIME_DIR set? log in on a console or through ssh, not su). Use --mode system for a service."
}
report_linger() {
    local linger=""
    if command -v loginctl >/dev/null 2>&1; then
        linger="$(loginctl show-user "$(id -un)" --property=Linger --value 2>/dev/null || true)"
    fi
    case "$linger" in
        yes) echo "Lingering is enabled: the worker keeps running after you log out and starts at boot." ;;
        no) echo "Lingering is NOT enabled: the worker stops when your last session ends and starts only at login."
            echo "To keep it running, ask an administrator to run: sudo loginctl enable-linger $(id -un)" ;;
        *) echo "Lingering could not be read. To keep the worker running after logout: sudo loginctl enable-linger $(id -un)" ;;
    esac
}

if [ "$UNINSTALL" -eq 1 ]; then
    "${SCTL[@]}" disable --now "${SERVICE}.service" 2>/dev/null || true
    if [ "$UNREGISTER" -eq 1 ] && [ -x "$PY" ] && [ -s "${STATE_DIR}/worker.token" ] && id "$SVC_USER" >/dev/null 2>&1; then
        run_cli unregister || echo "warning: the server could not be reached; the token is removed from this machine only." >&2
    fi
    if [ -x "$PY" ]; then
        keep=(--keep-state)
        [ "$UNREGISTER" -eq 0 ] || keep=()
        PLEIADES_WORKER_HOME="${STATE_DIR}" PYTHONDONTWRITEBYTECODE=1 "$PY" -m cli uninstall "${keep[@]+"${keep[@]}"}" || true
    fi
    rm -f "$UNIT"
    "${SCTL[@]}" daemon-reload 2>/dev/null || true
    rm -rf "${PREFIX}/python" "${PREFIX}/venv" "${PREFIX}/app"
    rmdir "$PREFIX" 2>/dev/null || true
    if [ "$MODE" = "user" ]; then
        rm -rf "${PREFIX}.staged" "${PREFIX}.rollback" "${PREFIX}.failed" "${DATA_ROOT}/update"
        rmdir "$DATA_ROOT" 2>/dev/null || true
    fi
    rm -f "$ENV_FILE"
    rmdir "$ENV_DIR" 2>/dev/null || true
    if [ "$UNREGISTER" -eq 1 ]; then
        rm -rf "$STATE_DIR"
        [ "$MODE" = "user" ] || ! id "$SVC_USER" >/dev/null 2>&1 || userdel "$SVC_USER" 2>/dev/null || true
        echo "Service, files and registration removed."
    else
        echo "Service and files removed. The registration (${STATE_DIR}) was kept; add --unregister to remove it."
    fi
    exit 0
fi

[ -n "$SERVER" ] || die "--server is required (the gateway fills it in when it serves this script)."
command -v curl >/dev/null 2>&1 || die "curl is required."
command -v tar >/dev/null 2>&1 || die "tar is required."
command -v sha256sum >/dev/null 2>&1 || die "sha256sum is required."

prepare_platform_trust
[ "$MODE" = "user" ] || command -v runuser >/dev/null 2>&1 || die "runuser (util-linux) is required."
[ "$MODE" != "user" ] || require_user_manager
[ "$(uname -m)" = "x86_64" ] || die "only x86_64 (linux-x64) is supported."
WORK_TMP="$(mktemp -d)"

# Worker_Bundle: manifest, download, SHA-256 check. A mismatch stops here, before anything is changed.
fetch worker-bundles/manifest.json "$WORK_TMP/manifest.json" \
    || die "cannot download ${SERVER%/}/worker-bundles/manifest.json. Is the server reachable on its worker port (4001), and does it hold the worker bundles?"
manifest_flat="$(tr -d '\r\n' < "$WORK_TMP/manifest.json")"
entry="$(printf '%s' "$manifest_flat" | grep -oE '"file"[[:space:]]*:[[:space:]]*"[A-Za-z0-9._-]*linux-x64\.tar\.gz"[[:space:]]*,[[:space:]]*"sha256"[[:space:]]*:[[:space:]]*"[0-9A-Fa-f]{64}"' | head -n 1 || true)"
[ -n "$entry" ] || die "the manifest lists no linux-x64 bundle."
bundle_file="$(printf '%s' "$entry" | sed -E 's/^"file"[[:space:]]*:[[:space:]]*"([^"]*)".*/\1/')"
bundle_sha="$(printf '%s' "$entry" | sed -E 's/.*"sha256"[[:space:]]*:[[:space:]]*"([0-9A-Fa-f]{64})"$/\1/' | tr 'A-F' 'a-f')"
case "$bundle_file" in ""|.*|*/*) die "the manifest names an invalid bundle file." ;; esac
echo "Downloading ${bundle_file}..."
fetch "worker-bundles/${bundle_file}" "$WORK_TMP/bundle.tar.gz" || die "cannot download the worker bundle ${bundle_file}."
bundle_actual="$(sha256sum "$WORK_TMP/bundle.tar.gz" | cut -d' ' -f1)"
if [ "$bundle_actual" != "$bundle_sha" ]; then
    echo "error: the SHA-256 of the downloaded bundle does not match the manifest. Nothing was installed." >&2
    echo "  expected: ${bundle_sha}" >&2
    echo "  received: ${bundle_actual}" >&2
    exit 1
fi
echo "Bundle checksum verified (SHA-256 ${bundle_sha})."

# Registration code: only when the machine is not registered yet (it is asked after the bundle is verified).
NEEDS_REGISTRATION=1
[ ! -s "${STATE_DIR}/worker.token" ] || NEEDS_REGISTRATION=0

# 1. Stop a running worker, replace the bundle.
"${SCTL[@]}" stop "${SERVICE}.service" 2>/dev/null || true
install -d -m 0755 "$PREFIX"
STAGE="$(mktemp -d "${PREFIX}/.stage.XXXXXX")"
trap 'rm -rf "$STAGE"; cleanup' EXIT
tar -xzf "$WORK_TMP/bundle.tar.gz" -C "$STAGE" --no-same-owner
[ -x "$STAGE/python/bin/python3" ] || die "the bundle has no python/bin/python3."
rm -rf "${PREFIX}/python" "${PREFIX}/venv" "${PREFIX}/app"
mv "$STAGE/python" "${PREFIX}/python"
[ "$MODE" = "user" ] || chown -R root:root "${PREFIX}/python"
[ -x "$PY" ] || die "the installed bundle has no ${PY}."

# 2. Service user without a login shell, and its state directory.
if [ "$MODE" = "user" ]; then
    install -d -m 0700 "$STATE_DIR"
    if [ -n "$TRUST_BUNDLE_TMP" ]; then install -m 0644 "$TRUST_BUNDLE_TMP" "${STATE_DIR}/trust-bundle.pem"; fi
else
    if ! id "$SVC_USER" >/dev/null 2>&1; then
        useradd --system --home-dir "$STATE_DIR" --shell /usr/sbin/nologin "$SVC_USER"
    fi
    install -d -m 0700 -o "$SVC_USER" -g "$SVC_USER" "$STATE_DIR"
    if [ -n "$TRUST_BUNDLE_TMP" ]; then
        install -m 0644 -o "$SVC_USER" -g "$SVC_USER" "$TRUST_BUNDLE_TMP" "${STATE_DIR}/trust-bundle.pem"
    fi
fi

# 3. Environment file, readable by the service user only. Kept unless a setting is given.
if [ "$MODE" = "user" ]; then install -d -m 0700 "$ENV_DIR"; else install -d -m 0750 -o root -g "$SVC_USER" "$ENV_DIR"; fi
if [ ! -f "$ENV_FILE" ] || [ -n "$RUNTIME$MODELS$OLLAMA_URL$VLLM_URL" ]; then
    (
        umask 077
        {
            echo "PLEIADES_WORKER_HOME=${STATE_DIR}"
            echo "PLEIADES_WORKER_RUNTIME=${RUNTIME:-auto}"
            [ -z "$MODELS" ] || echo "PLEIADES_WORKER_MODELS=${MODELS}"
            [ -z "$OLLAMA_URL" ] || echo "OLLAMA_URL=${OLLAMA_URL}"
            [ -z "$VLLM_URL" ] || echo "PLEIADES_VLLM_URL=${VLLM_URL}"
            [ -z "${PLEIADES_VLLM_API_KEY-}" ] || echo "PLEIADES_VLLM_API_KEY=${PLEIADES_VLLM_API_KEY}"
        } > "${ENV_FILE}.new"
    )
    if [ "$MODE" = "user" ]; then
        chmod 0600 "${ENV_FILE}.new"
    else
        chown "root:${SVC_USER}" "${ENV_FILE}.new"
        chmod 0640 "${ENV_FILE}.new"
    fi
    mv "${ENV_FILE}.new" "$ENV_FILE"
fi

# 4. Register once. The code reads from PLEIADES_CODE or from the terminal (hidden); it reaches the
# worker CLI by environment variable, never by argument, and is never printed.
WORKER_NAME="${NAME:-$(hostname)}"
tty_available() { { : </dev/tty; } 2>/dev/null; }
ask_code() { # sets REPLY_CODE
    REPLY_CODE=""
    tty_available || return 1
    printf 'Registration code (hidden): ' >/dev/tty
    IFS= read -rs REPLY_CODE </dev/tty || { printf '\n' >/dev/tty; return 1; }
    printf '\n' >/dev/tty
}
register_with() { # register_with <code>
    local status=0
    PLEIADES_SERVER_URL="$SERVER" PLEIADES_REGISTRATION_CODE="$1" run_cli register --name "$WORKER_NAME" || status=$?
    return "$status"
}
if [ "$NEEDS_REGISTRATION" -eq 1 ]; then
    attempt=1 registered=0
    candidate="${PLEIADES_CODE-}"
    [ -n "$candidate" ] || candidate="$CODE"
    unset PLEIADES_CODE
    while [ "$attempt" -le 3 ]; do
        if [ -z "$candidate" ]; then
            ask_code || die "a registration code is needed: set PLEIADES_CODE or run the installer in a terminal."
            candidate="$REPLY_CODE"
        fi
        case "$candidate" in
            ""|*[!A-Za-z0-9_-]*) echo "error: the registration code is empty or has invalid characters." >&2 ;;
            *) if register_with "$candidate"; then registered=1; break; fi ;;
        esac
        candidate=""
        attempt=$((attempt + 1))
    done
    unset CODE PLEIADES_CODE candidate REPLY_CODE
    [ "$registered" -eq 1 ] || die "registration failed three times. Nothing was started; ask the Admin for a new code and run the installer again."
else
    echo "Already registered; updating the worker and keeping the current registration."
fi

# 5. systemd unit. System mode: a hardened unit that runs as the service user. User mode: a "systemd --user" unit of
# this account (the user manager cannot order itself after system units, so there is no network-online.target).
install -d -m 0755 "$UNIT_DIR"
if [ "$MODE" = "user" ]; then
    cat > "${UNIT}.new" <<EOF
[Unit]
Description=Pleiades Worker (user)

[Service]
Type=simple
Environment=PLEIADES_WORKER_INSTALL_MODE=user
EnvironmentFile=${ENV_FILE}
ExecStart=${PY} -m cli run
Restart=always
RestartSec=10
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=default.target
EOF
else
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
ExecStart=${PY} -m cli run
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
fi
chmod 0644 "${UNIT}.new"
mv "${UNIT}.new" "$UNIT"

"${SCTL[@]}" daemon-reload
"${SCTL[@]}" enable "${SERVICE}.service" >/dev/null
"${SCTL[@]}" restart "${SERVICE}.service"

# 6. llama.cpp, the default runtime. A failure here never fails the install: the worker keeps working with the
# runtimes it detects, and the command below retries.
LLAMACPP_READY=0
if [ "$NO_LLAMACPP" -eq 1 ]; then
    echo "llama.cpp was skipped (--no-llamacpp)."
elif run_cli runtime install llamacpp; then
    LLAMACPP_READY=1
else
    echo "warning: llama.cpp was not installed. The worker keeps using the runtimes it detects (Ollama, vLLM)." >&2
    echo "To retry: env PLEIADES_WORKER_HOME=${STATE_DIR} ${PY} -m cli runtime install llamacpp" >&2
fi

# Local runtime check: finish either way, never download Ollama or vLLM.
runtime_up=0
curl -s -o /dev/null --max-time 3 "http://127.0.0.1:11434/api/version" && runtime_up=1
if [ "$runtime_up" -eq 0 ]; then
    curl -s -o /dev/null --max-time 3 "${VLLM_URL:-http://127.0.0.1:8000}/v1/models" && runtime_up=1
fi
if [ "$runtime_up" -eq 0 ] && [ "$LLAMACPP_READY" -eq 0 ]; then
    echo "No local runtime answered (vLLM on ${VLLM_URL:-http://127.0.0.1:8000}, Ollama on 127.0.0.1:11434)."
    echo "Install vLLM (docs/operations.md, \"Linux from a repository copy\") and start it on 127.0.0.1."
fi

echo "Worker '${WORKER_NAME}' is installed and the service '${SERVICE}' is running."
echo "Next step: choose its models (Allocations in the panel, or: python -m cli allocation set <models>, as the service user)."
if [ "$MODE" = "user" ]; then
    echo "Logs: journalctl --user -u ${SERVICE} -f. Status: env PLEIADES_WORKER_HOME=${STATE_DIR} ${PY} -m cli status"
    report_linger
else
    echo "Logs: journalctl -u ${SERVICE} -f. Status: runuser -u ${SVC_USER} -- env PLEIADES_WORKER_HOME=${STATE_DIR} ${PY} -m cli status"
fi
