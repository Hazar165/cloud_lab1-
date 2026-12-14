#!/usr/bin/env bash
set -euo pipefail
now="$(date -u +%Y-%m-%dT%H:%M:%S.000Z)"
curl -sS -i -X POST "$INGEST_URL/measurements" \
  -H "x-api-key: $API_KEY" \
  -H "content-type: application/json" \
  -d "{\"sensor_id\":\"temp-01\",\"sensor_type\":\"temperature\",\"value\":21.5,\"unit\":\"parsecs\",\"location\":{\"lat\":50.45,\"lon\":30.52},\"measured_at\":\"$now\"}"
echo
