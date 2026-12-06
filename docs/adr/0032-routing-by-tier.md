# 0032. Routing by tier, with the reason recorded

Status: accepted, 2026-12-06

## Decision

`Router.decide(deployment, label, task)` returns allowed or denied with a reason and a policy
version (`route/v1`). Each call's decision is stored in the run record and the audit log.

| Payload label | T0 (own perimeter) | T1 (cloud, tokenised, zero retention) | T2 (cloud, generalised) |
|---|---|---|---|
| raw | allowed | denied | denied |
| freetext_scrubbed | allowed | allowed | denied |
| tokenised | allowed | allowed | allowed |
| generalised | allowed | allowed | allowed |

- Raw never leaves T0. A T0 deployment whose host is not on the perimeter list is denied.
- T1 needs a retention setting of `zero` or `bounded`. T2 is for generalised payloads only.
- Failover never moves to a weaker tier: `Router.pick` skips candidates whose tier is below the
  required one and logs why.
- Every deployment, T0 included, needs an admission report.

## Gap

No graph produces a `generalised` label yet. The ask and triage graphs label their payloads
`tokenised`. T2 stays closed until a graph sends banded amounts and shifted dates.
