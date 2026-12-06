# 0052. A document and the code disagree: raise it, code wins, hold the concept

Status: accepted, 2026-12-06

## Context

A policy says wholesale means monthly turnover of 50,000 or more. The view selects segment codes
W1 and W2. Both cannot be the rule. Silently picking either hides a decision that belongs to the
owner.

## Decision

Terms are linked to code concepts by wording, and the model may propose more links. For each linked
pair the code's selection is compared with the document's claim: different values, a different
basis (turnover against segment), a different threshold, a different status. Where both can be
evaluated, the share of rows each selects is compared on the synthetic or connected data. Every
difference becomes a Conflict addressed to the concept owner. The code's predicate is what gets
stored; the conflict is raised whatever the data says.

Triage use is blocked by workflow. Accepting a conflicted concept creates a draft only and is not
submitted; approval is refused while a conflict is open; the registry already refuses to resolve a
draft for triage. Recording a decision needs the approver or admin role. Deciding for the code
releases the draft to review. Deciding for the document leaves the block in place and says the
definition must be edited and the files read again.

## Consequences

The block lives in this package, not in the registry. A caller that talks to the registry directly
can still submit the draft. A registry-level blocked reason would close that, and is a proposed
follow-up.
