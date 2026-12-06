# 0131. Releases, shadow mode and promotion

Status: accepted, 2026-12-06

## Context

An approved mapping could be activated at once (ADR 0062), so the first real questions it answered were the first time anyone learned how it behaved on live traffic. The model-risk pack calls for shadow mode before anything new reaches an analyst. The activation step had nowhere to record a candidate that is running but not yet trusted.

## Decision

ELLA keeps a release store, `shadow.sqlite` in its own data directory, written only by ELLA. It never touches the source.

A release is one immutable mapping version with a state: draft, shadow, live or retired. The record holds the author of the run, the reviewers who decided on proposals, the approver of the version, who started shadow, who promoted, who retired, and a snapshot of the source account's privileges at activation and again at promotion. SQLite triggers refuse an update to the identifying columns and refuse a move the lifecycle does not allow (draft to shadow, shadow to live or retired, live to retired, draft to retired). Each transition is kept in its own table with the actor and note.

Shadow means: for a configurable share of real asks, the same planned query runs down the reference path and down the candidate mapping, at the same moment, on two threads. The reference is the live mapping if one is bound to the ask path, otherwise the oracle (the source the ask path already reads, by its canonical names), otherwise nothing. Sampling is a hash of the ask run id, so a replay samples the same asks. A bounded queue and one worker keep the comparison off the answer's path. If the queue is full the sample is dropped and counted, never waited for.

Users never see shadow output. The hook runs after the ask has finished and its evidence is stored, takes only the stored query plans, and writes only counts, timings and masked examples to the release store. A failing or slow hook cannot change an answer, because the call site catches everything.

The report holds the agreement rate with a Wilson interval, disagreements by kind, source queries and rows per path, latency per path, and up to a handful of examples. Example cells are shapes (`AAA-9{4}`); a plain value is shown only for a non-personal category field of 16 characters or fewer, and counts are shown as numbers. Nothing from a source row is kept.

The pass criteria are fixed when shadow starts and cannot be looser than the deployment floors (`ELLA_SHADOW_MIN_COMPARED`, `ELLA_SHADOW_MIN_AGREEMENT`). A report passes only if there is a reference, enough queries were compared, agreement meets the floor, the mapping's own refusals and failures stay under a limit, and its source query cost stays within a ratio of the reference.

Promotion to live needs: the approver role; a person who is neither the author of the run nor a reviewer of any proposal; a release in shadow; a passing report; and an unchanged privilege fingerprint. Promotion retires any other live release on the connector and binds the mapping to the ask path. The service enforces all of this; the routes only map errors to status codes.

## Routes

`GET /shadow/policy`; `GET` and `POST /shadow/releases`; `GET /shadow/releases/{id}`; `POST` to `.../start`, `.../rate`, `.../promote`, `.../retire`; `GET` `.../report`, `.../comparisons`, `.../reports`. Starting, rate changes and retiring are administrator actions. Reading needs the investigator role. Each step writes an audit event: `shadow.release_created`, `shadow.started`, `shadow.rate_changed`, `shadow.promoted`, `shadow.promotion_refused`, `shadow.retired`, `shadow.report_stored` and `shadow.skipped` (a direct activation).

## Consequences

A mapping now reaches analysts through a measured period and a second person. The oracle comparison on a source that already speaks canonical names tests the mapping and nothing else; against a source with no canonical view the report says `none` and cannot pass. Shadow adds one extra read per sampled query on the source, which the cost figures show.
