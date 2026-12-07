# Third-party dependencies

Direct dependencies of the workspace and their licences, read from package metadata on
2026-12-06. `tools/licence_check.py` checks every installed distribution, direct or not, and
fails the build on a copyleft, source-available, non-commercial or unrecognised licence.
Re-run it after any dependency change and update this table.

| Package | Locked version | Licence | Used by | Notes |
|---|---|---|---|---|
| pydantic | 2.14.4 | MIT | connector SDK, tools | |
| sqlglot | 30.38.0 | MIT | connector SDK | SQL validator |
| langgraph | 1.2.25 | MIT | orchestration | Library only. `langgraph-api` is not used (PLAN.md section 4, row 2) |
| fastapi | 0.165.2 | MIT | api | |
| uvicorn | 0.55.0 | BSD-3-Clause | api | |
| pytest | 9.2.0 | MIT | dev | |
| httpx | 0.29.0 | BSD-3-Clause | connector SDK, search-index, rest-json, llm; dev | HTTP transport for all network connectors; FastAPI test client |
| ruff | 0.17.6 | MIT | dev | |
| mypy | 2.4.1 | MIT | dev | |
| python-tds | 1.17.1 | MIT | sql-server | Default driver. Pure Python, no system library |
| pyOpenSSL | 26.5.1 | Apache-2.0 | sql-server | TLS for python-tds |
| pyodbc | not installed | MIT | sql-server, optional extra `odbc` | Needs an ODBC driver the operator installs (the vendor's driver has its own licence and is not bundled) |
| PyYAML | 6.0.4 | MIT | rest-json, mcp-bridge, concepts | Config files |
| jmespath | 1.1.0 | MIT | rest-json | Field extraction |
| mcp | 1.30.0 | MIT | mcp-bridge | Official MCP Python SDK; pulls pydantic-settings, sse-starlette, httpx-sse, python-multipart (all permissive) |
| jsonschema | 4.26.0 | MIT | mcp-bridge, orchestration, llm | Argument validation against the approved schema; view specs against schemas/view-spec/ (draft 2020-12, with `referencing`, MIT, pulled by jsonschema) |
| PyJWT | 2.15.1 | MIT | api | JWT validation. Used with the `crypto` extra |
| cryptography | 51.0.1 | Apache-2.0 OR BSD-3-Clause | api (via PyJWT), mcp, sql-server, vault | AES-256-GCM envelope encryption in ella-vault (docs/adr/0033) |
| types-PyYAML, types-jmespath, types-jsonschema | stubs | Apache-2.0 | dev | Type stubs for mypy |
| hatchling | 1.33.0 | MIT | build backend | Not installed in the environment; used at build time |

## Transitive dependencies worth knowing about

- Elasticsearch and OpenSearch have official Python clients (Apache-2.0). They are not used: each
  refuses to talk to the other product, so the search-index connector has its own small client.
  pymssql (LGPL) was ruled out for the SQL Server connector.
- `langchain-core` (MIT) and `langsmith` (MIT) arrive through `langgraph`. Nothing in this
  repo imports `langchain*`; a test enforces that. `LANGSMITH_TRACING` is forced off in
  tests and CI so nothing is sent anywhere.
- `orjson`, `certifi` and `pathspec` are MPL-2.0 (orjson is MPL-2.0 AND Apache-2.0 OR MIT).
  MPL-2.0 is file-level copyleft. They are used unmodified, which the allow-list permits
  and nothing else in the MPL family is allowed without a named exception.
- No GPL, AGPL, LGPL, SSPL, BSL or non-commercial dependency is installed. The checker's
  only named exception is `psycopg` (LGPL-3.0), approved in PLAN.md section 4, row 4, and
  not installed yet.

The project's own `ella-*` packages are skipped by the checker until the licence is chosen
(E0.1) and carry `Private :: Do Not Upload` so they cannot be published by mistake.

## Web app dependencies (web/)

Direct dependencies of the npm workspace, pinned in `web/package-lock.json`. About 430 packages
are installed in all; `tools/licence_check_npm.mjs` checks every one and fails on a licence
outside the permissive list. Exceptions are named in ADR 0104.

Shipped in the build:

| Package | Licence | Use |
|---|---|---|
| react, react-dom | MIT | UI |
| react-aria-components | Apache-2.0 | Accessible primitives (tabs, radio group, modal, tooltip) |
| @tanstack/react-router, @tanstack/react-query | MIT | Routing, data fetching |
| zustand | MIT | Client state |
| echarts | Apache-2.0 | Timeseries, Sankey, distribution charts |
| graphology, graphology-layout-forceatlas2 | MIT | Graph layout |
| ajv | MIT | Validating view specs against the repo's JSON Schemas |
| @fontsource/atkinson-hyperlegible-next, @fontsource/atkinson-hyperlegible-mono, @fontsource-variable/source-serif-4 | OFL-1.1 | Fonts, self-hosted. The licence covers the font files only |

Build and test only:

| Package | Licence | Use |
|---|---|---|
| vite, @vitejs/plugin-react | MIT | Dev server and build |
| lightningcss (via Vite) | MPL-2.0 | CSS minifier, unmodified |
| typescript | Apache-2.0 | Type checking |
| vitest, jsdom | MIT | Unit and component tests |
| @testing-library/* | MIT | Component tests |
| jest-axe | MIT | Accessibility checks in jsdom |
| @playwright/test | Apache-2.0 | Browser tests and screenshots |
| @axe-core/playwright, axe-core | MPL-2.0 | Accessibility checks in a real browser, unmodified, never shipped |
| openapi-typescript 7.13.0 | MIT | Generates `web/packages/api-client/src/generated/schema.ts` from the API's OpenAPI document (`scripts/gen_api_client.sh`). Its peer range names typescript ^5, so `web/.npmrc` sets `legacy-peer-deps` |
| eslint, typescript-eslint, eslint-plugin-jsx-a11y, eslint-plugin-react-hooks, @eslint/js, globals | MIT | Linting |

Not used on purpose: Highcharts, AG Grid Enterprise, tldraw, elkjs, BlockNote XL packages.
ESLint rejects imports of them.

## Local NER redactor (ella-vault extra `ner`, optional, not in the base install)

Read from package metadata on 2026-12-06 in a separate environment (`tools/licence_check.py`
reports 0 not allowed there). Used by `ella_vault.redact_ner` for free-text redaction inside the
perimeter (docs/adr/0042). The base install and the default tests do not need any of it.

| Package | Version | Licence | Notes |
|---|---|---|---|
| spacy | 3.8.18 | MIT | NLP pipeline. Pulls thinc (MIT), blis (BSD), cymem, preshed, murmurhash, srsly, catalogue, wasabi, weasel, confection, spacy-legacy, spacy-loggers (all MIT), numpy (BSD-3-Clause and others), typer, rich, jinja2, smart_open, cloudpathlib, requests, tqdm |
| presidio-analyzer | 2.2.366 | MIT | Optional engine around the same spaCy model. Pulls regex, tldextract (BSD-3-Clause), phonenumbers (Apache-2.0), PyYAML |
| regex | 2026.12.2 | Apache-2.0 AND CNRI-Python | Via presidio-analyzer. CNRI-Python is a permissive, OSI-approved licence; `tools/licence_check.py` now allows it |
| tqdm | 4.70.1 | MPL-2.0 AND MIT | Via spaCy. Unmodified, same treatment as the other MPL-2.0 packages above |
| en_core_web_sm | 3.8.0 | MIT | spaCy English model, 15 MB. Installed as a wheel from the spaCy models release page, not from PyPI. Trained on OntoNotes 5, which Explosion states it licenses for commercial use; WordNet 3.0 licence (permissive) for the lemmatiser tables |
| en_core_web_md | 3.8.0 | MIT | Same as sm with word vectors, 55 MB. Evaluated; better recall than sm |

Considered and not adopted, licences read from the model cards on 2026-12-06:

| Candidate | Licence | Decision |
|---|---|---|
| gliner (code) and urchade/gliner_multi-v2.1 (model) | Apache-2.0 | Permissive. Not evaluated: needs PyTorch and a 1 GB model, which is a different footprint. Recorded as the next candidate for other scripts and for names small spaCy models label as organisations |
| urchade/gliner_multi_pii-v1, knowledgator/gliner-pii-base-v1.0 | Apache-2.0 | Same as above |
| dslim/bert-base-NER | MIT | Permissive model licence over CoNLL-2003 training data (a Reuters corpus with its own research terms). Not adopted until that data licence is cleared |
| spaCy `xx_ent_wiki_sm` | MIT (model), CC BY 4.0 (WikiNER training data) | Permissive with attribution. Not evaluated; a candidate for non-English names |
| any model whose card says CC BY-NC | non-commercial | Refused. `NerRedactor` also refuses to load a spaCy model whose metadata licence is not on `ALLOWED_MODEL_LICENCES` |

`httpx` (BSD-3-Clause, already listed) is now also a direct dependency of ella-vault, for the
local-LLM redactor's calls to an OpenAI-compatible endpoint on localhost.

## ella-knowledge (knowledge bootstrap)

| Package | Version | Licence | Use |
|---|---|---|---|
| sqlglot | 30.x | MIT | Reads SQL (lineage, CASE, WHERE, joins). Parsing only; nothing is executed |
| pypdf | 7.3.0 | BSD-3-Clause | Extracts text from PDF uploads. Pure Python, no rendering |
| PyYAML | 6.x | MIT | dbt schema files and the optional column mapping file (safe_load only) |
| gitleaks | 8.x, optional | MIT | Secret scan, used when the binary is on the path; the built-in rules run either way. Not a Python dependency |

DOCX is read with the standard library (zipfile and ElementTree, after refusing DOCTYPE and entity
declarations). Considered and not installed: Docling and MarkItDown (MIT) for richer PDF and Office
conversion; they pull heavy dependency trees and can be added behind the same text interface.

## ella-discovery

Direct dependencies added by `packages/ella-discovery`, read from package metadata on 2026-12-06.
Everything else it imports is already listed above or is in the standard library.

| Package | Licence | Use |
|---|---|---|
| PyYAML | MIT | Reading and writing the versioned mapping documents |
| pydantic | MIT | Models for runs, proposals and mappings (already a dependency of other packages) |

## ella-explore

Direct dependencies added by `packages/ella-explore` for the optional `analysis` extra (the code
sandbox), read from package metadata on 2026-12-07. sqlglot and pydantic are already listed above.

| Package | Licence | Use |
|---|---|---|
| pandas | BSD-3-Clause | Table work in `run_code`, inside the sandbox |
| numpy | BSD-3-Clause (the wheel also bundles 0BSD, MIT, Zlib and CC0 parts) | Numeric work in `run_code` |
| networkx | BSD-3-Clause | Graph work in `run_code` |
| python-dateutil | BSD-3-Clause (dual with Apache-2.0) | Pulled in by pandas |
| tzdata | Apache-2.0 | Pulled in by pandas |

bubblewrap (LGPL-2.0-or-later) is a host tool that the sandbox runs as a separate process when it is
installed. It is not bundled, linked or distributed with ELLA.
