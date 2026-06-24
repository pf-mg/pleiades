#!/usr/bin/env bash
set -euo pipefail
curl -s http://localhost:8000/admin/jobs -H "Authorization: Bearer ${PLEIADES_ADMIN_API_KEY:-demo-admin-key}"
