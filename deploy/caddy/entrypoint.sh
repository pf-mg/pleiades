#!/bin/sh
# Generates the Caddyfile from the environment and starts Caddy.
#
#   PLEIADES_ADMIN_TLS  internal (default) | acme | off     panel listener (4443)
#   PLEIADES_TLS        true | false (default)               client and worker listeners
#   PLEIADES_ADMIN_HOST host name used only when PLEIADES_ADMIN_TLS=acme
#
# The proxy never binds ports 80 or 443 (the Rocket Web owns them on the pilot
# server), so the automatic HTTP redirect is disabled.
set -eu

admin_tls="${PLEIADES_ADMIN_TLS:-internal}"
public_tls="${PLEIADES_TLS:-false}"
caddyfile=/tmp/Caddyfile

tls_internal='tls internal {
		on_demand
	}'

case "$admin_tls" in
    internal) admin_addr=':4443'; admin_tls_block="$tls_internal" ;;
    acme)
        : "${PLEIADES_ADMIN_HOST:?PLEIADES_ADMIN_HOST is required when PLEIADES_ADMIN_TLS=acme}"
        admin_addr="${PLEIADES_ADMIN_HOST}:4443"; admin_tls_block='' ;;
    off) admin_addr='http://:4443'; admin_tls_block='' ;;
    *) echo "PLEIADES_ADMIN_TLS must be internal, acme or off" >&2; exit 64 ;;
esac

case "$public_tls" in
    true|1|yes|on) public_addr_prefix=''; public_tls_block="$tls_internal" ;;
    *) public_addr_prefix='http://'; public_tls_block='' ;;
esac

cat > "$caddyfile" <<EOF
{
	auto_https disable_redirects
	servers {
		timeouts {
			read_header 30s
		}
	}
}

# Client API (Rocket Web and Rocket Desktop). flush_interval -1 streams tokens as they arrive.
${public_addr_prefix}:4000 {
	${public_tls_block}
	reverse_proxy gateway:8000 {
		flush_interval -1
	}
}

# Workers (WebSocket opened by the worker).
${public_addr_prefix}:4001 {
	${public_tls_block}
	reverse_proxy gateway:8001 {
		flush_interval -1
	}
}

# Panel and administration.
${admin_addr} {
	${admin_tls_block}
	reverse_proxy gateway:8002
}
EOF

caddy fmt --overwrite "$caddyfile"
exec caddy run --config "$caddyfile" --adapter caddyfile
