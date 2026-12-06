# 0114. Mapping review screen

Status: accepted, 2026-12-06

## Context

The first Sources screen listed declared fields against a source and nothing else. The discovery API (ADRs 0060 to 0064) proposes mappings, but nothing in the web app used it.

## Decision

/sources has a second-level nav (Connected sources, Mapping review, Knowledge review). /sources/mapping is a six-step wizard: Connect, Scope, Discover, Review mapping, Coverage, Activate. The URL holds the run id, so a link opens the review.

- Connect shows the read-only check result, including the write-access warning and who acknowledged it. A blocked source cannot be chosen to continue.
- Scope offers the connector's datasets as checkboxes and a list of terms that must never reach a model.
- Review is a table (source field, proposed field, confidence with number and word, masked sample, status) with a detail panel: evidence for and against, alternatives with a one-click use, flags, accept, edit, reject. Rows that need a person and critical rows are marked with a word and a shape. Keys: j and k move, a accepts, e edits, x rejects.
- Bulk accept takes a confidence floor, skips critical and needs-you rows, and shows the QA sample. Approval stays closed until the person confirms the sample.
- The diff against the previous version, approval with a note, coverage with a supported, degraded or not-supported status per indicator and question, and the data dictionary and data-quality CSV downloads follow.
- Activate lists versions and binds one. The server's role and four-eyes rules apply; the screen shows its refusal text.

## Consequences

Step 6 was first written with no shadow period. ADR 0141 replaces it with a shadow start; the direct button remains unless the deployment forbids it (ADR 0132). The real-mode end-to-end test needs two people, so global-setup creates a second token with investigator and approver roles.
