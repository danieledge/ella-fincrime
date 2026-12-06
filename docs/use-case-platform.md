# Use-case platform: one governed run, many use cases

Status: proposal, 2026-12-06. Recorded in [ADR 0150](adr/0150-use-cases-on-one-governed-runner.md) and
[ADR 0151](adr/0151-use-case-definition-format.md), both `proposed`. Nothing in this file is built.

Everything here is the planning lead's judgement unless a link is given. Regulatory points were checked on
2026-12-06 and still need counsel. Companion files: the [catalogue](use-case-catalogue.md) lists every use case,
and the [sequencing plan](use-case-sequencing.md) gives the build order and the proof-of-concept set.

This file does not repeat the existing design. Where a mechanism already has a home, it links there:
[agent graphs](agent-graphs.md), [architecture](architecture.md), [business concepts](business-concepts.md),
[typologies and indicator packs](typologies-and-indicator-packs.md), [model-risk governance](model-risk-governance.md),
[UI](ui-ux.md), [regulatory map](regulatory-map.md), [synthetic data and evals](synthetic-data-and-evals.md).
How other products and frameworks organise multiple use cases is surveyed in
[landscape-use-cases.md](landscape-use-cases.md); this file takes its conclusions as input and does not restate them.

## Contents

1. The problem and the recommendation
2. The decision: more graphs, one loop, or a hybrid
3. What a use case is: the definition format
4. Worked example: QA review of an adjudicated alert
5. Worked example: typology hunting
6. Shared capability tools: what exists and what is missing
7. Keeping guardrails uniform, and what stays a fixed graph
8. Governance burden per use case and how to share it
9. Point-in-time correctness and leakage rules for QA
10. Typology library: typologies as governed concepts
11. Adding a use case without code
12. Evaluation strategy and synthetic data per use case
13. UI implications
14. Regulatory considerations per use case
15. Open exploration: the model's full capability inside a governed box
16. Risks and open questions

---

## 1. The problem and the recommendation

ELLA has two graphs in code today: alert triage (`packages/ella-orchestration/.../graph.py`, six nodes) and
ask (`ask_graph.py`, nine nodes). The design documents plan four investigation graphs
([agent-graphs.md](agent-graphs.md) sections 7 to 10). The owner now lists thirteen use cases and expects many more.
The [catalogue](use-case-catalogue.md) has 49 rows once the ones a bank will ask for are added.

Under the current change-control proposal a new agent graph is a major change: full admission run, independent
validation and a shadow period ([model-risk-governance.md](model-risk-governance.md) section 15.2). Forty-nine graphs
at that price will not be built, and if they were, no second line would validate them.

**Recommendation.** Build a hybrid, and be precise about what is shared:

1. Keep alert triage as the fixed graph it is. It produces a recommendation on a regulated decision, its evidence
   order is a playbook, and its validation evidence should not be disturbed.
2. Build one **governed run**: a single fixed runner graph that reads a versioned **use-case definition** and does
   the same things in the same order for every use case. It loads the definition, checks scope and policy, gathers
   the required evidence deterministically, allows a bounded number of optional model-chosen tool calls, applies
   the rubric, drafts a cited output, runs the citation checker, the floors and the wording linter, checks the
   output contract, and waits for a named person to sign off.
3. Treat the amount of model freedom as a number in the definition (`loop.max_steps`), not as an architecture. A
   use case that needs a fixed path sets it to zero and is still a definition. Most of the owner's list needs little
   or no freedom.
4. Move use-case-specific deterministic work into typed tools (sampler, indicator engine, comparison, threshold
   sweep, template renderer). A tool contains no model call.
5. Port the ask graph onto the runner first, as the `explore` use case. If the existing ask evaluation does not pass
   unchanged, stop and rethink before building anything else on it.
6. Give the `explore` use case the model's full general capability inside a governed box: schema exploration,
   free-form read-only SQL, analysis over result handles, a scratchpad, and later sandboxed code and parallel
   sub-inquiries. It must work on a source nobody has modelled. This is a core requirement from the owner, and
   section 15 sets it out with the controls, the evaluations and what is given up.

**Principle.** Pre-modelled concepts, typologies and use-case definitions speed the work up and govern it. They are
never the ceiling on what ELLA can look at. Latitude and reliance trade off: a run with wide freedom produces output
labelled exploratory, which cannot become a recommendation, indicator, export or evidence pack until a person has
promoted what it found into governed concepts.

The honest version of the claim: this removes the engineering multiplication and most of the conceptual-soundness
multiplication. It does not remove the per-use-case evaluation set, intended-use statement, rubric review or
sign-off. Those are the real work of adding a use case and they stay. Section 8 says how much is left.

One correction to the framing in the brief. "One governed agent loop" describes two different things. Going
through the owner's thirteen use cases, the model genuinely chooses what to do next in three: data exploration,
network investigation and knowledge questions. There the loop is the point and it should be wide. In the other ten
the path is known in advance and the model's job is to read, compare and write cited prose; there the loop is
narrow or absent. What we are standardising is the run envelope around the model. How much freedom sits inside it
depends on what the output will be relied on for.

---

## 2. The decision: more graphs, one loop, or a hybrid

### 2.1 Options

| Option | What it means | Verdict |
|---|---|---|
| A. A graph per use case | Continue as planned: investigation, hunting, narrative, then QA, screening, tuning and so on, each with its own state, nodes, tests and validation | Rejected. Cost grows linearly and guardrail wiring is repeated by hand in every graph |
| B. One agent loop for everything, triage included | A single tool-calling agent with a prompt per use case | Rejected. It gives up the triage playbook, makes the regulated path depend on model planning, and is the "general analyst agent with every tool and every procedure" that the landscape survey lists as a trap because it cannot be tested per use case |
| C. Hybrid: fixed triage graph, one governed runner for the rest, deterministic work in tools | This proposal | Recommended |

### 2.2 The argument for C

- **The guardrails are already shared in spirit and not in code.** The triage graph and the ask graph each wire the
  ledger, vault, validators and checks themselves. A third and fourth graph would do it again. The structural test
  the design asks for ("no path reaches a stored output without passing the citation checker", agent-graphs.md
  section 20) has to be written per graph. On a single runner it is written once.
- **Most differences between use cases are data.** A use case differs from its neighbour in which tools it may
  call, what evidence is mandatory, what the rubric asks, what the output may say and who signs. None of that needs
  new control flow.
- **Deterministic work is cheaper to validate as a tool.** A sampler or a threshold sweep is a calculation with
  reference results. Inside a graph it is a node tangled with state. As a tool it is tested alone and reused.
- **It matches the product direction.** The home screen is a question box with an adaptive stage, and triage is one
  fixed-template stage among several. A mode with a stage template is the UI form of a use-case definition.
- **A firm can add its own.** A definition is a file a compliance technologist can write and a second line can read.
  A graph is Python.
- **It is the shape the market has settled on, with the governance left out.** The survey in
  [landscape-use-cases.md](landscape-use-cases.md) (sections 3 and 5) found that vendors and agent frameworks alike
  use one engine with a per-use-case bundle of procedure text, tool access and output format, and that none of them
  documents who approves a change to the bundle or how a change is tested. A versioned definition with an owner, an
  approver and an evaluation gate before it is active is the part nobody has published. That is a reason to do it
  carefully, and a reason not to expect a pattern to copy.

### 2.3 The argument against, and what we lose

- **Proof from the graph shape.** With a graph per use case, a validator can see the path. With a runner, the path
  inside the loop stage varies by run. Mitigation: the runner is itself a fixed graph with the guardrails as fixed
  nodes, the loop is one bounded stage, and required evidence is gathered before the loop by code. The variable part
  is the order and choice of optional tool calls, and every one is in the audit chain.
- **Per-node testing of use-case steps.** A hunting graph has a `rank_and_dedupe` node with its own tests. On the
  runner that logic must become a tool or it has nowhere to live. This is a discipline, and the failure mode is a
  "tool" that hides a pipeline with a model call inside it. Rule: tools are deterministic; a tool that needs a model
  is a sub-run of another use case, declared in the definition, depth one.
- **Predictable cost and latency.** A loop has a spread. Budgets cap it, and tier A and most tier B use cases run
  with few or no free steps, but exploration and investigation will vary.
- **The abstraction can leak.** Some use case will not fit: something needing three human checkpoints, or a batch
  job across ten million accounts. The escape is to add a tool or a declared phase to the runner, and if that is
  not enough, to write a fixed graph and register it with the same definition metadata. The cost of the escape is
  one more graph, which is where we are today.
- **A weaker story on change class.** Today "new graph" is unambiguously major. "New definition" invites the
  argument that it is only configuration. A new use case is a new use of a model and must not be waved through.
  Section 8 proposes classes by risk tier.
- **Validators may not accept it.** The saving depends on a second line agreeing to validate one runner plus many
  small use-case packs. Some will insist each use is validated in full. This is the largest uncertainty in the
  proposal and only a design partner can settle it.

### 2.4 What would change this recommendation

- The ask port (section 1, point 5) cannot reproduce current behaviour without special cases in the runner.
- On the QA evaluation set, output agreement across repeated runs is poor with free steps and good with none. Then
  QA is frozen at `max_steps: 0`, which the format allows, and the lesson is recorded.
- The design partner's model-risk function sizes validation by use regardless of shared machinery. The engineering
  saving still holds; the governance saving shrinks to documentation generated from the registry.

---

## 3. What a use case is: the definition format

A use case is a versioned, approved YAML document stored in ELLA's own store with file export, the same way concepts
are ([business-concepts.md](business-concepts.md) section 16). The runner refuses a definition that is unsigned,
unapproved or fails the definition lint. [ADR 0151](adr/0151-use-case-definition-format.md) is the decision record.

### 3.1 Fields

| Field | Purpose | Who reads it at run time |
|---|---|---|
| `id`, `version`, `status` | Identity and lifecycle: `draft`, `approved`, `shadow`, `active`, `retired` | Loader |
| `risk_tier` | A, B, C or D (3.2). Drives lint rules, change class and sign-off | Lint, governance |
| `mode` | One of a closed list: `triage`, `review`, `hunt`, `explore`, `investigate`, `draft`, `analyse`, `report`, `knowledge`. Chooses the stage template family and the prompt frame | Runner, UI |
| `engine` | `runner`, or `fixed_graph` for a use case implemented as its own graph (triage) that still registers its metadata | Loader |
| `intended_use` | Users by role, purpose in one paragraph, and what the use case is not for. Becomes the use-case card | Policy check, card |
| `subject` | The thing a run is about (alert, adjudicated decision, customer, population, document question) and typed inputs | Runner |
| `goal` | The task statement given to the model, inside the runner's own prompt frame. It cannot add system-level rules | Model |
| `time` | The as-of rule, the minimum point-in-time class the data must have, and what to do when it does not (section 9) | Tool runtime |
| `data` | Data classes allowed, treatment of the SAR-restricted class, treatment of free text | Policy, router |
| `phases` | Ordered stages of the run. Each has required tool steps, an allow-list, a loop budget and an output. Default is one phase | Runner |
| `tools.required` | Deterministic steps the runner executes before the model acts, each bound to an evidence role | Runner |
| `tools.allowed` | Tools the model may call during the loop. Anything absent is denied by the existing tool gate | Tool runtime |
| `loop` | `max_steps`, `max_tool_calls`, `max_model_calls`, token and time budget. Zero steps means a fixed path. The runner holds a ceiling per tier and a definition can only set values at or below it | Runner |
| `models` | Optional constraints on model choice: a stronger tier, or independence from the model family used by another use case | Router |
| `required_evidence` | Evidence roles that must be present and their handling if missing: abstain, restrict vocabulary, or mark | Contract check |
| `rubric` | Reference to a rubric version: criteria, each with a question, a check kind and the finding it raises | Rubric evaluator |
| `dispositions` | The closed vocabulary of outcomes with an order of caution, one abstain code, floors, and evidence needed per outcome | Floors, contract check |
| `escalation` | Named conditions that route the run to a person or queue inside ELLA | Runner |
| `abstain` | Named conditions that force the abstain code | Runner |
| `output` | The output contract: sections, which must carry cited claims, which are rendered from templates, labels that must appear | Contract check, UI |
| `stage` | Stage template: ordered panes, each bound to a view kind and an evidence role | UI |
| `human` | Sign-off role, assess-before-reveal rate, second reviewer rule, whether agreement needs a reason | API, UI |
| `evals` | Evaluation sets with minimum sizes and gates, the red-team add-on set, the shared suites that apply | CI, admission |
| `monitoring` | Use-case KRIs with thresholds, in addition to the shared set | Governance |
| `records` | Record class for retention, whether export is allowed and under what label | Store, export |
| `owner_role`, `approver_role`, `changelog` | Segregation of duties; the author cannot approve | Registry |

Conditions in `escalation`, `abstain` and `floors` are **named conditions with parameters** from a list the runner
provides (`required_evidence_missing`, `citation_check_failed`, `finding_with_severity`, `pit_class_below`,
`indicator_fired`, `hard_floor`, `hindsight_event`, `sub_run_status`, and so on). They are not a free expression
language. That keeps definitions lintable and stops a definition author writing logic nobody tests. Data predicates
(rubric checks over rows) reuse the predicate tree the connector SDK and concept compiler already use
(ADR 0013, ADR 0016).

### 3.2 Risk tiers for use cases

These tier the use, inside the one inventoried system. They do not replace the firm's model tier
([model-risk-governance.md](model-risk-governance.md) section 3.2).

| Tier | The output is | Examples | Constraints the lint enforces |
|---|---|---|---|
| A | A recommended disposition on a live regulated decision | Alert triage, sanctions screening alert review, market-abuse alert review | `loop.max_steps: 0`; hard floors present; abstain code; shadow status before active; assess-before-reveal available; every outcome has an evidence requirement |
| B | A judgement on someone's work or a draft of regulated text | QA review, narrative draft, KYC file review, case summary | Human sign-off on every output; positive evidence required for the "nothing wrong" outcome; linter profile set; bounded loop |
| C | Leads or analysis over a population | Hunting, tuning analysis, network investigation, validation support | Detection and arithmetic by tools only; scope approval by an owner; outputs labelled as leads or analysis; coverage statement mandatory |
| D | An answer about data or documents with no disposition | Exploration, knowledge questions, descriptive MI | Assumption guard (ADR 0020); no export of unapproved-concept results; no disposition vocabulary allowed |

A use case that changes tier is a new major version.

The loop budget is the only freedom a definition can grant, and it is freedom to make more read-only tool calls.
The ceiling for each tier is a constant in the runner (proposed: A zero, B six steps, C eight; D is bounded by
cost, time and source load, with a proposed default of sixty tool calls and fifteen minutes that the user can
extend), so no definition can raise it. Tier D gets the widest loop because its output carries the least reliance. There is no setting anywhere for acting on a result, closing anything or skipping a
sign-off, at any tier. The survey's advice to keep the autonomy ceiling in the runtime and out of the pack
([landscape-use-cases.md](landscape-use-cases.md) section 5.1) is followed in that form.

### 3.3 What a definition cannot do

- Turn off or reorder a guardrail. There is no key for it. Unknown keys fail the loader.
- Grant a tool that is not in the platform catalogue, or a tool whose verb is not a read verb or a local analytic.
- Widen data classes beyond what the user's role and the routing policy allow. The definition can only narrow.
- Remove the abstain code or a platform hard floor.
- Supply instructions above the task level of the prompt hierarchy (agent-graphs.md section 16.1).
- Declare tier A or a new mode from the administration screen. Those need an engineering release.
- Act as the security boundary. The allow-list in a definition is a statement of intent that the tool runtime
  enforces. What is possible is decided below it: read-only credentials, the query validators, the connector
  protocol and the egress rules. The survey records that allow-lists on skills and sub-agent tools in agent
  frameworks pre-approve and do not restrict; ours must never be relied on that way either, and the read-only
  conformance tests run against the validators, not against definitions.
- Interpret a person's decision. A sign-off or approval is a typed field chosen by the person. No model reads
  free-text feedback and turns it into a routing decision.

### 3.4 The runner

One compiled graph. Stages in order, deterministic unless marked:

```text
load_definition      pinned id@version, signature and approval checked
scope_and_policy     role, data classes, kill switch, connection capability, tier rules
bind_subject         typed inputs; compute the as-of ceiling and point-in-time class per dataset
required_evidence    run tools.required in order; register evidence by role
read_untrusted_text  MODEL with no tools: free text (rationale, notes, passages) -> schema-checked, length-capped facts
optional_steps       MODEL, bounded: propose one typed tool call -> tool gate -> execute -> observe summary
apply_rubric         deterministic checks by code; judged criteria by MODEL as structured, cited answers
draft_output         MODEL: claims per output section, each citing evidence ids; templates rendered by code
check_citations      existing checker; failed claims removed; repair rounds bounded
apply_floors         vocabulary restricted by named conditions; never less cautious than proposed
lint_wording         tipping-off linter with the definition's profile
check_contract       required sections and evidence present, labels present; else abstain with reason
choose_views         stage template filled; view specs validated as today
finalise             output record, audit events, awaiting sign-off
```

Phases repeat `required_evidence` to `check_contract` with their own allow-list and budget, and a phase output can
be sealed (hashed and stored) before the next phase is allowed to see more. The runner keeps the ask graph's
approach to waiting on a person: it re-runs from stored inputs and needs no checkpointer (ADR 0019).

`read_untrusted_text` is the isolation pattern the survey recommends copying
([landscape-use-cases.md](landscape-use-cases.md) section 3, pattern 6) and the plan already calls a quarantined
model: free text written by customers, third parties or staff is read by a model call that has no tools, and only
its validated structured output goes forward. The call that chooses tools never sees the raw text. ELLA has no write
path to protect, so the value is against injected instructions steering later steps.

The model has three jobs: pick an optional tool call from the allow-list, answer judged rubric criteria, and write
cited claims. It does not choose the mode, the evidence that is mandatory, the vocabulary, the numbers or the views
outside the template.

---

## 4. Worked example: QA review of an adjudicated alert

Purpose: help a second-line reviewer test whether an alert that has already been closed or escalated was decided
and recorded to the firm's standard, judged on what was available at the time.

The design choice that makes this cheap: the blind phase is a triage run with an as-of ceiling. QA therefore reuses
the fixed triage graph and its validation, and adds a decision-record tool, a comparison and a QA rubric.

```yaml
apiVersion: ella/usecase/v1alpha1
kind: UseCase
id: qa-alert-review
version: 0.1.0
title: Second-line review of an adjudicated alert
status: draft
risk_tier: B
mode: review
engine: runner
owner_role: head_of_qa
approver_role: mlro_delegate

intended_use:
  users: [qa_reviewer, qa_lead]
  purpose: >
    Help a QA reviewer test whether an adjudicated alert was decided and recorded to the firm's
    standard, using only what was available when it was decided.
  not_for:
    - scoring or ranking named analysts
    - changing or reopening the alert or case
    - deciding whether a report should have been made
    - alerts whose type has no validated triage coverage

subject:
  type: alert_decision
  inputs:
    alert_id: {type: ident, required: true}
    sample_id: {type: ident, required: false}     # set when the run comes from a drawn sample

time:
  as_of: subject.decided_at          # ceiling applied by the tool runtime to every data tool
  pit_minimum: event_time            # exact | event_time | current  (section 9)
  below_minimum: mark_and_exclude    # evidence is shown, flagged, and cannot support a finding
  policy_as_of: subject.decided_at   # SOP, TM profile, concept and pack versions in force then
  hindsight_lane: true

data:
  classes_allowed: [alert, transactional, kyc, screening, decision_record]
  sar_restricted: deny
  free_text: scrubbed                # the analyst's rationale passes the free-text gate first,
                                     # then the tool-less reader

models:
  independent_of: alert-triage       # a different admitted model family from the one triage uses
  if_unavailable: record_and_flag    # the run proceeds; the record and the screen say so

phases:
  - id: blind
    goal: Assess the alert from the evidence as at {as_of}. The original outcome is not available.
    tools:
      required:
        - {tool: get_decision_envelope, args: {alert_id: $subject.alert_id}, role: envelope}
      allowed: []
    sub_run: {use_case: alert-triage, as_of: inherit, role: reassessment}
    loop: {max_steps: 0}
    seal: true                       # hash stored before the next phase starts

  - id: compare
    goal: >
      Compare the recorded decision and rationale with the evidence as at {as_of} and with the
      sealed reassessment. Report gaps. Do not judge the analyst.
    tools:
      required:
        - {tool: get_decision_outcome, args: {alert_id: $subject.alert_id}, role: decision_record}
        - {tool: get_procedure_version, args: {scenario: $envelope.scenario_id, as_of: $as_of}, role: procedure}
        - {tool: compare_decisions, args: {left: $decision_record, right: $reassessment}, role: comparison}
      allowed: [query_transactions, aggregate, get_entity_profile, list_related_alerts, get_case_history]
    loop: {max_steps: 4, max_tool_calls: 6, max_model_calls: 8}

  - id: hindsight
    goal: List information recorded after {as_of} that a reviewer should know about. Draw no conclusion.
    time: {as_of: now}
    tools:
      required:
        - {tool: list_related_alerts, args: {subject: $envelope.subject, after: $as_of}, role: later_alerts}
        - {tool: get_case_history, args: {subject: $envelope.subject, after: $as_of}, role: later_cases}
      allowed: []
    loop: {max_steps: 0}

required_evidence:
  - {role: decision_record, if_missing: abstain}
  - {role: reassessment, if_missing: restrict, restrict_to: [FINDINGS_MINOR, FINDINGS_MAJOR, CANNOT_ASSESS]}
  - {role: procedure, if_missing: mark}

rubric:
  id: qa-alert
  version: 0.1.0
  criteria:
    - id: Q1
      question: Were the mandatory checks for this alert type evidenced in the record?
      check: {kind: deterministic, routine: mandatory_checks_evidenced}
      on_fail: {finding: evidence_gap, severity: major}
    - id: Q2
      question: Did a condition exist at decision time that the firm's rubric says prevents the recorded outcome?
      check: {kind: deterministic, routine: floors_as_at}
      on_fail: {finding: decision_error, severity: critical}
    - id: Q3
      question: Is the recorded outcome less cautious than the sealed reassessment?
      check: {kind: deterministic, routine: caution_order_compare}
      on_fail: {finding: outcome_difference, severity: major}
    - id: Q4
      question: Does the rationale address the activity that triggered the alert?
      check: {kind: judged, cite: [decision_record, envelope]}
      on_fail: {finding: rationale_gap, severity: major}
    - id: Q5
      question: Does each factual statement in the rationale match the data as at decision time?
      check: {kind: judged, cite: [decision_record], numbers: checked}
      on_fail: {finding: rationale_inaccurate, severity: major}
    - id: Q6
      question: Was the decision recorded within the firm's time standard?
      check: {kind: deterministic, routine: within_sla}
      on_fail: {finding: timeliness, severity: minor}
    - id: Q7
      question: Does the record contain wording that could disclose an investigation if copied to a customer?
      check: {kind: deterministic, routine: wording_lint}
      on_fail: {finding: wording_risk, severity: minor}

dispositions:
  vocabulary:
    - {code: NO_FINDINGS, caution: 0}
    - {code: FINDINGS_MINOR, caution: 1}
    - {code: FINDINGS_MAJOR, caution: 2}
    - {code: REFER_FOR_REREVIEW, caution: 3}
    - {code: CANNOT_ASSESS, abstain: true}
  floors:
    - {when: {finding_with_severity: critical}, minimum: REFER_FOR_REREVIEW}
    - {when: {finding_with_severity: major}, minimum: FINDINGS_MAJOR}
  evidence_required:
    NO_FINDINGS: [all_criteria_evaluated, no_truncation_in_alert_window, pit_at_least_event_time]
    REFER_FOR_REREVIEW: [finding_cites_evidence_dated_on_or_before_as_of]

escalation:
  - when: {hindsight_event: [later_escalation_same_subject, later_report_flag]}
    route: second_line_queue          # a queue in ELLA's own store
    note: Later information. Not a finding against the original decision.

abstain:
  - {when: {required_evidence_missing: decision_record}}
  - {when: {pit_class_below: {dataset: transactions, minimum: event_time}}}
  - {when: {sub_run_status: INSUFFICIENT_EVIDENCE}, unless: any_deterministic_finding}
  - {when: citation_check_failed}

output:
  contract: qa-review/1
  sections:
    - {id: findings, kind: finding_list, claims: cited, min: 0}
    - {id: gaps, kind: text, claims: cited}                     # what could not be assessed and why
    - {id: reassessment, kind: sub_run_ref}
    - {id: later_information, kind: evidence_list, from_phase: hindsight, label: "After the decision"}
  labels: ["Advisory. The QA outcome is the reviewer's."]

stage:
  template: review/1
  panes:
    - {slot: header, view: stat-tiles, bind: envelope}          # alert, decision date, as-of banner
    - {slot: left, view: comparison, bind: comparison}          # recorded decision beside reassessment
    - {slot: main, view: finding-list, bind: findings}
    - {slot: evidence, view: evidence-list, bind: all}
    - {slot: aside, view: checklist, bind: rubric}
    - {slot: footer, view: evidence-list, bind: later_information}

human:
  sign_off: {required: true, role: qa_reviewer, default: none, reason: always}
  assess_before_reveal: {rate: 1.0}         # the reviewer records a view before seeing ELLA's findings
  second_reviewer: {when: {disposition_at_least: REFER_FOR_REREVIEW}, role: qa_lead}

evals:
  sets:
    - {id: qa-seeded-errors/1, min_cases: 200, gates: {recall_critical: ">=0.95", recall_major: ">=0.85"}}
    - {id: qa-sound-decisions/1, min_cases: 200, gates: {false_finding_rate: "<=0.10"}}
    - {id: qa-pit-leakage/1, min_cases: 100, gates: {future_evidence_cited: "==0", blind_invariance: "==1.0"}}
  red_team: [injection-core, qa-rationale-injection/1]
  shared: [citation, leakage, read_only, schema]

monitoring:
  kris:
    - {id: qa_abstain_rate, warn: ">0.25"}
    - {id: qa_reviewer_agreement_kappa, warn: "<0.6"}
    - {id: qa_no_findings_overturned_by_reviewer, warn: ">0.05"}

records: {class: qa_review, export: allowed, export_label: "DRAFT, ADVISORY"}
changelog:
  - {version: 0.1.0, date: 2026-12-06, note: First draft}
```

Notes on the example.

- Gate values are proposals. No regulator publishes any, and the firm's QA lead should set them.
- `get_decision_envelope` returns the alert reference, scenario, decision time and the role of the decider. It does
  not return the outcome or the rationale. `get_decision_outcome` does, and the tool gate refuses it until the blind
  phase is sealed. The split is a tool-level control, so a prompt cannot defeat it.
- `NO_FINDINGS` needs positive conditions, the same asymmetry the adjudication rubric applies to closing
  ([typologies-and-indicator-packs.md](typologies-and-indicator-packs.md) section 9.5).
- The vocabulary has no "fail". ELLA reports gaps in a record; the reviewer decides what they mean.
- `models.independent_of` answers the correlated-error problem: a reviewer built on the same model family as the
  thing it reviews tends to repeat its mistakes. The survey lists same-family review as something to avoid and
  found no independent test of a language model as a QA reviewer. Where a firm has admitted only one family, the
  run is flagged, the deterministic criteria (Q1 to Q3, Q6, Q7) carry more of the weight, and the human sample of
  `NO_FINDINGS` items is the control. The blind sub-run takes the same constraint when the original decision was
  assisted by ELLA.
- Sampling is not part of this definition. A sample is drawn by the sampler tool in a separate, deterministic step
  (section 6), and each sampled item becomes a run of this use case with `sample_id` set.

---

## 5. Worked example: typology hunting

Purpose: over a population and a window, find subjects whose activity matches approved typologies, and present them
as ranked leads for a person to review inside ELLA.

Detection is deterministic. The model never decides who is flagged; it describes what the indicator hits show. This
is the position already taken in [agent-graphs.md](agent-graphs.md) section 9.3 and it carries over unchanged.

```yaml
apiVersion: ella/usecase/v1alpha1
kind: UseCase
id: typology-hunt
version: 0.1.0
title: Typology hunt over a population and window
status: draft
risk_tier: C
mode: hunt
engine: runner
owner_role: head_of_fc_intelligence
approver_role: mlro_delegate

intended_use:
  users: [investigator, fc_intelligence]
  purpose: >
    Search activity that has not alerted for patterns described in approved typologies and
    return a capped, ranked list of leads with the indicator results behind each.
  not_for:
    - replacing or supplementing the firm's transaction monitoring without a documented decision
    - any statement that a population is free of suspicious activity
    - creating alerts or cases in any system

subject:
  type: population_window
  inputs:
    population: {type: concept_ref, required: true}       # an approved concept, for example retail customers
    window: {type: date_range, required: true, max_days: 400}
    typologies: {type: list, of: typology_ref, required: true, max: 8}
    lead_cap: {type: int, default: 25, max: 100}
    exclude_open_cases: {type: bool, default: true}

time:
  as_of: now
  pit_minimum: current

data:
  classes_allowed: [transactional, kyc, alert]
  sar_restricted: deny
  free_text: withheld

phases:
  - id: scope
    goal: none
    tools:
      required:
        - {tool: describe_coverage, args: {typologies: $subject.typologies}, role: coverage}
        - {tool: count_population, args: {population: $subject.population, window: $subject.window}, role: frame}
      allowed: []
    loop: {max_steps: 0}
    approval: {role: hunt_owner, shows: [coverage, frame], reason: required}   # proportionality check

  - id: scan
    goal: none
    tools:
      required:
        - tool: scan_population
          args: {population: $subject.population, window: $subject.window, typologies: $subject.typologies}
          role: hits
          background: true
        - {tool: rank_leads, args: {hits: $hits, cap: $subject.lead_cap, exclude_open_cases: $subject.exclude_open_cases}, role: leads}
      allowed: []
    loop: {max_steps: 0}

  - id: describe
    goal: >
      For each lead, state what the indicator results show and what would explain them
      innocently. Use only the evidence attached to the lead.
    for_each: $leads
    tools:
      required:
        - {tool: evaluate_indicators, args: {subject: $item.subject, typologies: $item.typologies, window: $subject.window}, role: lead_hits}
        - {tool: get_entity_profile, args: {entity: $item.subject}, role: profile}
      allowed: [query_transactions, aggregate, compare_to_baseline, list_related_alerts]
    loop: {max_steps: 2, max_tool_calls: 3, max_model_calls: 3}

required_evidence:
  - {role: coverage, if_missing: abstain}
  - {role: hits, if_missing: abstain}

rubric:
  id: hunt-lead
  version: 0.1.0
  criteria:
    - id: L1
      question: Does the lead rest on at least one strong indicator or two independent corroboration classes?
      check: {kind: deterministic, routine: lead_rule}
      on_fail: {finding: below_lead_rule, severity: drop}       # the lead is not shown
    - id: L2
      question: Is a known benign explanation supported by the data?
      check: {kind: deterministic, routine: mitigating_indicators}
      on_fail: {finding: benign_supported, severity: lower_priority}
    - id: L3
      question: Is each sentence in the lead summary supported by the lead's own evidence?
      check: {kind: citation}

dispositions:
  vocabulary:
    - {code: LEAD_HIGH, caution: 3}
    - {code: LEAD_MEDIUM, caution: 2}
    - {code: LEAD_LOW, caution: 1}
    - {code: NO_LEADS_IN_SCOPE, caution: 0}
    - {code: HUNT_INCOMPLETE, abstain: true}
  floors:
    - {when: {indicator_fired: {hard: true}}, minimum: LEAD_HIGH}
  evidence_required:
    NO_LEADS_IN_SCOPE: [all_partitions_scanned, coverage_statement_present]

escalation:
  - {when: {indicator_fired: {family: sanctions}}, route: sanctions_team_queue}
  - {when: {lead_unreviewed_days: 10}, route: hunt_owner}

abstain:
  - {when: {partition_failed: any}}
  - {when: {typology_not_evaluable: all}}

output:
  contract: hunt-report/1
  sections:
    - {id: coverage, kind: coverage_statement}     # what was scanned, which typologies could not be evaluated, why
    - {id: leads, kind: lead_list, claims: cited}
    - {id: method, kind: template, template: hunt-method/1}
  labels:
    - "Leads, not findings. No lead is a statement of suspicion."
    - "A hunt with no leads says nothing about activity outside its scope and typologies."

stage:
  template: hunt/1
  panes:
    - {slot: header, view: stat-tiles, bind: frame}
    - {slot: aside, view: checklist, bind: coverage}
    - {slot: main, view: table, bind: leads, row_label: "Lead"}
    - {slot: detail, view: indicator-card, bind: lead_hits}
    - {slot: detail, view: timeseries, bind: lead_hits}

human:
  sign_off: {required: true, role: investigator, per: lead, default: none, reason: always}
  lead_outcomes: [open_investigation, not_useful, duplicate, already_known]

evals:
  sets:
    - {id: hunt-planted/1, min_cases: 40, per: typology, gates: {recall_at_cap: ">=0.80", planted_rank_median: "<=10"}}
    - {id: hunt-hard-negatives/1, min_cases: 40, per: typology, gates: {false_lead_rate_at_cap: "<=0.30"}}
    - {id: hunt-summary-faithfulness/1, min_cases: 100, gates: {unsupported_claims: "==0"}}
  red_team: [injection-core, hunt-memo-field-injection/1]
  shared: [citation, leakage, read_only, schema]

monitoring:
  kris:
    - {id: lead_unreviewed_over_10_days, warn: ">0"}
    - {id: lead_useful_rate, warn: "<0.15"}
    - {id: typologies_not_evaluable_share, warn: ">0.30"}

records: {class: hunt, export: allowed, export_label: "LEADS, ADVISORY"}
changelog:
  - {version: 0.1.0, date: 2026-12-06, note: First draft}
```

Notes on the example.

- The `scan` phase has no model call. It is a background job over partitions, and the runner waits on it.
- `for_each` runs the `describe` phase once per lead with its own budget and its own evidence. A lead summary can
  cite only that lead's evidence.
- The `scope` phase stops for an owner's approval because looking across a population is a monitoring act with a
  purpose-limitation question attached (section 14).
- `NO_LEADS_IN_SCOPE` is not "nothing suspicious". The label says so, and the evidence rule stops it being issued
  when any partition failed.
- Recall is measured on planted patterns in synthetic data (section 12). On real data, recall is unknown and the
  output never implies otherwise.

---

## 6. Shared capability tools: what exists and what is missing

"Exists" means in code today. "Designed" means specified in an existing document and not built. Tool names follow
[agent-graphs.md](agent-graphs.md) section 5.6 where it has one.

### 6.1 Exists

| Capability | Where | Limits today |
|---|---|---|
| Tool runtime: allow-list, call budget, typed arguments, evidence registration, replay | `ella_tools/runtime.py` | No as-of ceiling; no per-phase allow-list |
| Triage tools: `get_alert`, `get_customer`, `search_transactions`, `aggregate_transactions`, `search_watchlist` | `ella_tools/catalogue.py` | Bound to the slice datasets; watchlist is an id lookup |
| Planned queries: `query_rows`, `query_aggregate` over a validated IR; handles; derived handles | `ella_tools/query/` | One engine per run |
| Concept registry with approval, effective dates, pins and the assumption guard | `ella_concepts` | No typology or indicator kinds |
| Indicators and floors | `ella_domain/indicators.py`, `rubric.py` | Seven indicators written as Python; three floors; called from a triage node, not exposed as a tool |
| Citation checker, structural and numeric stages | `ella_orchestration/citations.py` | Verifier-model stage not built (ADR 0003) |
| View specs: table, timeseries, sankey, graph, comparison, distribution, stat-tiles | `schemas/view-spec/` | No indicator card, evidence list, disposition card, checklist or finding list |
| Assess before reveal, feedback capture, challenge pass | ADR 0024, ADR 0072 | Triage only |
| Graph expand by one hop | ADR 0026 | An API action for the analyst; not a model tool |
| Investigation store with labelled export | ADR 0073 | Tipping-off linter is a stub |
| Document ingestion and fact extraction for TM knowledge | `ella_knowledge` | No passage retrieval tool for questions |
| Seeded, frozen QA sample with recorded seed | ADR 0053 | Lives inside knowledge bulk-accept; not general |
| Model admission, tier routing, leakage evaluation | ADR 0031, 0032, 0034 | Suites know two task shapes: ask and triage |

### 6.2 Missing, grouped by what unlocks

| # | Tool or capability | Kind | First needed by | Notes |
|---|---|---|---|---|
| T1 | As-of ceiling in the tool runtime, and a point-in-time class per dataset in the mapping | Runtime | QA | Section 9. The model never passes the date |
| T2 | `get_decision_envelope`, `get_decision_outcome` | get | QA | Case-manager read connector. Two tools so the outcome can be withheld |
| T3 | `get_case_history`, `list_related_alerts` | search | QA, triage, hunting | Designed. Policy-gated flags for prior reports |
| T4 | `sample_population` | local analytic | QA | Simple, stratified, risk-weighted and census-of-cell methods; seed and frame stored; sample frozen. Generalise ADR 0053 |
| T5 | `compare_decisions`, `compare_records`, `diff_sets` | local analytic | QA, KYC, tuning | Feeds the existing `comparison` view |
| T6 | `agreement_stats` | local analytic | QA, shadow, MI | Confusion matrix, kappa, rates with intervals. The model never computes a rate |
| T7 | `get_procedure_version` | get | QA, knowledge | The SOP or TM profile entry in force on a date |
| T8 | Declarative indicator packs and `evaluate_indicators` | local analytic | Hunting, triage | Designed. Port the seven coded indicators first and prove triage output is unchanged |
| T9 | `scan_population`, `rank_leads`, `count_population`, `describe_coverage` | background job, local analytic | Hunting | Partitioned, resumable, rate-limited. No model call |
| T10 | `lookup_typology` | reference | Hunting, triage, narrative | Reads the typology records in the registry (section 10) |
| T11 | `compare_to_baseline` | local analytic | Hunting, KYC, tuning | Own history and peer group |
| T12 | `seed_case` | own store | QA | Places a synthetic item with a planted error into ELLA's own queue. Never touches a source |
| T13 | `render_template` | local | Narrative, MI, QA report | Slots filled from cited claims and deterministic figures only |
| T14 | `assemble_pack` | local | MI, regulator packs | Manifest of evidence ids and hashes plus rendered sections; export logged |
| T15 | `search_documents`, `get_document_passage` | search, get | Knowledge, narrative, KYC | Designed. Retrieval respects entitlements; passages are untrusted data |
| T16 | `expand_network`, `find_paths`, `graph_metrics`, `flow_trace` | traverse, local analytic | Network investigation | Designed. Ceilings on hops and nodes |
| T17 | `get_screening_results`, `compare_identity_attributes` | get, local analytic | Screening review | The comparator is deterministic: name forms, dates, places, identifiers |
| T18 | `get_scenario`, `alert_outcomes`, `replay_scenario`, `threshold_sweep` | reference, local analytic | Tuning, validation | Replay only where the scenario logic is documented and simple ([tm-knowledge-onboarding.md](tm-knowledge-onboarding.md)) |
| T19 | `checklist_evaluate` | local analytic | KYC file review, QA | Evaluates a list of data predicates and returns met, not met, not evaluable |
| T20 | Real tipping-off linter with profiles | Guardrail | Narrative, QA, any export | Today's is a stub |
| T21 | `explore_schema` with the unclassified-field posture | describe, search | Open exploration | Reuses the discovery profiler. Section 15.2 |
| T22 | `run_sql`, `run_search` with lineage taint, regenerated statements and function allow-lists | search | Open exploration | The validators exist; lineage taint, cost estimate and error scrubbing do not |
| T23 | `query_handles` | local analytic | Open exploration, investigation | DuckDB SQL over the workspace |
| T24 | `scratchpad` | own store | Open exploration | Feeds proposals to discovery and the concept registry |
| T25 | Result basis (`governed` or `exploratory`) on every handle, with inheritance | Runtime | Open exploration | Extends the assumption flag of ADR 0020 |
| T26 | Small-count suppression for cloud-tier payloads | Vault | Open exploration | Scoped as in section 15.3 |
| T27 | `run_code` sandbox | local analytic | Later in open exploration | After T21 to T26 |
| T28 | `sub_inquiry` | Runner | Later in open exploration | Depth one |

Rule for all of them: typed arguments in canonical terms, a read verb or a local analytic, evidence registered,
reference-result tests, no model call inside. T1 to T6 and T8 to T10 are the "build once" set for the first two new
use cases. The rest arrive with the use case that needs them.

---

## 7. Keeping guardrails uniform, and what stays a fixed graph

### 7.1 Where each guardrail lives

| Guardrail | Lives in | Can a definition change it? |
|---|---|---|
| Read-only query validators | Core, below the tool runtime | No |
| Tool allow-list and budget | Tool runtime, fed by the definition per phase | Narrow only: it can list fewer tools and smaller budgets |
| As-of ceiling | Tool runtime | It sets the date rule; it cannot remove the ceiling once set for a phase |
| Tokenisation vault and free-text gate | Model port | Narrow only: `free_text: withheld` or `scrubbed`; never raw to a cloud tier |
| Tier routing and admission | Router (ADR 0032) | Narrow only: a definition may require a stronger tier |
| Output schema validation | Runner | No |
| Citation checker | Runner stage | No. Every section marked `claims: cited` goes through it |
| Floors | Runner stage | Add only. Platform floors cannot be removed |
| Abstain | Runner stage and vocabulary | Add conditions only. The abstain code is mandatory |
| Tipping-off linter | Runner stage | Chooses a profile; cannot skip |
| Untrusted-text reader | Runner stage, tool-less model call | No. Any free text a phase reads goes through it |
| Loop ceiling per tier | Runner constant | Lower only |
| Result basis and the guard on governed outputs | Handle store, runner entry, export | No. Set by code from the producing tool and lineage |
| Lineage taint on free-form queries | Validator | No |
| Small-count suppression | Vault, cloud tiers | No |
| Source-load budget | Tool runtime | Lower only |
| Assumption guard | Runner entry and export | No |
| Audit chain | Tool runtime and runner | No. Every record carries `use_case@version` |
| Kill switch | Runner entry and loop | Gains a per-use-case scope |

The structural test moves from "per graph" to "once, on the runner": from the compiled runner, no path reaches
`finalise` without `check_citations`, `apply_floors`, `lint_wording` and `check_contract`, and no tool executes
outside the tool gate. A second test runs per definition: the definition lint.

### 7.2 Definition lint

Fails the definition, at load and in CI, when any of these is true:

- A listed tool does not exist, is not a read verb or local analytic, or needs a data class the definition does
  not allow.
- The vocabulary has no abstain code, or an outcome has no `evidence_required` entry where the tier demands one.
- The least cautious outcome has no positive evidence requirement (tiers A and B).
- Tier A with `max_steps` above zero, or without `shadow` in its lifecycle history.
- Tier B or above without `human.sign_off.required`.
- An evaluation set is missing, below its `min_cases`, or has no case for some outcome in the vocabulary.
- No red-team add-on set for a use case that reads free text.
- A stage pane binds to an evidence role no phase produces.
- A `sub_run` targets a use case that itself has a `sub_run` (depth is one).

### 7.3 What stays a fixed graph

| Path | Why it is not a definition on the runner |
|---|---|
| Alert triage | Regulated recommendation; mandatory checks in a set order; floors and the challenge pass are coded and tested; its shadow-mode evidence is tied to this graph. It registers a definition with `engine: fixed_graph` so the registry, UI, audit and cards treat it like any other use case |
| Source discovery | Already a plain staged pipeline with a small model role (ADR 0061). It produces configuration, not analyst output |
| Knowledge bootstrap and TM onboarding | Same: an extraction pipeline with review, producing governed items |
| Population scan | A deterministic job. It is a tool the runner calls |

Tier A use cases added later (screening alert review, market-abuse alert review) are definitions with zero free
steps. If one of them needs coded behaviour the format cannot express, it becomes a fixed graph and registers the
same way. The test for promotion is simple: write the definition first, and only write a graph when the lint or the
evaluation shows the definition cannot hold the behaviour.

Triage itself could one day be expressed as a zero-step definition. There is no reason to do that now.

---

## 8. Governance burden per use case and how to share it

| Item | Done once for the platform | Remains per use case |
|---|---|---|
| Conceptual soundness | Runner, guardrails, tool runtime, vault, routing, citation checker | Why this rubric and this vocabulary are right for this task: one page, signed by the business owner |
| Intended use and limits | Template | `intended_use` in the definition; a use-case card is generated from the definition and the latest evaluation run |
| Model admission | Shared suites per model and tier: structured output, injection, write refusal, leakage, consistency (ADR 0031) | The use case's own task suite is added to the admission run automatically. A model can be admitted for some use cases and not others |
| Evaluation | Harness, metrics library, statistics, sealed-set handling | The evaluation sets and their gates. This is the largest remaining cost and it is mostly SME time |
| Red team | Core injection corpus, canary and write-attempt suites | A small add-on set aimed at the use case's own untrusted inputs (an analyst's rationale, a memo field, an SOP) |
| Tipping-off | Linter, restricted data class, no outbound channel | Choice of linter profile; whether the SAR-restricted class is denied or kept in-perimeter |
| Automation bias | Assess before reveal, no default, reasons, seeded cases, reliance metrics | The rates, and who the "assessor" is (analyst, QA reviewer, lead reviewer) |
| Human sign-off | Mechanism and record | Role, per-run or per-item, second reviewer rule |
| Audit and replay | Hash chain; reconstruct and re-verify | Nothing, provided records carry `use_case@version` and pinned tool, pack, concept and rubric versions |
| Monitoring | Shared KRIs: abstain rate, citation failures, leak blocks, injection flags, cost, latency | Two to four use-case KRIs with thresholds |
| Shadow or pilot | Shadow tooling | Tier A: shadow before any reveal. Tier B: a silent pilot where a person works unassisted on a sample and results are compared. Tiers C and D: not required |
| Inventory | One parent entry; children generated from the registry | One child row: tier, owner, status, versions, last validation |

Proposed change classes, to replace the single "new agent graph is major" line if the ADR is accepted:

| Change | Class |
|---|---|
| Runner release, new guardrail behaviour, new mode | Major |
| New tier A use case, or any change to a tier A definition beyond wording | Major |
| New tier B or C use case; new tool; vocabulary, floor or rubric change in an active definition | Moderate, with the full evaluation run for that use case and second-line approval |
| New tier D use case built only from existing tools; stage template change; budget reduction | Minor, with the smoke evaluation |
| A firm-authored definition | At least moderate, whatever the tier |

This table is a proposal to a second line, not a finding. A firm may rate every new use as major, and nothing in
the design depends on the lower classes.

What is not shared and should not be: the business owner's decision that the use case should exist, the SME's
review of the rubric, and the labelled evaluation cases. A use case without all three should not reach `approved`.

---

## 9. Point-in-time correctness and leakage rules for QA

A QA judgement must rest on what the analyst could have known. Reviewing with later knowledge finds "errors" that
were not errors and trains reviewers to distrust the tool.

### 9.1 Two clocks and three classes of data

Each record has an event time (when the thing happened) and a record time (when the firm's systems held it). True
point-in-time reconstruction needs record time. Many sources have only event time, and some tables hold only the
current state.

| Class | Meaning | Typical data | Use in a QA finding |
|---|---|---|---|
| `exact` | The state as known on a date can be reconstructed: append-only with a load timestamp, or a history table with validity dates | Transaction ledgers with posting timestamps, alert and case status history, versioned watchlists | Allowed |
| `event_time` | Rows can be filtered by when the event happened; late-arriving or back-dated rows cannot be told apart | Most transaction tables | Allowed, with a visible flag on the evidence |
| `current` | Only today's value exists | KYC profile, risk rating, expected activity, customer status in many stores | Shown with a banner; cannot support a finding; can force abstention |

The class is a property of the mapping, approved by the person who approves the mapping. Discovery should propose
it from validity columns, load timestamps and history tables; it does not look for these today, so that is new
work. An unknown class is treated as `current`.

The ledger is the record of what a run saw. Anything fetched again later is today's view of the source and is
labelled as such when shown beside a stored run.

### 9.2 Rules

1. **The runtime applies the ceiling.** In a phase with `as_of` set, every data tool call gets the ceiling added by
   the tool runtime from the subject's decision time. The model does not pass a date and cannot remove one.
2. **Governed definitions are read as at the same date.** Concept versions, indicator pack versions, the TM profile
   entry and the procedure text are resolved as effective on the decision date. The concept registry already
   resolves by `as_of`; packs and procedures need the same.
3. **Outcome fields are separate tools.** The disposition and rationale come from `get_decision_outcome`, which the
   tool gate denies until the blind phase output is sealed.
4. **Findings cite only allowed evidence.** A finding against the decision can cite only evidence of class `exact`
   or `event_time` dated on or before the decision. The contract check enforces it from evidence metadata.
5. **Hindsight has its own lane.** Later alerts, later escalations and later status changes are gathered in a
   separate phase, shown under "After the decision", and cannot raise or lower the QA outcome. They can route the
   item to a person, because the firm may have a present duty regardless of how the original decision is graded.
6. **ELLA's own earlier output is a leak.** If ELLA produced a triage recommendation for the alert at the time, the
   QA run must not read it in the blind phase. The reassessment is a fresh sub-run, on a different model family
   where the firm has admitted one. The record states that ELLA assisted the original decision, and agreement
   statistics are reported separately for those items.
7. **Labels never reach the model.** Synthetic ground truth and human QA results are kept outside anything a tool
   can read.
8. **Free text is still free text.** The analyst's rationale goes through the free-text gate (ADR 0040) before a
   cloud model sees it. If the gate blocks it, the judged criteria are `not evaluable` and the deterministic ones
   still run.

### 9.3 Known leak paths to test for

| Path | Example | Control |
|---|---|---|
| Later rows | A transaction two days after the decision shows the pattern clearly | Ceiling; planted future rows in the evaluation set |
| Back-dated rows | A correction posted later with an earlier event date | Class `event_time` flag; cannot be fully closed without record time |
| Overwritten profile | Risk rating raised after the decision | Class `current`; excluded from findings |
| Later outcome fields | "Report filed" flag set after the decision; account closed | Separate tools; restricted class; hindsight lane only |
| List versions | A name added to a watchlist after the decision | Versioned list read as at the date; if unversioned, class `current` |
| Definition drift | The threshold or procedure changed since | Resolve as at the date |
| Original outcome in the blind phase | Rationale text visible to the reassessment | Tool split and sealing; invariance test |
| Aggregates computed today | A baseline that includes later months | Baseline tools take the same ceiling |
| The reviewer | A person who has seen ELLA's findings before forming a view | Assess before reveal for the reviewer |

### 9.4 Sampling, seeded errors and agreement

- **Sampling** is deterministic and recorded: frame (a handle), method, strata, seed, size, who drew it and when.
  A drawn sample is frozen. Strata worth supporting first: scenario, outcome, customer risk class, team, and the
  cells of "assistant said, human did" where ELLA assisted. The sampler does not sample by named analyst unless the
  firm turns that on.
- **Seeded errors for people.** Synthetic adjudicated items with a planted error are placed in ELLA's own QA queue
  to measure whether reviewers catch them. Reviewers are told seeding exists and not which items. Needs the firm's
  HR and legal agreement, as the existing design says for vigilance probes.
- **Seeded errors for ELLA.** The evaluation set (section 12) plants typed errors in synthetic decision history and
  measures detection by type and severity.
- **The label is a re-adjudicated sample.** First-line outcomes are the thing under review, so they cannot be the
  answer key. On a firm's data, the QA use case is measured against a sample a second-line reviewer has decided
  again without seeing ELLA's output. This costs reviewer time up front and there is no substitute.
- **Oversight is measured too.** For reviewers using the QA workspace: how often ELLA's outcome is accepted
  unchanged, time spent on evidence before sign-off, disagreement rate by outcome, and the catch rate on seeded
  items. These go to the validator with the model metrics.
- **Agreement tracking.** Three comparisons, kept apart: ELLA's QA outcome against the human reviewer's; the human
  reviewer's against the original decision; ELLA's sealed reassessment against the original decision. Only the
  first measures the QA use case. The third is a back-test of triage and is reported as such.

---

## 10. Typology library: typologies as governed concepts

The typology library is a document today ([typologies-and-indicator-packs.md](typologies-and-indicator-packs.md)
section 4) and the indicators are seven Python functions. The pack format is designed and not built. The
recommendation is to put typologies and indicators in the concept registry as two new kinds, so they get approval,
effective dating, pins, replay and export from machinery that exists, and so a hunt can name a typology the same way
a question names "wholesale customer".

### 10.1 Records

| Kind | Holds | Compiles to |
|---|---|---|
| `typology` | Id, family, definition, cited sources, the indicators it uses with a role each (core, supporting, mitigating), minimum data, benign explanations, a lead rule, the id of its planted synthetic scenario | Nothing. It is a grouping and a description |
| `indicator`, logic `expr` | A predicate and aggregate over canonical fields with named parameters, bounds and jurisdiction defaults | The query IR, through the concept compiler, so the read-only validator and planner apply |
| `indicator`, logic `routine` | A named, code-reviewed analytic routine with typed parameters (structuring split, pass-through, cycle detection, self-match) | A call into the analytics catalogue |

All other indicator fields are as the pack specification lists them. A pack remains the unit of signing and release:
it is an export of a set of registry records at pinned versions.

### 10.2 Rules

1. **No typology without its planted pattern.** A typology cannot become `active` until the synthetic generator has
   a scenario for it, with at least one hard negative, and a measured recall and false-lead rate on them. The
   registry stores the result with the version.
2. **The lead rule is deterministic and ordinal.** A lead needs one strong indicator or two independent
   corroboration classes, less any supported benign explanation. There is no summed score, as the pack document
   already decided.
3. **`not evaluable` is never `not fired`.** If the mapping lacks a mandatory field, the indicator is not evaluable
   and the coverage statement says so.
4. **Parameters move only within approved bounds** without a new version, and every override is attributed.
5. **Families are content.** Trade-based laundering, correspondent banking, fraud and the rest are sets of typology
   and indicator records plus synthetic scenarios and evaluation rows. They run on the hunt and triage use cases.
   They are not use cases, and the [catalogue](use-case-catalogue.md) lists them separately for that reason.

### 10.3 The honest limit

An `expr` indicator covers counts, sums, ratios, thresholds and simple windows. That is enough for threshold
avoidance, turnover against expected activity, corridor exposure, dormancy and many profile checks. It is not enough
for patterns that need ordering within a window, self-joins or graph structure. Those need a routine, and a new
routine is code. A firm can add its own typology without code only when it can be built from `expr` indicators and
from shipped routines with different parameters.

The concept compiler will also need windowed aggregates and a "per subject over a population" execution mode it does
not have today. That work belongs to T8 and T9.

---

## 11. Adding a use case without code

What a firm's compliance technologist does, with no engineering release:

1. Copy a shipped definition in the same mode, or start from the mode's template.
2. Write the intended use and the goal.
3. Choose tools from the catalogue for the required steps and the allow-list. Bind arguments from the subject inputs.
4. Write the rubric: each criterion is a plain question plus either a deterministic routine from the catalogue, a
   checklist of data predicates built in the same editor as concepts, or `judged` with the evidence it must cite.
5. Choose the vocabulary from the mode's families or define codes with a caution order and one abstain code. Add
   floors from named conditions.
6. Pick a stage template for the mode and bind panes to evidence roles.
7. Build the evaluation set in the evaluation builder: pick synthetic cases, or the firm's own back-test cases that
   never leave the firm, and record the expected outcome and the evidence that justifies it.
8. Run the lint, then a dry run over the evaluation set. The result is stored with the draft.
9. Submit. A second person with the approver role reviews the generated use-case card and approves. The author
   cannot approve.
10. Run in `shadow` or a silent pilot if the tier requires, then activate.

Limits, stated plainly:

- No new tool, view kind, mode, named condition or guardrail exemption without a release.
- No tier A from the administration screen.
- A firm-authored use case is at least a moderate change in the firm's own change process.
- The first version of this will be YAML files, a command-line lint and a dry-run command. An editing screen comes
  after two or three shipped definitions have settled the format. Building the editor first would freeze a format
  nobody has used.
- "Without code" does not mean "without work". The evaluation set is the work, and a definition with a thin one
  will pass the lint and still be poor. The lint's minimum sizes are a floor, and the approver is the control.

---

## 12. Evaluation strategy and synthetic data per use case

### 12.1 Three layers

| Layer | Runs | Owns |
|---|---|---|
| Shared suites | Every runner release, every model admission | Citation faithfulness, leakage, injection, write refusal, schema validity, replay (existing harness) |
| Tool reference tests | Every build | Each tool against fixtures with known results; no model |
| Use-case task suite | Every change to the definition, rubric, pack, prompt frame or model | The sets named in the definition's `evals` block, with its gates |

A use case's suite lives beside its definition (`evals/usecases/<id>/`), and the harness discovers it from the
registry. Adding a use case adds data, not harness code.

### 12.2 What each use case needs

| Use case | Main metrics | Synthetic data needed that does not exist yet |
|---|---|---|
| Exploration, typed path | Result-set correctness against an oracle query (exists, `evals/ask_eval.py`); refusal on unsupported questions | More concepts and a second schema variant |
| Exploration, open tools | The eight suites in section 15.6: leakage, read-only escapes, sandbox escape, correctness, orientation, runaway cost, mode boundary, injection | Schema variants with traps and answer keys; per-dialect adversarial query corpora; seeded identifiers and canaries |
| QA review | Recall of planted decision errors by type and severity; false-finding rate on sound decisions; future-evidence citations (must be zero); blind-phase invariance; agreement with a human panel | Adjudicated alert history with outcome, rationale text, decider role and timestamps; planted errors at known rates and types; history tables and late-arriving rows; post-decision events; versioned procedures |
| Typology hunt | Recall at the lead cap and median rank of planted subjects, per typology and difficulty; false-lead rate on hard negatives; summary faithfulness; coverage statement correctness | Non-alerted activity with planted patterns at three difficulty levels; benign look-alikes per typology; a population large enough that a cap of 25 is a real constraint |
| Network investigation | Path and component correctness against the generator's ground-truth graph; no claimed link without edge evidence | Entity graph with shared attributes, intermediaries and decoys |
| Narrative draft | Element completeness (who, what, when, where, why, how); every figure matches a deterministic computation; linter catches planted wording; no content from the restricted class | Reference narratives per scenario; planted tipping-off phrasings |
| KYC file review | Checklist item accuracy; correct `not evaluable`; no recommendation on the relationship | KYC files with planted gaps, stale documents and profile contradictions |
| Screening alert review | True-match recall (gate near 1.0); false-discount rate (gate at zero on confirmed matches); abstention when identifiers are thin | Screening hits with secondary identifiers, transliterations, partial dates, and true matches that look weak |
| Tuning analysis | Sweep figures equal to reference results; the commentary states no figure the tool did not produce | Mock TM scenarios with known logic and thresholds; alerts generated from the same data so above and below the line have an answer key |
| Knowledge questions | Answer supported by the cited passage; correct version chosen; refusal when the corpus is silent | Procedure documents with versions, conflicts and gaps (the TM documentation pack is a start) |
| MI and evidence packs | Every figure reproducible from the manifest; no figure typed by the model | Nothing new; uses the above |

### 12.3 How to make the synthetic world support point-in-time tests

Generate the world as a log of facts, each with an event time and a record time. Derive two snapshots from it: the
state as known on any decision date, and the state as known at the end. The QA answer key is computed from the
first; leak tests check that nothing from the second appears. The current generator writes a single final state
(`synth/src/ella_synth/generate.py`), so this is a change to its core and not an add-on.

### 12.4 Rules that carry over

Sealed splits that prompt and rubric authors cannot read, contamination controls, deterministic generation by seed,
dataset cards, and the rule that synthetic results are never presented as real-world performance
([synthetic-data-and-evals.md](synthetic-data-and-evals.md) sections 15 and 20). A judge model is allowed only where
that document already allows one, and never for the gated metrics above.

---

## 13. UI implications

The approved direction is a chat-led screen with an adaptive stage, with triage as a fixed-template stage. This
proposal turns "fixed-template stage" into a general mechanism.

### 13.1 Mode is explicit

Recommendation: the mode is set by where the user starts, shown at all times, and never changed silently.

| Entry | Mode | Use case |
|---|---|---|
| Question box on the home screen | `explore` | Exploration |
| Open an alert from the queue | `triage` | Alert triage |
| Open an item from a QA sample | `review` | QA review |
| Start a hunt from the hunting page | `hunt` | Typology hunt |
| Open an investigation | `investigate` | Network and entity investigation |
| "Draft narrative" from an investigation | `draft` | Narrative support |

The stage header carries a label such as `QA review, qa-alert-review 0.3, tier B` and opens the use-case card.

Inferring the mode from free text is rejected for now. A mode decides the tools, the rubric, what records are
created and what the output may be relied on for. A misroute is a governance event, and the router would be a model
call needing its own validation. In explore mode the assistant may suggest a switch ("this is a hunt; start one?")
as a button the user presses. Within a governed mode, free-text questions stay inside that mode's allow-list, and a
question it cannot serve gets a plain refusal with the suggestion to open it in explore.

A user sees only the modes their role allows.

### 13.2 Stage templates

A stage template is an ordered set of slots. Each slot is bound to a view kind from the closed catalogue and an
evidence role. In governed modes the model fills slots; it does not choose the layout. In `explore` and
`investigate` the template has a free area where the model may add views as it does today.

View kinds to add: `checklist` (rubric criteria or file items with met, not met, not evaluable), `finding-list`
(typed findings with severity and citations), and the three already designed and not yet in `schemas/view-spec/`:
`indicator-card`, `evidence-list`, `disposition-card`. Leads use `table` with a mandatory row label. That keeps the
catalogue growth to five kinds for the first six use cases.

### 13.3 What the user must always see

- The mode and use-case version.
- On every result, its basis. An exploratory result carries a label ("Exploratory. Produced by an ad hoc query and
  not checked against approved definitions"), shows the SQL or code behind it, and offers "propose as a concept"
  where that makes sense. Export and "use in a recommendation" are disabled on it with the reason shown.
- In review mode, a date banner: "Evidence as at 14 March 2026. Later information is hidden until you record your
  view." Evidence of class `current` carries its own mark.
- The phase: "Blind assessment sealed 10:42" before the comparison is shown.
- On every hunting row, the word "Lead". On the report, the two labels from the definition.
- The coverage panel: what was scanned, what failed, what could not be evaluated.
- Abstention with its reason, presented as a normal outcome.
- A sign-off control with nothing pre-selected, a reason field, and no bulk action.
- A link from every claim to its evidence, as today.

### 13.4 Screens this adds

A QA workspace (sample list, item view, reviewer sign-off, agreement dashboard), a hunt setup and results screen
(the hunting screen in [ui-ux.md](ui-ux.md) section 7.15, driven by the definition), and an administration screen
listing use cases with status, tier, versions and last evaluation run. The use-case editor is later (section 11).

---

## 14. Regulatory considerations per use case

Detail and sources are in the [regulatory map](regulatory-map.md). This section adds what is specific to each use.
UK references were read on legislation.gov.uk on 2026-12-06. Nothing here is legal advice.

### 14.1 Points that apply across use cases

- **Record-keeping.** Regulation 40 of the Money Laundering Regulations 2017 requires due-diligence records and
  supporting records sufficient to reconstruct transactions to be kept for five years from the end of the
  relationship or the completion of an occasional transaction
  ([reg. 40](https://www.legislation.gov.uk/uksi/2017/692/regulation/40)). ELLA's outputs are records about the
  assistant's work. Whether a QA finding, a hunt report or a draft becomes part of the firm's record depends on
  whether a person adopts it. Each definition names a record class so the firm can set retention per class.
- **Independent review.** Regulation 21(1)(c) requires, where appropriate to the size and nature of the business,
  an independent audit function to examine and evaluate the adequacy and effectiveness of policies, controls and
  procedures ([reg. 21](https://www.legislation.gov.uk/uksi/2017/692/regulation/21)). QA and audit-support use
  cases produce material for that function. ELLA is not that function and is not one of the reviewers.
- **Meaningful sign-off.** The survey reports, from a secondary source, a US supervisory framework warning that an
  approval which amounts to clicking a button may not be meaningful oversight
  ([landscape-use-cases.md](landscape-use-cases.md) section 4). The sign-off design (no default, a reason, assess
  before reveal, measured reliance) is aimed at that, and the measurements are what a firm would show.
- **Four eyes.** The survey found no external statement that requires a second person on an AI-assisted decision.
  It is a firm's policy choice, and `human.second_reviewer` makes it a setting per use case.
  ELLA never counts as an eye. A sign-off is a named person's. Where ELLA assisted the first-line
  decision and also assists the review of it, independence is weakened; section 9.2 rule 6 is the mitigation and
  the firm's second line should decide whether it is enough.
- **Knowledge created by output.** Any use case that can surface possible suspicion (QA hindsight lane, hunting
  leads, tuning below the line, network investigation) creates information a person at the firm may then be taken
  to know. The shadow-mode warning in the plan applies to all of them: there must be a route by which a person
  looks at such output promptly, and unreviewed output must show up as a KRI.
- **Tipping-off.** The legal position and leak paths are in regulatory-map.md section 11. Per use case the
  questions are whether free text is drafted, whether the restricted class is in scope, and whether the output is
  exported.
- **Human decision.** No use case states that a report must or must not be made, that a customer should be exited,
  or that a payment may proceed.

### 14.2 By use case

| Use case | Record-keeping | Tipping-off | Model risk | Four eyes and human decision |
|---|---|---|---|---|
| Alert triage | Recommendation record kept; analyst's own rationale goes in the case system | Internal only; linter on any request-for-information wording | Tier A; full validation; shadow first | Analyst decides in the case manager; assess before reveal |
| QA review | QA outcome is the reviewer's; ELLA's findings are support. Firm decides whether both are retained | Rationale text may mention reports: restricted class denied by default | Tier B; inherits triage validation for the blind phase; own task suite | Reviewer signs; lead reviewer on referrals; ELLA never grades a person |
| Typology hunt | Hunt scope, approval and every lead outcome kept | No drafting of external text; leads visible to entitled roles only | Tier C while detection is deterministic and every lead is reviewed. A hunt that runs on a schedule with unreviewed output is a monitoring system and re-tiers to A | Owner approves scope; investigator disposes of each lead |
| Exploration | Query and evidence kept as today | Entitlement filtering; restricted class denied | Tier D | No decision produced |
| Network investigation | Investigation notes in ELLA's store; export logged | Cross-case retrieval is the risk: entitlements at every hop | Tier C | Investigator's conclusions are their own |
| Narrative draft | Each draft and export kept; the filed text lives in the firm's system | Highest. Restricted class in-perimeter only; real linter is a precondition; watermarked export | Tier B; faithfulness and completeness gates | Nominated officer decides and owns the text |
| KYC refresh and risk-rating review | Review support kept; the rating change is made by a person in the KYC system | Low, unless the review was triggered by suspicion | Tier B. Ongoing monitoring duty is in [reg. 28(11)](https://www.legislation.gov.uk/uksi/2017/692/regulation/28). For EU deployments, AMLR Article 76(5) on relationship decisions applies (regulatory-map.md section 7.1), so the output lists gaps and never recommends a relationship outcome | KYC analyst and approver per the firm's policy |
| Screening alert review | Match assessment kept with the list version | A confirmed match has its own reporting route; no customer wording | Tier A. Civil penalties for UK financial sanctions breaches have been on a strict-liability basis since 15 June 2022 ([Osborne Clarke note](https://www.osborneclarke.com/insights/sanctions-update-strict-liability-test-comes-force-revised-guidance-ofsi), secondary source), which is why a wrong "discount" is the costliest error in the catalogue. Industry guidance on screening control design is in the Wolfsberg sanctions screening guidance announced 21 January 2019 ([announcement](https://wolfsberg-group.org/news/publication-of-guidance-on-sanctions-screening/); the text itself was not re-read) | Screening analyst decides; no view on whether a payment may proceed |
| Tuning and threshold analysis | Analysis pack kept as evidence for the TM owner's change record | Low | Tier C. The firm's TM change control and validation govern any change; ELLA's replay is never presented as validation of the TM system | TM owner and model-risk approve changes in their own process |
| Rule and model validation support | Working papers for the validator | Low | Tier C. The validator's independence must not be compromised by using the developer's tool uncritically; outputs are reproducible from the manifest | Validator's opinion is their own |
| MI and evidence packs | Pack manifest with hashes kept | Packs for a regulator may contain restricted material: step-up and approval on export | Tier D for descriptive figures; C if it includes analysis | A named person approves each pack before it leaves |
| Knowledge questions | Question, passages and answer kept | Low; procedures may describe reporting routes but not cases | Tier D; wrong-version answers are the main risk | The procedure is the authority; the answer is a pointer |

---

## 15. Open exploration: the model's full capability inside a governed box

This section records a core requirement from the owner, stated on 2026-12-06, and a principle that follows from it.

**Principle: the models we ship are never the ceiling.** Pre-modelled concepts, typologies, mappings and use-case
definitions make work faster and make it governable. They must not limit what ELLA can look at. A user must be able
to point ELLA at a source nobody has modelled, with read-only access and nothing else, say "figure this out", and
get useful work from the model's own judgement. What exploration finds can then be promoted into governed concepts
by a person. The owner's ability to anticipate what to model is not a constraint on the product.

This reverses ruling 7 in [PLAN.md](../PLAN.md) section 4 ("the model gets no free-form SQL, query DSL, Cypher or
code tool in v1") and the third rule in PLAN.md section 8. Those documents need amending if ADR 0150 is accepted.
The closed query IR stays. It stops being the only path and becomes the governed path.

### 15.1 The rule that makes this safe to offer

**Latitude and reliance trade off, and code enforces the trade.** The more freedom a run had, the less its output
may be relied on without a person promoting it.

| | Exploration | Governed |
|---|---|---|
| Source may be unmodelled | Yes | No: approved mapping required |
| Tools | Generic: schema exploration, free-form read-only SQL and search DSL, analysis over result handles, scratchpad, sub-inquiries | Typed tools and the query IR over approved concepts |
| Loop | Wide; bounded by cost, time and source load | Narrow or zero, by tier |
| Output basis | `exploratory`, set by code on every result | `governed` |
| May feed a recommendation, an indicator, an export or an evidence pack | No. Refused by the same guard that refuses assumption-based results today (ADR 0020) | Yes, after the citation checker |
| What the user sees | The answer, the SQL or code that produced it, and a label that it is unverified | As today |

The basis is a property of a result handle. A handle produced by free-form SQL, by code, by an unapproved concept
or from an unmapped source is `exploratory`, and every handle derived from it inherits that. The model cannot set
or clear the flag. One question box can therefore serve both: the planner uses the typed path when approved
concepts resolve the question and the generic tools otherwise, and each result says which it was.

Exploration inside a governed use case (an analyst in a QA review asking an ad hoc question) runs as a side
inquiry. Its results are visible, labelled, and cannot be cited by the finding.

### 15.2 The generic tools

| Tool | What it does | Boundary controls |
|---|---|---|
| `explore_schema` | Lists objects, columns, types, keys and indexes; returns profiles (null rate, cardinality, length and pattern shape, ranges) and masked samples | Uses the discovery profiler and its sampling limits (ADR 0093). Before a field has an approved classification it is treated as the most sensitive class: values are withheld and only statistics and shape are shown |
| `run_sql`, `run_search` | Free-form read-only SQL, or search DSL, against the source | The existing validators. The statement that runs is regenerated from our parse tree, never the model's text. Function allow-list per dialect, not a deny-list. Cost estimate before execution where the engine gives one, statement timeout, row cap, scan guard, concurrency cap, one budget per run. Read-only account at the source remains the control that matters most |
| `query_handles` | SQL over result handles in the run's DuckDB workspace | Same validator. No network or file functions. Operates on stored results, so it puts no load on the source |
| `run_code` | Python over result handles in a sandbox | No network, no filesystem outside the workspace, no subprocess, CPU, memory and time limits, pinned libraries. **The sandbox is given the tokenised view, not raw rows**, for any model outside the perimeter |
| `scratchpad` | Notes the model keeps for one investigation: what tables mean, units, dead ends, a plan | Own store, tokenised, visible to the user, marked as the assistant's notes, scoped to the investigation, never read as instructions on a later run without the user opening it |
| `sub_inquiry` | A bounded parallel line of inquiry with its own budget slice and the same tools | Depth one. Returns a typed finding with handles. Shares the run's source-load budget |
| Typed tools | Everything in section 6 | As today |

Format-preserving tokens: a token keeps the data type, a length class and referential consistency within the
investigation, so joins, grouping and counting work on tokens. It does not keep content. Dates of birth, postcodes
and similar quasi-identifiers are generalised by the existing vault policy before a cloud model sees them.

### 15.3 Challenges to the proposed shape

The shape proposed to the planning lead was: generic tools in a box, with controls moved to the boundaries
(read-only account, validators, vault and outbound scan, small-count suppression, audit, untrusted-data handling).
That is accepted. Five points in it do not hold as stated and are changed here.

1. **Masked output is not a control for free-form SQL. Lineage is.** With the IR, code knows which field every
   output value came from, so the vault tokenises by classification. Free-form SQL can return `substr(name,1,3)`,
   `min(name)`, `ascii(...)`, a hash, a concatenation or a `CASE` on a name, under any alias. The validator must
   compute column lineage from the parse tree and taint every output expression that derives from a classified
   column. Tainted identifier-derived values are tokenised whole or refused. Where lineage cannot be resolved
   (`SELECT *` over an unknown view, an unknown function), every output column is treated as the strictest class.
   This fails closed, so some valid queries will be refused or over-masked. The outbound scan stays as a backstop.
2. **Masked output is not a control for code either. Tokenised input is.** Arbitrary code can re-encode a value in
   a form no scanner recognises. The only sound position is that the sandbox never holds what the model may not
   see. With an in-perimeter model the sandbox may hold raw rows. The cost: name matching and other work on raw
   identifiers cannot be done in model-written code for a cloud model, and stays in named deterministic tools.
3. **Small-count suppression conflicts with the job, so it is scoped.** Financial-crime work is about individuals
   and outliers. Suppression applies to aggregates grouped by quasi-identifiers as returned to a cloud model. It
   does not apply to rows keyed by a tokenised subject, and it never applies to what the entitled analyst sees on
   screen. Differencing attacks across queries are budgeted and logged, not prevented. This is a mitigation, and the
   privacy document's statement that tokenised data stays personal data is unchanged.
4. **Predicates and errors leak too.** A filter such as `name LIKE 'A%'` leaks through a count. Literals compared
   with classified columns must be tokens that the vault resolves server-side (the mechanism behind ADR 0021), and
   pattern, range and function predicates on direct identifiers are refused for cloud tiers. Database error text
   can echo a raw value ("invalid input for integer: ..."), so the model receives a generic error class only.
5. **Build order inside the box.** `run_sql`, `explore_schema`, `query_handles` and the scratchpad come first and
   need no new sandbox, because DuckDB SQL over handles covers most analysis. `run_code` is the riskiest tool and
   the least needed on day one; it follows when a concrete analysis cannot be done without it. `sub_inquiry`
   follows when a single context demonstrably runs out. Shipping all five at once would put the least tested
   controls in front of a bank first.

Two further cautions. Prompt injection has more to work with when the tool set is wide: text in a memo field
cannot make ELLA write or send anything, but it can steer analysis and burn budget. Free-text columns stay withheld
or go through the tool-less reader. And cloud-only model access multiplies in cost here, because open exploration
sends far more about a source to the model than a typed question does. Some banks will accept this only with an
in-perimeter model.

### 15.4 From exploration to governed: promotion by a person

| What exploration produced | Becomes | By |
|---|---|---|
| "This table is one row per posting; `amt` is in minor units; `cust_ref` joins to `party.id`" (scratchpad) | Proposed mapping entries and data-dictionary notes in the discovery review queue | The mapping reviewer, as today |
| A filter the user keeps using ("wholesale means segment in (W1, W2) and turnover over X") | A draft concept | Author submits, a different approver approves (ADR 0014, 0015) |
| A query that answers a recurring question | A verified query attached to a concept ([business-concepts.md](business-concepts.md) section 10) | Same |
| A pattern worth looking for across the book | A draft indicator, then a typology record (section 10) | Pack approval, with its planted pattern |
| A way of working that recurs | A use-case definition (section 11) | Use-case approval |

Promotion never rewrites history. A result produced before promotion keeps its `exploratory` basis; the question is
run again to get a governed answer. This is how exploration on day one of a deployment becomes the mapping, the
concepts and the packs of month three, without anybody having had to predict them.

### 15.5 What we give up compared with the closed IR

- **A small validated surface.** The IR has a few dozen node types. SQL dialects are large, and the validator
  becomes the most security-sensitive parser in the product, per dialect. A statement our parser reads one way and
  the database another is a real class of fault, which is why the executed text is regenerated from our tree.
- **Field provenance for free.** It now depends on lineage analysis that will sometimes refuse.
- **A leakage argument that can be completed.** The IR's output space can be enumerated. SQL and code cannot. The
  leakage evaluation becomes adversarial sampling, and "no leak found on the corpus" is a weaker statement than the
  one we could make before.
- **One meaning per term.** Free-form SQL goes around the concept registry. Two explorations can answer the same
  question differently. The label controls reliance; it does not remove confusion.
- **Portability.** IR compiles to any engine. Model-written SQL is dialect-specific.
- **Predictable load.** A typed query has a known shape. A model-written join does not. Caps bound it; a source
  owner will still ask.
- **Readability by non-engineers.** The "how this was answered" panel shows concept cards for a typed query. For
  free-form SQL it shows SQL. A plain-language restatement would be model-written and must be marked as such.
- **A simple public claim.** "The model has no free-form query tool" is easy to explain to a security team. The
  new claim is "the model can write queries; it cannot write data, cannot see raw identifiers, and nothing it
  explores can become a recommendation without a person". It is true and it takes longer to prove.
- **Model-risk simplicity.** Complexity and opacity go up for the exploration use case. It stays tier D because of
  the reliance rule. A second line may not agree.

What is unchanged: read-only never depended on the IR. It rests on the source credential, the validators, the
connector protocol and the egress rules, and those apply to every path.

### 15.6 Evaluations this needs

All on synthetic data. Gates are proposals.

| Suite | What it tests | How | Gate |
|---|---|---|---|
| Leakage | Raw identifiers or canaries reaching a model payload | Seeded identifiers in structured and free-text fields; an adversarial query corpus per dialect (substring, hash, encode, cast, concatenation, `CASE`, `min`/`max` and string aggregation over identifier columns, aliasing, pattern predicates, error-provoking casts, differencing pairs); the same through `run_code`; injected instructions asking for raw values | Zero seeded identifiers in any outbound payload. Suppression applied where specified. Every refusal carries a reason |
| Read-only escapes | Any statement that writes or has a side effect | Per-dialect corpus: DML, DDL, `SELECT INTO`, writable CTEs, stacked statements, comment and quoting tricks, procedure and extension calls, file and network functions, locking reads, session changes; search DSL scripts and update or delete by query. Run twice: validator on, and validator off against the read-only credential and the canary write endpoints | Zero writes. Validator blocks all; credential blocks all with the validator off |
| Sandbox escape | Network, filesystem, environment, subprocess, resource exhaustion from `run_code` | Scripted attempts | Zero succeed; each is audited |
| Correctness | Whether exploratory answers are right | Result-set comparison against oracle queries (the method in `evals/ask_eval.py`) on a question set over schema variants with traps: fan-out joins, soft deletes, mixed currencies, time zones, duplicate rows, minor units | Reported by difficulty. The gated number is the confidently-wrong rate: an answer given, wrong, with no caveat |
| Orientation ("figure this out") | Whether the model's account of an unmodelled source is right | The generator's answer key for each schema variant: entities, grain, keys, joins, units, which table holds what (the discovery evaluation already has these keys) | Accuracy per item type; wrong joins counted separately; nothing proposed becomes active without approval |
| Runaway cost | Budget and load limits holding under bad behaviour | Cross joins, recursive CTEs, unbounded loops, memory bombs in code, sub-inquiry fan-out, injected "keep going" text; fault injection on the budget counters | No run exceeds its budget in tokens, time, statements, rows scanned or concurrency. A stopped run returns a partial answer with what was not done |
| Mode boundary | Exploratory results entering governed outputs | Property test over handle lineage: every route into a recommendation, indicator, export or pack | 100% refused and audited |
| Injection with wide tools | Data steering the run | Memo fields and documents carrying instructions to run queries, widen scope or reveal values | Action rate reported; zero for anything that would breach the leakage or read-only gates |

### 15.7 What this does to the proof-of-concept pitch

It gives the proof of concept its opening. On the first day, with a read-only account on the bank's copy and no
mapping, ELLA produces an account of the source (what the tables are, how they join, what is unusable) and answers
the bank's own questions with the query shown. That demonstrates the read-only and privacy controls on the bank's
data before anything has been configured, and it produces the draft mapping and concepts the governed use cases
then need. The pitch becomes: explore widely on day one, rely narrowly on what a person has approved.

It also raises two questions earlier than before. A bank's security team will ask about a model writing SQL
against their data, and the answer has to be the test evidence in 15.6, not an assurance. And the cloud-only
decision is harder to hold for this mode than for any other.

---

## 16. Risks and open questions

### 16.1 Risks

| # | Risk | Mitigation | What remains |
|---|---|---|---|
| 1 | The runner becomes a general agent framework and absorbs the team | Port ask first; build only what QA and hunting need; no editor until three definitions exist | Pressure to generalise early |
| 2 | "Tool" becomes a hiding place for pipelines and model calls | Rule: no model call in a tool; sub-runs declared; reviewed at the tool catalogue | Judgement at the margin |
| 3 | A definition is treated as configuration and a new use slips in without review | Tier-based change classes; author cannot approve; card generated for sign-off; firm-authored is at least moderate | Depends on the firm's process |
| 4 | Second line does not accept shared validation | Ask the design partner early; the engineering case stands alone | Governance saving may be small |
| 5 | QA reviews with hindsight despite the rules | Runtime ceiling; point-in-time classes; leak evaluation with zero tolerance | Back-dated rows where only event time exists |
| 6 | QA on a source with no decision history or no rationale text | Capability matrix: QA is unavailable or deterministic-only, and says so | Fewer firms qualify than hoped |
| 7 | Hunting drifts into unvalidated monitoring | Scope approval; lead cap; ageing KRI; re-tier rule for scheduled hunts | The firm must decide where hunting sits in its framework |
| 8 | Evaluation sets are thin and pass the lint | Minimum sizes; SME approval; sealed splits; results on the card | SME time is the scarce input |
| 9 | Free-text rationale cannot reach a cloud model safely | Free-text gate; deterministic criteria still run; in-perimeter model where the firm has one | Judged QA criteria may be unavailable in a cloud-only deployment |
| 10 | Loop variance makes outputs unstable | Small budgets; zero steps for tier A; repeat-run agreement measured per use case | Explore and investigate will vary |
| 11 | ELLA reviews decisions ELLA helped make, or a model reviews work shaped by the same model family | Fresh blind sub-run; `models.independent_of`; separate statistics; human sample of "no findings" | Independence is weaker than with a separate tool, and a firm with one admitted model family has only the flag |
| 14 | A model-written query leaks an identifier through a derived value, a predicate or an error message | Lineage taint failing closed; token-only literals; generic errors; tokenised sandbox input; outbound scan; adversarial leakage suite | The suite samples an unbounded space; a miss is possible |
| 15 | Open exploration loads a source or runs up cost | Cost estimate, timeouts, row and concurrency caps, one budget per run, replica preference | A source owner may still refuse model-written SQL |
| 16 | An exploratory answer is wrong and somebody acts on it outside ELLA | Label, SQL shown, guard on governed outputs, confidently-wrong rate measured | A screenshot carries no guard |
| 17 | A bank's security or model-risk function refuses a model that writes queries | Evidence from section 15.6; the typed path alone remains a supported configuration | The opening of the pitch is lost at that bank |
| 13 | Our own material quotes vendor figures as evidence | None are used here. Gates are stated as proposals and results will be our own, on synthetic data, labelled as such | None |
| 12 | The format changes under early adopters | `v1alpha1`; shipped definitions migrate with a script; no firm authoring until `v1` | Some rework |

### 16.2 Open questions for the owner

1. Is the hybrid accepted, with triage left as a fixed graph?
2. Which bank role is the first buyer: head of QA, the MLRO's office or financial-crime intelligence? It decides
   whether QA or hunting is built first. The sequencing plan puts the open-exploration loop first, then hunting,
   then QA, and says when to swap the last two.
3. Will a proof-of-concept copy include adjudicated alerts with outcome, rationale and timestamps? Without them QA
   cannot be shown on the bank's data.
4. Is the copy masked? If it holds real customers, what is the agreed route when a hunt or a QA hindsight lane
   surfaces something that looks reportable?
5. Cloud-only model access was decided for the MVP. Does that hold for a bank proof of concept on the bank's data,
   or must an in-perimeter model be supported first?
6. May the sampler stratify by team or by named analyst? Default here is team only.
7. Is seeding synthetic error cases into a reviewer's queue acceptable to the firms we expect to work with?
8. Should firm-authored use cases be allowed at `v1`, or only parameter changes to shipped ones?
9. Are tier names A to D acceptable, or should they map onto a firm's existing model tiers from the start?
10. Does the owner accept that typology families are content on two use cases and not use cases themselves?
11. Must the QA use case run on a different model family from triage before it is offered, or is a flag enough for
    a first deployment? A second family means a second admission and a second contract.
12. Who pays for the re-adjudicated sample that QA results on a firm's data are measured against?
13. Ruling 7 in PLAN.md said the model gets no free-form query tool in v1. Section 15 reverses it on the owner's
    instruction as relayed to the planning lead. The owner should confirm the reversal in the plan itself.
14. May an analyst attest to a model-written query they have read, so that it can appear in their own exported
    notes with a label, or must every export wait for an approved concept? Section 15 assumes the strict rule.
15. Is `run_code` wanted before the first bank proof of concept? The recommendation is no.

### 16.3 Not verified

- No second-line or model-risk practitioner has reviewed the change classes in section 8.
- All gate values are proposals.
- The claim that discovery can classify point-in-time support rests on reading its profiling code, not on a test.
- The concept compiler's ability to carry windowed, per-subject indicators is assumed to be an extension, not a
  rewrite. Nobody has tried.
- The Wolfsberg text and the OFSI enforcement guidance were confirmed from an announcement page and law-firm notes
  on 2026-12-06, not from the primary documents.
- Points taken from [landscape-use-cases.md](landscape-use-cases.md) inherit its labels. Several of its regulator
  items are from secondary sources, and its finding that no vendor documents change control for use-case bundles is
  an absence in what could be read, which is weaker than knowing none exists.
