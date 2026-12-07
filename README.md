# ella-fincrime

> **This is an experiment.** It is a personal project to find out how far a read-only, evidence-led investigation
> assistant can be taken. It is not a product and is not ready for use. Do not connect it to real customer or
> transaction data. The security and privacy controls have had automated review only, no independent assessment,
> and some are known to have limits. Interfaces and design may change or be dropped without notice. No support is
> offered.

ELLA (Evidence-Led, Look-only Assistant) is a planned web-based assistant for financial-crime investigators. It reads
from transaction, order, settlement and KYC sources and from existing transaction monitoring and case management
systems, then triages alerts and recommends a disposition with cited evidence. It never writes to those systems and
never runs workflow. A person takes every action.

Status: Phase 0 vertical slice. One synthetic alert is triaged end to end with cited evidence, read-only
behaviour is proven by tests, and a stored run can be replayed byte for byte. It runs locally with no network
and no API key, on a deterministic fake model. The only real model adapter is a development one for open
exploration, off by default.

Start with [PLAN.md](PLAN.md). The detailed design documents are in [docs/](docs/).

Licence: not yet chosen. Until a licence file is added, all rights are reserved. The intended terms are in
[docs/licence-analysis.md](docs/licence-analysis.md) and need legal review first.

## Run it

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

    uv sync
    uv run pytest                          # all tests
    uv run ruff check . && uv run mypy     # lint and types
    uv run python tools/licence_check.py   # dependency licence allow-list
    uv run python -m ella_synth --seed 7 --out data/synth     # optional: write the synthetic world
    ELLA_DATA_DIR=data uv run uvicorn ella_api.app:app_factory --factory --port 8000

The API creates the synthetic world under `$ELLA_DATA_DIR/synth` on first start. Settings come from the
environment: `ELLA_DATA_DIR` (default `data`), `ELLA_SYNTH_SEED` (7), `ELLA_MAX_REPAIR_ROUNDS` (2),
`ELLA_API_TOKENS` (bearer token digests, see below), `ELLA_DEMO_CONCEPTS` (set to 1 to seed two approved "gold"
concepts for trying the which-meaning prompt) and `ELLA_JWT_JWKS_MAX_STALE_S` (how long cached signing keys may be
used while the identity provider is unreachable; default three times the refresh time).

    curl localhost:8000/alerts
    curl -X POST localhost:8000/triage/ALT-0001
    curl localhost:8000/runs/<run_id>
    curl localhost:8000/runs/<run_id>/replay

Every route except `/healthz` needs a bearer token. Set `ELLA_API_TOKENS` to `subject:role:sha256hex` entries, or
configure JWT validation; the service will not start with neither unless `ELLA_INSECURE_DEV=1`. See
[docs/adr/0011](docs/adr/0011-api-authentication-and-roles.md). Bind it to localhost only.

## Explore a database nobody has modelled

`scripts/demo.sh` also serves the synthetic unmodelled database on the **New source** screen: watch a
run, promote a finding to a concept, have a second person approve it, hunt with it, and review decided
alerts. Set `ELLA_DEV_APPROVER_TOKEN` as well as `ELLA_DEV_TOKEN` for the second person. The steps, the
real-model option and what was measured are in [docs/poc-demo.md](docs/poc-demo.md).

For the API alone set `ELLA_EXPLORE_DEMO=1`, or `ELLA_EXPLORE_DB=/path/to/copy.sqlite` for a database of
your own (read-only; a real model is then needed, since the scripted stand-in only knows the demo data).
Other settings: `ELLA_EXPLORE_SOURCE` (name, default `bank`), `ELLA_EXPLORE_MODEL` (`scripted` or
`claude-cli`), `ELLA_EXPLORE_CLI_MODEL` and `ELLA_EXPLORE_SCRIPTED_DELAY_S`.

## Try it locally

`scripts/demo.sh` (or `make demo`) generates the synthetic world, starts the API with the scripted fake model, starts
the web app in real mode against it, and prints the address. Choose a token in your own shell first. The API keeps
only its digest, and nothing is written to a file:

    export ELLA_DEV_TOKEN=$(openssl rand -hex 24)
    scripts/demo.sh

Open the address it prints and paste the same token into the sign-in box. Everything is synthetic and the model is a
scripted fake, so no network and no API key are involved. Things to try:

- Ask "show me 5 wholesale customers" and open "How this was answered" to see the concept and its version.
- Ask "show me 5 gold customers". Two approved concepts answer to "gold", so you are asked which one you mean.
- After an answer, ask "show those as a graph" as a follow-up, and expand a node from the graph.
- Open an alert from the Alerts screen. Record your own view and a reason first; the assistant's view is shown after.

The web checks run from `web/`: `npm run lint`, `npm run typecheck`, `npm test` (Vitest), and `npm run e2e`
(Playwright against a real API; the first run needs `npx playwright install chromium`). The generated API client
is checked with `make check-api-client`.

Layout: `packages/` holds the libraries, `connectors/` the two first-party connectors, `services/api` the API,
`synth/` the data generator, `tools/` repo checks. Decisions that differ from the design documents are in
[docs/adr/](docs/adr/). Dependencies and licences are in [THIRD_PARTY.md](THIRD_PARTY.md).

## Before you commit

    git config core.hooksPath .githooks

The pre-commit hook scans staged files for secrets, oversized files, files that must never be tracked, and any terms
listed in `.denylist.local`. That file is git-ignored; create it locally with one term per line.
