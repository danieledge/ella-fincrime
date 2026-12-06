# 0053. Bulk accept with a recorded QA sample

Status: accepted, 2026-12-06

## Context

A real upload yields hundreds of lineage edges and code lists. Reviewing each one is not going to
happen, and ticking everything is no review.

## Decision

Items get a tier from signals, not a model score. Tier A is extracted by rule, validated against
the data without flags, free of conflicts and injection flags. Machine-drafted text does not lower the tier by default;
it stays labelled and the QA sample covers it (a setting can lower it). Only tier A items form
batches, grouped by type and first source file. A batch is accepted in
bulk only after a QA sample: size max(20, ceil(1.5 sqrt n)) capped at 60 (the whole batch when it is
20 or fewer), drawn from a seed the server picks and records, frozen after the first draw. A
person marks each sampled item ok or error. More errors than allowed (none under 200 items, one at
200 or more) fails the batch and drops its items to tier B. The sample size, seed, errors and
reviewers are stored with the batch and audited.

Accepting creates concepts through the registry's public methods as the person who started the run,
so the registry's own rule that an author cannot approve applies to them. Nothing becomes active
by the bulk path; concepts with a proposed test go to review, the rest stay drafts.

## Consequences

The sample size is a pragmatic choice, not a statistical guarantee on the whole batch. The record
makes the choice visible to an auditor.
