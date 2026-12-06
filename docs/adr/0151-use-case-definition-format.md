# 0151. Use-case definition format

Status: proposed, 2026-12-06

## Context

ADR 0150 proposes that use cases run on one governed runner. The runner needs a description of each use case that
a compliance technologist can write, a second line can read, a lint can check and an evaluation can gate. Other
products configure use cases from procedure text and task builders and do not document who approves a change or
how it is tested (`docs/landscape-use-cases.md`).

## Decision

A use case is a YAML document, `apiVersion: ella/usecase/v1alpha1`, `kind: UseCase`, stored in ELLA's own store with
file export, versioned, signed and approved the way concepts are. The author cannot approve.

Fields:

- Identity and lifecycle: `id`, `version`, `title`, `status` (`draft`, `approved`, `shadow`, `active`, `retired`),
  `owner_role`, `approver_role`, `changelog`.
- `risk_tier`: A, B, C or D. `mode`: one of `triage`, `review`, `hunt`, `explore`, `investigate`, `draft`,
  `analyse`, `report`, `knowledge`. `engine`: `runner` or `fixed_graph`.
- `intended_use`: users by role, purpose, and what it is not for.
- `subject` with typed inputs, and `goal`, which is placed at the task level of the runner's prompt frame.
- `time`: the as-of rule, the minimum point-in-time class, handling below the minimum, and whether a hindsight
  lane exists.
- `data`: classes allowed, treatment of the SAR-restricted class and of free text. `models`: optional stronger
  tier or independence from another use case's model family.
- `phases`: each with `tools.required` (deterministic steps bound to evidence roles), `tools.allowed`, a `loop`
  budget, an optional `sub_run`, an optional approval, and optional sealing of its output.
- `required_evidence` with handling when missing: abstain, restrict the vocabulary, or mark.
- `rubric`: criteria, each a plain question with a check kind (`deterministic` routine, checklist of data
  predicates, `judged` with required citations, or `citation`) and the finding it raises.
- `dispositions`: a closed vocabulary with an order of caution and exactly one abstain code, `floors`, and
  `evidence_required` per outcome.
- `escalation` and `abstain`: named conditions with parameters from a list the runner provides.
- `output`: contract id, sections, which sections carry cited claims, mandatory labels.
- `stage`: a template with slots bound to view kinds and evidence roles.
- `human`: sign-off role, default of none, reasons, assess-before-reveal rate, second reviewer rule.
- `evals`: sets with minimum sizes and gates, a red-team add-on, the shared suites. `monitoring`: use-case KRIs.
  `records`: record class and export label.

Rules:

1. Unknown keys fail the loader. There is no key that disables, reorders or exempts a guardrail.
2. A definition can narrow tools, budgets, data classes and model tier. It cannot widen them. Loop ceilings per
   tier are constants in the runner.
3. Conditions are named, not a free expression language. Data predicates reuse the predicate tree of ADR 0013.
4. A lint runs at load and in CI. It fails on a tool that does not exist or is not a read verb or local analytic;
   no abstain code; a least-cautious outcome with no positive evidence requirement in tiers A and B; tier A with
   free steps or no shadow stage; tier B or above without sign-off; an evaluation set missing, under size, or
   lacking a case for some outcome; no red-team add-on where free text is read; a pane bound to a role no phase
   produces; a sub-run deeper than one.
5. A definition becomes `active` only after its evaluation gates pass on the current runner, model and pack
   versions, and the result is stored with the version.
6. Every run record carries `use_case@version` with the pinned tool, pack, concept and rubric versions.
7. Tier A and new modes need an engineering release. A firm-authored definition is at least a moderate change.
8. A person's sign-off or approval is a typed field. No model interprets free-text feedback into a decision.

Two worked definitions, QA review of an adjudicated alert and a typology hunt, are in
`docs/use-case-platform.md` sections 4 and 5.

## Consequences

- Adding a use case is mostly SME work on the rubric and the evaluation set, provided the tools it needs exist.
- The format is `v1alpha1` and will change. Shipped definitions migrate by script. Firms do not author their own
  until it is `v1`.
- The first tooling is files, a lint command and a dry-run command. An editing screen waits until three shipped
  definitions have settled the format.
- A definition with a thin evaluation set can pass the lint and still be poor. Minimum sizes are a floor and the
  approver is the control.
- Named conditions limit what a definition can express. A use case that needs a new one waits for a release.
- A rubric change is a change to model behaviour and goes through change control with the evaluation run for that
  use case.

## Not verified

The format has not been exercised by any code. Gate values in the worked examples are proposals.
