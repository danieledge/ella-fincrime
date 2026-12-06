# 0115. Knowledge review screen

Status: accepted, 2026-12-06

## Context

The knowledge bootstrap API (ADRs 0050 to 0053) turns uploaded SQL, model files and documents into candidate concepts, code lists and field definitions. A person has to check them against their source.

## Decision

/sources/knowledge starts with an upload of files or one archive. Files are read in the browser and sent as text or base64. Four tabs follow the run summary.

- Queue: tier, kind, confidence and impact in a table; detail beside it with the source lines, the compiled predicate, the data check, tokenised sample rows and the confidence signals. Machine drafts carry a "Machine-drafted" label. Accept, edit (description) and reject, with a reason, on a, e and x.
- A conflict opens above the detail with the document and code side by side, the row counts from the data, the precedence rule in words, and who may resolve it.
- Bulk accept: batches of routine facts, a drawn QA sample with its recorded seed, and accept only after the sample passes.
- Coverage and gaps: a numbered "what to supply next" list first, then ratios and gaps.
- Changes since the last run: by fact, with the files that changed and what to check again.

## Consequences

Accepting a concept saves a draft in the registry; approval stays on Governance. The edit form changes the description only.
