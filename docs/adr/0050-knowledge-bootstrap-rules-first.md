# 0050. Knowledge bootstrap: rules write the predicate, the model writes words

Status: accepted, 2026-12-06

## Context

A new deployment has SQL views, dbt files and policy documents, and no concept registry. Someone
has to turn "wholesale customer" in a policy into a predicate the compiler can run. A model can
write plausible SQL for that, and the plausible version is the dangerous one: it reads well and
selects the wrong rows.

## Decision

The predicate is never written by a model. SQL is read with sqlglot, dbt manifests and schema
files are read as data, documents are read by a small structure parser. Candidates (concepts,
code lists, field definitions, lineage edges, defined terms) come out of those readers with a file,
line range or page, and commit. A concept candidate carries a tree in the existing concept
expression language, so the existing compiler and field checks apply to it. Anything the readers
cannot express (a function call, a subquery, an unmapped column) becomes a gap with the reason,
and the concept is held back, not guessed.

The model sees redacted, tokenised snippets through the chat port and may return a label,
synonyms, a description, and proposed links from a document term to a code concept. Each link
must quote the document and name a concept that exists. Output is checked: no numbers or codes
that are not in the input, no URLs, no instructions, no label already taken. Text the model wrote
is marked machine-drafted until a person edits it, and the concept description in the registry
starts with that marker.

## Consequences

Coverage is limited to what the readers can express, and the gap list says what was left. A run
with no model at all still produces every candidate, only with plainer names.
