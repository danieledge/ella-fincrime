# 0063. The mapped connector and activation

Status: accepted, 2026-12-06

## Context

The planner and the triage tools ask for canonical names (`transactions.amount`, a `Related`
predicate between datasets). A discovered source has other names, other code spellings, amounts
in minor units and dates as epoch seconds. Something has to translate, and nothing should reach
the planner before a person has approved it.

## Decision

`MappedConnector` wraps a read-only connector and the approved mapping. It exposes canonical
datasets and fields, rewrites each request into source terms (names, code values, scaled
amounts, date forms, `Related`), calls the same four read verbs, and converts rows back. It adds
no verb. A request it cannot translate safely is refused, not approximated: a sum over amounts in
mixed currency exponents, a field that is not canonical, an unknown dataset.

Only an active version binds. Approval makes a version approved; activation is a separate step
for an administrator. Activation checks the stored text against its approved hash, runs the
validation queries again against the source, then swaps the connector, the semantic model and the
ask path in `Services` and re-registers tokens. Deactivation unbinds and restores the previous
binding. The binding is rebuilt at start-up from the active version, since the services are
rebuilt then.

Approval needs the approver role and someone other than the person who started the run or made
decisions on it. If a bulk accept was made its QA sample must be confirmed first. Every critical
mapping needs a decision of its own.

## Consequences

The search-index connector cannot do `Related`, so questions that join across datasets work only
on SQL sources until that connector can. The end-to-end test uses the SQL source for that reason.
