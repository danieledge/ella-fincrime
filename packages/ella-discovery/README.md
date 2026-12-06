# ella-discovery

Read-only discovery of a data source. Given a connector (search index or SQL), it reads the schema,
takes bounded samples, and proposes what the source holds in terms of ELLA's canonical model:
entity types, field mappings, code lists, keys and joins. It also produces a data dictionary, a
data-quality report and a coverage report. A person reviews and approves the result. Nothing is
used by the ask path until a version is approved and then activated.

## What it does and does not touch

It uses the four connector read verbs and nothing else. The mapping it produces holds no
credentials and no sampled values. A model, if one is given, sees field cards (names, statistics,
masks, candidate shortlists), never rows, and a leak gate blocks any payload that contains one of
the run's own values.

## Layout

- `pipeline.py`: the staged run. `introspect.py`, `sampling.py`, `profile.py`, `classify.py`,
  `codes.py`, `keys.py`, `entities.py`, `matching.py`, `quality.py`, `coverage.py`, `validation.py`.
- `llm.py`, `privacy.py`: the optional model step and the leak gate.
- `calibration.py` and `calibration.json`: raw score to confidence.
- `mapping.py`, `mapped.py`: the versioned YAML mapping and the connector that applies it.
- `service.py`, `store.py`: runs, decisions, approval, activation, drift; SQLite state.
- `shadow.py`, `shadow_store.py`, `shadow_compare.py`: releases (draft, shadow, live, retired), the shadow comparison on real asks, the report and promotion rules (ADR 0131).
- `testing.py`: synthetic renamed sources used by the tests and the evaluation.

The HTTP routes are in `services/api/src/ella_api/discovery_routes.py` under `/discovery`.

## Run it

    .venv/bin/python -m pytest packages/ella-discovery tests/test_discovery_api.py tests/test_discovery_e2e.py
    .venv/bin/python evals/discovery_eval.py            # measure with the committed calibration
    .venv/bin/python evals/discovery_eval.py --fit      # refit on dev, then measure

Design decisions are in docs/adr/0060 to 0064.

## Shadow mode

An approved version is released in shadow first. For a share of real asks (`ELLA_SHADOW_SAMPLE_RATE`, default 0.2) the same query runs on the current path and on the mapping, and the results are compared in the background. Nobody sees the mapping's answer. The report passes with at least `ELLA_SHADOW_MIN_COMPARED` queries (default 30) at `ELLA_SHADOW_MIN_AGREEMENT` (default 0.99). Promotion needs an approver who neither wrote nor reviewed the mapping, a passing report and an unchanged privilege fingerprint. `ELLA_SHADOW_REQUIRED=1` closes the direct activate route (ADR 0132). Routes are under `/shadow`.

## Limits worth knowing

- The synthetic name pools were written alongside the synonym lists, so accuracy on a real source
  will be lower. The evaluation prints a positional-names subset to show how far values alone go.
- Joins across datasets work on SQL sources in the database and on search indices in the connector, within fixed limits (ADR 0090).
- Real-server results are in ADR 0094. The false auto-accept on denormalised search documents it recorded is fixed by ADR 0120 (entity scope, one field per attribute, name-only cap); the current numbers are there.
- Only customers, accounts and transactions are in the catalogue so far.
