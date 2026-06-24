#!/usr/bin/env bash
set -euo pipefail
curl -s http://localhost:8000/models -H "Authorization: Bearer ${PLEIADES_DEMO_APPLICATION_KEY:-demo-application-key}"
