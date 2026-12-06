#!/usr/bin/env bash
# Regenerate the web client's API types from the FastAPI OpenAPI document.
#
#   scripts/gen_api_client.sh           write web/packages/api-client/openapi.json and src/generated/schema.ts
#   scripts/gen_api_client.sh --check   fail if either file differs from what the API would produce now
#
# Run it after any change to a route or a response model in services/api. CI runs --check.
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
pkg="$root/web/packages/api-client"
spec="$pkg/openapi.json"
types="$pkg/src/generated/schema.ts"
mkdir -p "$pkg/src/generated"

if [[ "${1:-}" == "--check" ]]; then
  scratch="$(mktemp -d)"
  trap 'rm -rf "$scratch"' EXIT
  (cd "$root" && uv run python scripts/export_openapi.py "$scratch/openapi.json")
  (cd "$root/web" && npx --no-install openapi-typescript "$scratch/openapi.json" -o "$scratch/schema.ts" >/dev/null)
  status=0
  cmp -s "$scratch/openapi.json" "$spec" || { echo "openapi.json is stale"; status=1; }
  cmp -s "$scratch/schema.ts" "$types" || { echo "src/generated/schema.ts is stale"; status=1; }
  [[ $status -eq 0 ]] && echo "api client is current" || echo "Run scripts/gen_api_client.sh and commit the result."
  exit $status
fi

(cd "$root" && uv run python scripts/export_openapi.py "$spec")
(cd "$root/web" && npx --no-install openapi-typescript "$spec" -o "$types")
