#!/usr/bin/env bash
set -euo pipefail
ADMIN="${PLEIADES_ADMIN_API_KEY:-demo-admin-key}"
curl -s http://localhost:8000/admin/models/detected -H "Authorization: Bearer $ADMIN"
curl -s http://localhost:8000/admin/models/whitelist -H "Authorization: Bearer $ADMIN"
curl -s http://localhost:8000/admin/models/available -H "Authorization: Bearer $ADMIN"
