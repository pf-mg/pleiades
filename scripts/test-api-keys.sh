#!/usr/bin/env bash
set -euo pipefail
ADMIN="${PLEIADES_ADMIN_API_KEY:-demo-admin-key}"
APP=$(curl -s -X POST http://localhost:8000/admin/applications -H "Authorization: Bearer $ADMIN" -H "Content-Type: application/json" -d '{"name":"example-app-demo","owner_id":"example-owner","system_id":"example-system"}')
echo "$APP"
