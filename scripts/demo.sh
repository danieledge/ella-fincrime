#!/usr/bin/env bash
# One-command local demo: synthetic world, API with the scripted fake model, web app in real mode.
#
#   export ELLA_DEV_TOKEN=$(openssl rand -hex 24)   # in your own shell; never written to a file
#   export ELLA_DEV_APPROVER_TOKEN=$(openssl rand -hex 24)   # optional second person
#   scripts/demo.sh
#
# Settings (all optional): ELLA_DATA_DIR (default data/demo), ELLA_API_PORT (8000), ELLA_WEB_PORT (5173).
set -euo pipefail
root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$root"

if [[ -z "${ELLA_DEV_TOKEN:-}" ]]; then
  cat >&2 <<'MSG'
ELLA_DEV_TOKEN is not set. The demo API needs a bearer token, and the token is never stored in the repo.
Pick one in your own shell, then run the demo again:

  export ELLA_DEV_TOKEN=$(openssl rand -hex 24)
  scripts/demo.sh

You will paste the same value into the sign-in box in the browser.
MSG
  exit 1
fi

data="${ELLA_DATA_DIR:-data/demo}"
api_port="${ELLA_API_PORT:-8000}"
web_port="${ELLA_WEB_PORT:-5173}"

# The API keeps only a digest of the token. One principal with admin and approver roles, so that
# every screen works: triage needs investigator, connector detail needs admin, concept review needs approver.
digest="$(printf '%s' "$ELLA_DEV_TOKEN" | uv run python -m ella_api.auth)"
export ELLA_API_TOKENS="demo:admin+approver:${digest}"
# A second person, so that a concept promoted from exploration can be approved (docs/poc-demo.md).
if [[ -n "${ELLA_DEV_APPROVER_TOKEN:-}" ]]; then
  second="$(printf '%s' "$ELLA_DEV_APPROVER_TOKEN" | uv run python -m ella_api.auth)"
  export ELLA_API_TOKENS="${ELLA_API_TOKENS},second:investigator+approver:${second}"
fi
export ELLA_EXPLORE_DEMO=1   # the synthetic unmodelled database, on the New source screen
export ELLA_EXPLORE_SCRIPTED_DELAY_S="${ELLA_EXPLORE_SCRIPTED_DELAY_S:-1}"
export ELLA_DATA_DIR="$data"
export ELLA_DEMO_CONCEPTS=1   # two approved "gold" concepts, so the which-meaning prompt can be tried

mkdir -p "$data"
if [[ ! -f "$data/synth/warehouse.sqlite" ]]; then
  echo "Generating the synthetic world in $data/synth"
  uv run python -m ella_synth --seed 7 --out "$data/synth"
fi

if [[ ! -d web/node_modules ]]; then
  echo "Installing web dependencies"
  (cd web && npm ci)
fi

pids=()
cleanup() {
  for p in "${pids[@]:-}"; do
    [[ -n "$p" ]] && kill "$p" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

uv run uvicorn ella_api.app:app_factory --factory --host 127.0.0.1 --port "$api_port" &
pids+=("$!")

(cd web && VITE_ELLA_API_MODE=real ELLA_API_URL="http://127.0.0.1:${api_port}" \
  exec npm run dev -w @ella/app -- --host 127.0.0.1 --port "$web_port" --strictPort) &
pids+=("$!")

wait_for() {  # url, label
  for _ in $(seq 1 120); do
    curl -fsS -o /dev/null "$1" 2>/dev/null && return 0
    sleep 1
  done
  echo "Timed out waiting for $2 at $1" >&2
  return 1
}
wait_for "http://127.0.0.1:${api_port}/healthz" "the API"
wait_for "http://127.0.0.1:${web_port}/" "the web server"

cat <<MSG

ELLA is running on synthetic data with a scripted fake model.
Open http://127.0.0.1:${web_port}
Sign in with the value of ELLA_DEV_TOKEN from this shell. Press Ctrl+C here to stop both servers.
MSG
wait
