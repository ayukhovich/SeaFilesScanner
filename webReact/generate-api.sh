#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

echo "[webReact] Generating OpenAPI spec from REST..."
if command -v python3 >/dev/null 2>&1; then
  python3 generate-openapi.py
else
  python generate-openapi.py
fi

echo "[webReact] Generating Orval client..."
cd frontend
npx --yes orval --config orval.config.mjs

echo "[webReact] API generation done."