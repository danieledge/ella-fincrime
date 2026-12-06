# ella-fincrime

ELLA (Evidence-Led, Look-only Assistant) is a planned web-based assistant for financial-crime investigators. It reads
from transaction, order, settlement and KYC sources and from existing transaction monitoring and case management
systems, then triages alerts and recommends a disposition with cited evidence. It never writes to those systems and
never runs workflow. A person takes every action.

Status: Phase 0 vertical slice. One synthetic alert is triaged end to end with cited evidence, read-only
behaviour is proven by tests, and a stored run can be replayed byte for byte. It runs locally with no network
and no API key, on a deterministic fake model. No real model adapter exists yet.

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
environment: `ELLA_DATA_DIR` (default `data`), `ELLA_SYNTH_SEED` (7), `ELLA_MAX_REPAIR_ROUNDS` (2).

    curl localhost:8000/alerts
    curl -X POST localhost:8000/triage/ALT-0001
    curl localhost:8000/runs/<run_id>
    curl localhost:8000/runs/<run_id>/replay

The API has no authentication yet. Bind it to localhost only.

Layout: `packages/` holds the libraries, `connectors/` the two first-party connectors, `services/api` the API,
`synth/` the data generator, `tools/` repo checks. Decisions that differ from the design documents are in
[docs/adr/](docs/adr/). Dependencies and licences are in [THIRD_PARTY.md](THIRD_PARTY.md).

## Before you commit

    git config core.hooksPath .githooks

The pre-commit hook scans staged files for secrets, oversized files, files that must never be tracked, and any terms
listed in `.denylist.local`. That file is git-ignored; create it locally with one term per line.
