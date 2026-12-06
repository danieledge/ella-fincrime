# 0150. Use cases run on one governed runner; triage stays a fixed graph; exploration is open

Status: proposed, 2026-12-06

## Context

Two graphs exist (triage, ask). The design planned four investigation graphs, and the owner's list of use cases has
grown to thirteen with more expected; the catalogue in `docs/use-case-catalogue.md` has 49. Under the current
change-control proposal each new graph is a major change with its own tests, evaluation sets, red-team set and
validation. The guardrails (ledger, citation checker, vault, validators, audit) are shared in intent and wired
separately in each graph.

The owner has also stated a core requirement: ELLA must not be limited by what somebody thought to model up front.
A user must be able to point it at an unmodelled source with read-only access and say "figure this out".
`PLAN.md` ruling 7 currently forbids the model any free-form query tool.

A survey of other products and frameworks (`docs/landscape-use-cases.md`) found one engine plus a per-use-case
bundle to be the common shape, with change control for the bundle undocumented everywhere.

## Decision

1. **Principle.** Pre-modelled concepts, typologies, mappings and use-case definitions speed work up and govern it.
   They are never the ceiling on what ELLA can examine. Exploration must work on an unmodelled source with
   read-only access and the model's own judgement, and what it finds can be promoted to governed concepts by a
   person.
2. **Latitude and reliance trade off, enforced in code.** Every result handle carries a basis, `governed` or
   `exploratory`, set by code from the tool that produced it and inherited by anything derived from it. Only
   `governed` results may feed a recommendation, an indicator, an export or an evidence pack, and those outputs
   pass the citation checker. This extends the assumption guard of ADR 0020.
3. **One governed runner.** A single fixed graph runs every use case that is not a fixed graph: load a versioned
   definition, check scope and policy, bind the subject and the as-of ceiling, gather required evidence by code,
   read untrusted text with a tool-less model call, allow a bounded number of model-chosen read-only tool calls,
   apply the rubric, draft cited output, check citations, apply floors, lint wording, check the output contract,
   choose views, and wait for a person's sign-off. Guardrails are stages of the runner and of the tool runtime. A
   definition can narrow them and cannot remove, reorder or widen them.
4. **Model freedom is a budget with a ceiling per risk tier held in the runner.** Tier A (a recommended disposition
   on a live regulated decision) has zero free steps. Tier D (answers with no disposition, including exploration)
   has the widest loop, bounded by cost, time and source load. No setting at any tier allows acting on a result,
   closing anything or skipping sign-off.
5. **Alert triage stays the fixed graph it is.** It registers a definition with `engine: fixed_graph` so the
   registry, UI, audit and use-case cards treat it uniformly. Source discovery and the knowledge bootstrap stay
   plain pipelines. A population scan is a deterministic tool.
6. **Use-case-specific deterministic work lives in typed tools** with no model call inside. A step that needs a
   model is a declared sub-run of another use case, depth one.
7. **Exploration gets generic tools inside a governed box:** schema exploration with masked samples, free-form
   read-only SQL and search DSL through the existing validators, SQL over result handles, and a per-investigation
   scratchpad; later, sandboxed code over handles and parallel sub-inquiries. The closed query IR remains as the
   governed path. Controls sit at the boundaries: the read-only source account; validators that execute a
   statement regenerated from our own parse tree, with a function allow-list per dialect; column-lineage taint
   that fails closed; a field with no approved classification treated as the most sensitive class; literals on
   classified columns passed as tokens; generic error text; a sandbox that receives the tokenised view for any
   model outside the perimeter; small-count suppression for cloud-tier payloads, scoped to quasi-identifier
   aggregates; the outbound scan; cost, time, row and concurrency caps; the audit chain. This reverses `PLAN.md`
   ruling 7.
8. **The allow-list in a definition is not the security boundary.** It is enforced by the tool runtime, and what is
   possible is decided beneath it by credentials, validators, the connector protocol and egress rules.
9. **Build order.** The open-exploration loop first (reported in progress in `packages/ella-explore`), then the
   runner with the typed ask path ported onto it, then per-use-case tools and definitions.

## Alternatives considered

- A graph per use case. Rejected: cost grows with every use case and guardrail wiring is repeated by hand.
- One agent loop for everything including triage. Rejected: the regulated path would depend on model planning, and
  a general analyst agent with every tool cannot be tested per use case.
- Keep the closed IR as the only query path. Rejected on the owner's requirement: it cannot work on an unmodelled
  source and makes the shipped model the ceiling.
- Open tools with no basis flag. Rejected: exploratory output would be indistinguishable from governed output.

## Consequences

- The structural guardrail test is written once, on the runner. A definition lint runs per use case.
- A new use case still needs a rubric an SME has reviewed, an evaluation set with gates, a red-team add-on and an
  approver. The saving is engineering and the shared conceptual-soundness argument. Whether a second line accepts
  one runner plus small per-use-case packs is not known.
- We give up, for exploration: a small validated query surface, field provenance without lineage analysis, a
  leakage argument that can be completed by enumeration, one meaning per term, query portability, predictable
  source load, and the simple claim that the model has no free-form query tool. `docs/use-case-platform.md`
  section 15.5 lists them.
- New evaluation suites are required before the open tools face a bank's data: leakage, read-only escapes, sandbox
  escape, correctness, orientation on an unmodelled source, runaway cost, the mode boundary, and injection with
  wide tools. Leakage, read-only and mode-boundary gates are zero tolerance.
- The validator becomes the most security-sensitive parser in the product, per dialect.
- Open exploration sends more about a source to the model than a typed question. Cloud-only model access is harder
  to hold for this mode, and some firms will need an in-perimeter model.
- Proposed change classes by tier replace "new agent graph is major" (`docs/use-case-platform.md` section 8).
- Documents to amend if accepted: `PLAN.md` sections 4 (ruling 7), 8 and 9; `docs/agent-graphs.md` sections 5.6 and
  8 to 10; `docs/model-risk-governance.md` section 15.2; `docs/roadmap.md` epic E2.3 and the phase order;
  `docs/regulatory-map.md` features F-03 and F-05; `docs/privacy-llm-boundary.md` for lineage taint and
  suppression.
- If the ported ask evaluation cannot pass unchanged on the runner, or a third use case needs runner changes, the
  decision should be revisited.

## Not verified

No model-risk practitioner has reviewed this. The reversal of ruling 7 reached the planning lead as the owner's
instruction through the coordinating agent and should be confirmed by the owner in the plan. `packages/ella-explore`
was not in the working tree when this was written.
