# 0017. Result handles and the persistent token vault

Status: accepted, 2026-12-06

## Context

The model should reason over results without seeing rows, and a follow-up ("by country") must
refer to an earlier result.

## Decision

Every query result becomes a handle (`h_` plus a hash of run id, evidence id and ordinal, so a
replay produces the same id). It stores schema, row count, a compact summary and sample, a
provenance record (spec, IR, compiled SQL, concepts and versions, connector, assumptions,
as-of) and a TTL (default 24 hours). Rows are kept in the append-only handle store, which is
immutable like the ledger. The model sees handle ids and summaries only.

Summaries and samples are tokenised with a `PersistentTokenVault` (PERSON, ACCT, MERCHANT,
NAME), pre-registered from the warehouse in sorted order so numbering is stable across restarts
and replays. `GET /handles/{id}/rows` returns masked rows by default; `view=raw` needs the
investigator role and is audited as `handles.raw_read` (denials as `handles.raw_denied`).
Handles belong to their owner; another user sees 404.

Every model payload is scrubbed, then checked by `assert_clean`; a leak stops the run and is
audited as `leak.blocked`.

## Consequences

The vault is a stand-in for the production tokenisation service. Its interface is the same
two calls (`token`, `lookup`).
