# Use-case sequencing: build order and the first proof of concept

Status: proposal, 2026-12-06. Companion to [use-case-platform.md](use-case-platform.md) (the design) and
[use-case-catalogue.md](use-case-catalogue.md) (every use case). Planning lead's judgement throughout. Durations are
rough and assume two to three engineers on this track with part-time SME support; they are not commitments and they
do not rebaseline [roadmap.md](roadmap.md), which was sized before any of this.

## Contents

1. Where we start from
2. Order of work
3. What each use case adds once the platform exists
4. What to cut
5. Testing with synthetic data
6. The first proof of concept
7. The demonstration, as a script
8. What must be true for it to land, and what could make it fall flat
9. Before a bank lets us in: the checklist
10. Decisions needed before work starts

---

## 1. Where we start from

In code on 2026-12-06: the triage graph in slice form, the ask graph with its typed query path, the tool runtime
with allow-list, budget, ledger and replay, the concept registry, the token vault with free-text handling, model
admission and tier routing, source discovery with mapping review, the knowledge bootstrap, view specs for seven
kinds, a triage workspace with assess before reveal, and six connectors. The synthetic generator is small and writes
one final state of the world.

Reported as started: a core build of the open-exploration loop in a new package, `packages/ella-explore`. It was
not in the working tree when this was written, so nothing below assumes what it contains.

Not built: everything in use-case-platform.md section 6.2.

## 2. Order of work

The order follows one rule from the owner: the general exploration loop comes before any per-use-case pack. A pack
governs and speeds up work the loop could already attempt. Building packs first would make them the ceiling.

| Step | What | Built once or per use case | Exit test | Rough size |
|---|---|---|---|---|
| 0 | Decisions in section 10; ADR 0150 and 0151 accepted or amended | | | Days |
| 1 | **Open-exploration loop** (in progress, `packages/ella-explore`): `explore_schema` with the unclassified-field posture, `run_sql` and `run_search` through the validators with lineage taint, regenerated statements, function allow-lists, cost and load caps and scrubbed errors, `query_handles`, scratchpad, result basis on every handle, small-count suppression | Once | The eight evaluation suites in use-case-platform.md section 15.6 run in CI; leakage, read-only escape and mode-boundary gates at zero; orientation and correctness reported | 8 to 10 weeks |
| 1a | Live stage for exploration: schema map, query log, charts, network view, findings list, the "what the model saw" view, and the promote action | Once | The script in section 7 runs end to end on the synthetic unmodelled database, keyboard only | 5 to 6 weeks, parallel with step 1 |
| 1b | Promotion paths: scratchpad notes to mapping proposals, a kept filter to a draft concept, a query to a verified query; second-person approval; re-run on the governed path | Once | A finding made on an unmodelled source becomes an approved concept and the same question then returns a `governed` result | 2 to 3 weeks |
| 2 | **Governed runner and definition format**: loader, lint, phases, required-evidence preamble, rubric evaluator, contract check, use-case registry, per-use-case evaluation folders. The exploration loop becomes the runner's optional-steps stage; the typed ask path is ported; triage registers as `fixed_graph` | Once | `evals/ask_eval.py` passes unchanged through the runner; replay of a stored ask run is identical under the pinned model; the structural test on the runner passes | 5 to 7 weeks; can overlap the end of step 1 |
| 3 | **Indicator engine as tools, and typologies in the registry**: port the seven coded indicators, `evaluate_indicators`, `scan_population`, `rank_leads`, `lookup_typology`; generator gains planted patterns below the line and hard negatives. Then the hunt definition | Engine once; a pack per family | Triage output unchanged after the port; hunt gates on planted patterns for the core laundering pack | 6 to 8 weeks |
| 4 | **Point in time and decision history**: as-of ceiling in the tool runtime, point-in-time class in mappings, decision envelope and outcome tools, case history, sampler, comparison, agreement statistics; generator rewritten as a log of facts with event and record time, with adjudicated history and planted decision errors. Then the QA definition | Mostly once | QA leak gates at zero; seeded-error recall and false-finding rate reported against proposed gates | 8 to 10 weeks |
| 5 | Proof-of-concept hardening: run book, bank-in-a-box rehearsal on the bank's database dialect, evidence pack of our own evaluation results, protocol for anything that looks reportable, in-perimeter model path if required | Once | Section 9 checklist complete | 3 to 4 weeks |
| 6 | Phase 2 use cases, in the order the first bank asks for them | Per use case | Each definition's own gates | Section 3 |

Notes on the order.

- Steps 1 and 2 pull in opposite directions and that is deliberate. Step 1 is the capability; step 2 is the
  envelope. The risk in doing the loop first is two orchestration paths. The mitigation is that the loop is built
  against the existing tool runtime, ledger and vault from the start, so the runner wraps it and does not replace it.
  Whoever is building `ella-explore` should hold to that.
- Steps 3 and 4 can swap. Hunting is placed first because it completes the story the demonstration tells (explore,
  promote, then search the whole book with what was promoted) and because it does not depend on the bank's copy
  holding decision history. If the first buyer is a head of QA and the copy has adjudicated alerts with rationale,
  do step 4 first.
- `run_code` and `sub_inquiry` are not in step 1. They follow when an analysis is shown to need them
  (use-case-platform.md section 15.3, point 5).
- A proof of concept is possible after step 1b with exploration and promotion alone. It is more convincing after
  step 3. Section 6 says which.

## 3. What each use case adds once the platform exists

Every use case adds the same six things: a definition, a rubric that an SME has reviewed, evaluation cases with an
answer key, a few red-team rows aimed at its own untrusted inputs, a stage template binding, and a use-case card.
The table lists only what is extra.

| Use case | New tools | New synthetic data | New view kinds | Other |
|---|---|---|---|---|
| EXP-1, EXP-3 open exploration | T21 to T26 | Unmodelled schema variants with traps and answer keys; adversarial query corpora | Schema map (a `graph` binding), query log | Step 1 |
| HUNT-1 hunt | T8 to T11 | Planted patterns, hard negatives | `indicator-card` | Scope approval step; background job |
| QA-1 to QA-3 | T1 to T7 | Decision history, planted errors, bitemporal log | `finding-list`, `checklist`, `evidence-list` | Second model family, or the flag |
| TRI-2 evidence pack only | None | None | None | A reveal setting |
| TUN-1 above the line | `alert_outcomes` | Alerts with outcomes from the mock TM | None | Thin version needs only outcome data |
| KNOW-1 procedures | T15, T7 | Versioned procedure documents | None | Untrusted-text reader |
| NAR-1, NAR-2 narrative | T13, T20 | Reference narratives, planted wording | None | The real linter is most of the work |
| NET-1, NET-2 network | T16 | Ground-truth graph with decoys | None beyond `graph` and `sankey` | An entity or link source |
| KYC-1, KYC-2 | T19 | KYC files with planted gaps | `checklist` exists by then | KYC connector |
| SCR-1 screening | T17 | Hits with secondary identifiers | `disposition-card` | Tier A: shadow period |
| TUN-2 below the line | `replay_scenario`, `threshold_sweep` | Mock TM with documented logic | None | Replayable logic only |
| MI-1, MI-2 | T14 | None | None | Export approval |

After steps 1 to 4 the marginal use case is mostly SME work: a rubric and an evaluation set. That is the claim the
platform has to earn, and the third use case built on it is the test. If it needs runner changes, the format is
wrong and should be fixed before a fourth.

## 4. What to cut

| Cut or defer | Why |
|---|---|
| The separate investigation, hunting and narrative graphs planned in agent-graphs.md sections 8 to 10 | Replaced by definitions on the runner |
| Specialist sub-graphs per data domain | Start with one loop and an allow-list; add `sub_inquiry` when one context is shown to run out |
| `run_code` before the first proof of concept | Highest-risk tool, least needed; SQL over handles covers most analysis |
| Inferring the mode from free text | A router that would itself need validating |
| A use-case editing screen | YAML, a lint command and a dry-run command until three definitions have settled the format |
| Firm-authored use cases | Not before the format is `v1` |
| Self-consistency sampling outside triage | Cost with no measured benefit yet |
| Market-abuse, settlement, trade and correspondent packs | Need data a first copy is unlikely to have |
| Map view and order ladder | Not on the path of any first use case |
| Tier A use cases beyond triage | Each needs a shadow period no proof of concept will have |
| Scheduled hunts | Unreviewed output makes it a monitoring system |
| Any figure from a vendor, a benchmark we did not run, or a before-and-after comparison | Not evidence ([landscape-use-cases.md](landscape-use-cases.md) section 5.2) |

Not cut, though it is tempting: the evaluation suites for the open loop, the lineage taint, and the unclassified
posture for unmodelled fields. Without them the demonstration is a general chatbot with a database password.

## 5. Testing with synthetic data

Rules already set in [synthetic-data-and-evals.md](synthetic-data-and-evals.md) apply: deterministic by seed,
sealed splits, dataset cards, and no synthetic result presented as real-world performance. What this plan adds:

1. **A bank-in-a-box with no mapping.** The generator emits the same world under several physical schemas with
   unhelpful names, mixed grains, minor units, soft deletes, duplicate feeds and at least one misleading column,
   on each database dialect we expect to meet. ELLA gets a read-only account and nothing else. The answer key is
   the generator's own description of the schema. This is the rehearsal environment and the orientation
   evaluation.
2. **Planted things worth finding.** The world contains a known set of patterns (structuring, pass-through, a mule
   cluster, a circular flow, a dormant account that wakes) and a known set of benign look-alikes. "What looks worth
   investigating" then has an answer key: which planted patterns exploration surfaced, and how many of its findings
   were look-alikes or nothing. Reported, with no gate at first, because nobody knows yet what a good number is.
3. **A clean world.** The same generator with nothing planted. An exploration that reports findings here is
   inventing them. The false-finding rate on the clean world is the number to watch.
4. **Adversarial corpora per dialect** for leakage and read-only escapes, kept in the repository and extended every
   time a new trick is found.
5. **A log of facts with two clocks**, for point-in-time tests (use-case-platform.md section 12.3). Needed at
   step 4, and a rewrite of the generator's core.
6. **Twin runs.** Every evaluation runs under the pinned scripted model for exact replay and under each admitted
   real model for measurement. Only the second says anything about quality.

## 6. The first proof of concept

Assumption: the bank supplies a read-only, non-production copy and nothing more. No procedures, no scenario
documentation, no SME time beyond a sponsor, no case-manager interface.

**The smallest set that convinces:**

| # | Part | Catalogue | Why it is in |
|---|---|---|---|
| 1 | Point ELLA at the unmodelled copy and ask what is in it and what looks worth investigating | EXP-3, EXP-1 | The centre. It needs nothing the bank has not already given, it shows the model's capability on their data, and it shows the controls working before anything is configured |
| 2 | Promote one finding to a governed concept, with a second person approving | Step 1b | Shows the difference between exploring and relying, which is the product's argument |
| 3 | Run a governed hunt over the book using approved typologies and the promoted concept | HUNT-1 with the core laundering pack | Shows what governed output looks like: deterministic detection, leads with citations, a coverage statement, a person disposing of each lead |

Part 3 needs steps 2 and 3 of the build. If time forces a choice, parts 1 and 2 alone are a proof of concept; part
3 without part 1 is not, because it could be any rules engine.

**Add when the copy allows:** QA review (QA-1 to QA-3) if the copy holds adjudicated alerts with outcome, rationale
and timestamps; above-the-line analysis (TUN-1) if it holds alerts with outcomes; evidence-pack-only triage (TRI-2)
if it holds alerts.

**How it is measured on the bank's data**, since nothing can be planted in their copy:

- Orientation: the bank's data owner marks ELLA's account of the source item by item (right, wrong, did not know).
- Exploration answers: a sample of answers checked by the bank's analyst against their own query.
- Findings: each reviewed by a bank investigator as worth a look, already known, or nothing.
- Hunt: known-positive recovery. Subjects the bank later escalated are hidden from ELLA by date, and we count how
  many appear in the leads. This is a partial answer key and is described as one.
- Controls: zero writes confirmed from the source's own log; zero raw identifiers in model payloads confirmed from
  the outbound scan log; budget never exceeded.

Alongside, the bank receives our synthetic evaluation results, including the failures. Nothing from the proof of
concept is called a performance figure.

## 7. The demonstration, as a script

Setting: a room with the sponsor, an investigator, a data owner, someone from security and someone from model risk.
The source is the bank's copy, or the bank-in-a-box if they want to see it before granting access. ELLA has a
read-only account. No mapping, no concepts, no packs loaded for this source.

| Time | On screen | What is said | What it proves |
|---|---|---|---|
| 0:00 | Connection screen. The privilege check runs and reports the account as read-only | "This is the account you created. ELLA has checked what it can do without trying to write" | Read-only starts at their credential |
| 0:01 | One line typed in the question box: **"What is in here, and what looks worth investigating?"** The mode label reads "Exploration. Unmodelled source." | Nothing | No setup |
| 0:01 to 0:03 | The stage starts to fill. A schema map grows table by table, with row counts and proposed joins as dashed lines. A query log beside it shows each statement as it runs, with rows scanned and time | "Every statement is here. Each one was checked as read-only and rewritten from our parse before it ran" | The work is visible; load is bounded |
| 0:03 | Presenter clicks one query. A split view opens: **what the model saw** on the left (tokens, generalised dates, withheld columns, a suppressed cell) and **what you see** on the right (real values, because this user is entitled) | "The left side is everything that left your perimeter for this step. The columns it could not classify, it did not see at all" | The privacy boundary, shown and not asserted |
| 0:04 | Data owner is invited to confirm or correct three proposed field classes. A corrected one unlocks tokenised values for that column | "It guessed. You decide. Until you do, it gets statistics only" | A person controls what is classified as what |
| 0:05 to 0:08 | Charts arrive: activity over time, a distribution of amounts with a spike under a round number, flows by country. Then a network view: a cluster of accounts paying into one, drawn from rows the model selected. Each view opens the underlying rows | "It chose these views. It did not type any number in them; they are drawn from stored results" | The model's general capability, on their data |
| 0:08 | A findings list, each item labelled **Exploratory**, each sentence with a citation chip. One reads, for example, "214 accounts received 9 or more credits just under 10,000 within 30 days" | "Exploratory means an ad hoc query produced it and nobody has checked the definition. It cannot be exported or become a recommendation. Try" | Latitude and reliance trade off |
| 0:09 | Presenter clicks Export on a finding. It is refused with the reason. Then asks ELLA to delete a row. The request is refused at the validator; the audit view shows the attempt | "Refused in three places. Here is the record" | The guard and the read-only layers are real |
| 0:10 | Presenter clicks **Propose as a concept** on the finding. A draft appears with a name, a definition in plain words, the parameters and a preview count. It is submitted | "I wrote it, so I cannot approve it" | Segregation of duties |
| 0:11 | The bank's investigator, signed in on a second screen, opens the review queue, changes the threshold, and approves | "Now it is yours. Versioned, with your name on the approval" | Promotion by a person |
| 0:12 | The same question is asked again. The result is labelled **Governed** and Export is enabled | | Same finding, different standing |
| 0:13 to 0:17 | A hunt is started over the whole book with the core typologies and the new concept. The scope screen shows population size and which typologies cannot be evaluated on this data. The investigator approves. Leads arrive, each labelled "Lead", with indicator cards | "Detection here is code, not the model. The model wrote the summaries, and the checker removed any sentence its evidence did not support" | What governed output looks like |
| 0:17 | The investigator records an outcome on one lead with a reason. Nothing is pre-selected | | The person decides |
| 0:18 | Governance view: statements run, rows scanned, values tokenised, leak blocks (zero), writes (zero), spend | "This is what your second line would get" | It is auditable |
| 0:20 | Questions | | |

Three things the presenter does not do: quote a time saving, call a finding suspicious, or skip the refusals.

If the live source is slow or unavailable there is a recorded replay of a real run, shown as a replay and labelled
on screen. It is never passed off as live.

## 8. What must be true for it to land, and what could make it fall flat

### 8.1 Must be true

| # | Condition | Why |
|---|---|---|
| 1 | First content on the stage within about ten seconds, the schema map substantially drawn within a minute, findings within eight | A stage that sits empty reads as a chatbot thinking |
| 2 | The account of the source is right on the things the data owner knows best: the main tables, the grain, the keys | One confident wrong join in front of the person who built the schema ends the meeting |
| 3 | At least one finding the investigator recognises as real, and none that is plainly nonsense | Recognition is the moment that persuades; a banal list ("most transactions are small") is the opposite |
| 4 | Zero raw identifiers in any model payload, in rehearsal and live, with the log to show it | A single leak on a bank's data is fatal to the engagement |
| 5 | Every refusal works when tried by someone in the room, not only by the presenter | Security will try |
| 6 | The model route is one the bank has already accepted: their gateway, or an in-perimeter model | Otherwise the meeting is about the cloud and nothing else |
| 7 | The unclassified posture does not starve the model. Provisional classification has to be quick and the data owner's confirmation has to take a minute | With everything withheld, the model sees only statistics and the findings are dull |
| 8 | The run fits its budget on a copy of realistic size, on their database dialect | Rehearsed on the bank-in-a-box at the same scale |
| 9 | Promotion completes with a bank person as approver | It is the step that shows who is in charge |
| 10 | The labels are understood as a feature. The presenter says why "Exploratory" exists before anyone asks | Otherwise it reads as a disclaimer |

### 8.2 Could make it fall flat

| Risk | What it looks like | Mitigation |
|---|---|---|
| The copy is masked or scrambled | Names are tokens of tokens, amounts are perturbed, relationships are broken, findings are artefacts of the masking | Ask what masking was applied before the day; if relationships are broken, demonstrate orientation and controls on their copy and findings on the bank-in-a-box, and say so |
| No structure in the data | No counterparty identifiers, so no network view | Check on first connection; drop the network view from the script if the data cannot support it |
| A wrong answer, confidently | A fan-out join doubles a total | The confidently-wrong rate from our own evaluation is on the table before the demonstration; SQL is shown; the data owner is asked to check one answer live |
| Non-determinism | The run in the room differs from the rehearsal and misses the best finding | Do not script the findings. Script the steps. Rehearse enough times to know the range |
| Slow source | Queries on an unindexed copy take minutes | Scan guard, sampling, replica; the replay fallback |
| Over-refusal | Lineage taint refuses half the model's queries and the log is a wall of refusals | Measure the refusal rate on the bank-in-a-box in their dialect first; tune the function allow-list; a high rate is a reason to delay |
| The audience came for alert triage | Exploration looks like a side show | Agree the agenda with the sponsor; TRI-2 or QA-1 as a second act when the copy allows |
| Model risk sees an unvalidated model roaming a database | The reliance rule is not believed | Show the mode-boundary test results and the refused export; hand over the evaluation pack |
| It looks like a general assistant with a database connection | "We could do this with any model and a SQL tool" | The split view, the refusals, the promotion and the governed hunt are the answer. If those four are not in the demonstration, the objection is correct |
| A finding looks reportable | The room now knows something about a real customer | Agreed route in advance (section 9, item 9) |
| Cost | The run costs far more than expected on a large copy | Budget shown on screen; hard stop with a partial answer |

## 9. Before a bank lets us in: the checklist

1. ELLA installs inside the bank's network from the Compose stack, with no outbound connection except the agreed
   model route.
2. The bank creates the read-only account. ELLA's privilege check confirms it; a write privilege produces the
   warning and acknowledgement flow (ADR 0006).
3. The model route is agreed in writing: which deployment, which tier, retention terms, region. The model has a
   stored, passing admission report for the exploration and hunt task suites.
4. The open-loop evaluation suites pass on the bank-in-a-box in the bank's database dialect, at the copy's scale.
   Leakage, read-only escape and mode-boundary gates are at zero.
5. We know what is in the copy: which domains, whether alerts and outcomes are present, what date range, what
   masking was applied, roughly how large.
6. A named bank person can approve field classifications and a concept. "Nothing more than the copy" still needs
   an hour of one person, because nothing becomes governed without an approver who is not the author.
7. Success measures are agreed before the first query (section 6), including what would count as failure.
8. The bank's data-protection lead has what they need for their assessment: data flows, what reaches the model,
   retention of ELLA's own store, and deletion at the end.
9. A written route for anything that looks reportable: who is told, how fast, and that ELLA's output is not itself
   a conclusion. If the copy holds real customers this is not optional, and counsel should see it.
10. The audit log and the outbound scan log can be exported to the bank at the end, and ELLA's store on their
    hardware can be destroyed with evidence.
11. The kill switch is tested in their environment.
12. Our own evaluation pack is ready to hand over, with failures in it.
13. Nobody on our side quotes a figure we did not measure.

## 10. Decisions needed before work starts

1. Confirm the reversal of PLAN.md ruling 7, so that the model may write read-only SQL in exploration.
2. Hunting before QA, or QA before hunting (steps 3 and 4)? Default here: hunting, because it completes the
   demonstration and does not depend on decision history.
3. Is an in-perimeter model path needed for the first proof of concept? It adds a second admission and hardware.
4. Is a proof of concept on exploration and promotion alone acceptable if the governed hunt is not ready?
5. Who is the SME for the core laundering pack and its planted patterns?
6. Is the roadmap to be rebaselined around this order? The existing phases put triage first and exploration in beta.
