# ella-knowledge

First slice of the knowledge bootstrap described in `docs/knowledge-bootstrap.md`: SQL views, dbt
files and policy documents go in, reviewed concept candidates come out.

## What it does

1. Reads an upload (files or a zip or tar) in memory, within limits, with safe paths and no
   execution. Reads SQL, dbt `manifest.json` and schema files, Markdown and text, DOCX and PDF.
2. Redacts secrets before anything parses the text (built-in rules, plus gitleaks if installed).
   Findings keep a path, line, rule and salted digest, never the value.
3. Reads the files by rule: sqlglot for SQL, a small parser for documents. Produces candidates
   with a file, line range or page, and commit: concepts (as a tree in the concept expression
   language), code lists, field definitions, lineage edges, defined terms.
4. Checks each candidate predicate against the connected data through the read-only connector, with
   a query budget: row share, count, null and unobserved values, masked sample rows, and a proposed
   count-range test.
5. Asks a model (through the chat port, redacted snippets only) for labels, synonyms, descriptions
   and document-to-code links. The model never writes a predicate.
6. Compares a document's claim with the code's selection and raises a conflict when they differ.
   The code's predicate is stored; the concept stays a draft until the owner decides.
7. Scores items into tiers A, B and C, forms batches of tier A items, and supports bulk accept
   after a QA sample whose size, seed and result are recorded.
8. Builds a coverage and gaps report and, on a second run of the same source, a diff by fact (not by
   text) that flags accepted concepts for re-validation.

Accepting creates concepts through `ConceptRegistry` as the person who started the run, so that
person cannot approve them. Nothing becomes active by itself.

## Running it

HTTP routes are in `services/api/src/ella_api/knowledge_routes.py` under `/knowledge`. From Python:

    svc = KnowledgeService(KnowledgeStore(path), registry, connector, semantic_model, audit)
    run = svc.create_run(actor, files=[("views.sql", b"...")], source="warehouse")
    svc.queue(run.id); svc.coverage(run.id)

Tests: `pytest packages/ella-knowledge services/api/tests/test_knowledge_api.py`.
Eval: `python -m evals.knowledge_eval`. Synthetic corpora: `python -m ella_knowledge.synthetic DIR`.

## Optional column mapping

When source columns are renamed, upload an `ella-mapping.yaml` with `tables:` and `columns:` maps
from source names to the canonical entity and field. Without it, only names that already match the
connected schema resolve; the rest are listed as gaps.

## Known gaps

- PDF tables come back as plain lines; a code table inside a PDF is not recovered.
- Stored-flag agreement (a customer flag column against the predicate) is not compared.
- The conflict block is a workflow rule here, not a registry state.
- Only a few SQL shapes become predicates: comparisons, IN, BETWEEN, AND, OR, NOT
  and CASE flags. Functions and subqueries are reported as gaps.
- Docling and MarkItDown are not installed; richer Office and scanned-PDF input needs one of them.
