# Proof of concept: a database nobody has modelled

Two acts on one screen. First, ELLA is pointed at a database it knows nothing about and asked what is
in there and what looks worth investigating; a finding becomes a concept, a second person approves it,
and a hunt runs it over everyone. Second, it reviews alerts that people have already decided and says
where the evidence does not support the decision.

All data is synthetic. Nothing here decides anything.

## The database

`ella_explore.demo` builds it on first start under `$ELLA_DATA_DIR/explore-demo`: the synthetic world
with unhelpful table and column names (`payment_tx`, `dim_account`, `c_dc_ind`), a log of 23 decided
alerts (`adj_log`) and a three-line screening list (`scr_list`). Four of the decisions are wrong on
purpose. `key.json` beside it records which. The API and the model never read it.

## Run it

You need a token for yourself and one for a second person, both made in your own shell.

    export ELLA_DEV_TOKEN=$(openssl rand -hex 24)
    export ELLA_DEV_APPROVER_TOKEN=$(openssl rand -hex 24)
    scripts/demo.sh

Vite allows one development server per checkout, so stop any other `npm run dev` here first.

Open the address it prints, sign in with the first token and choose **New source** (or press `g` then
`n` when no text box has focus).

By default the run is played by a **scripted stand-in**, and the screen says so. It is a fixed list of
tool calls, for rehearsal and for showing the controls. It says nothing about what a model would find.

### With a real model (development only)

The adapter in `ella_explore/dev` drives the `claude` command line on a developer's own sign-in. It
strips API key variables from the child process, and it is for local testing with synthetic data only.

    export ELLA_EXPLORE_MODEL=claude-cli ELLA_DEV_CLAUDE_CLI=1 ELLA_EXPLORE_CLI_MODEL=sonnet
    scripts/demo.sh

Without a browser, `curl` shows the same stream:

    curl -N -H "Authorization: Bearer $ELLA_DEV_TOKEN" -H 'Accept: text/event-stream' \
         -H 'Content-Type: application/json' \
         -d '{"source":"bank","use_case":"explore"}' localhost:8000/explore/runs

## The script

### Act one, about five minutes

1. Show the source line: read-only, not modelled, five tables.
2. Press **Start** with the question left as it is. Talk over the screen as it fills: the schema map,
   the plan, each query with its row count, and the **Refused** entries, which are the controls working.
3. Open **What the model saw**. Left is exactly what was sent: tokens and aggregates. Right is the
   result held for you.
4. Read a finding. It is marked **Exploratory**, cites its queries and carries caveats. Where code
   could not match a figure to the cited results, it says so.
5. **Promote to a concept** on the cash finding. Read the definition aloud: it is a rule a person can
   check, not a paragraph. If it says no filter can be held, try the next cash finding.
6. Press **Run hunt** before anyone has approved it. It is refused.
7. **Send for approval**, then press **Approve** yourself. Refused: the author cannot approve.
8. In a private window, sign in with the second token, open **New source** and approve.
9. Back in the first window, reload, set **Rank by** `src_ref` and **At least** 5, and **Run hunt**.
   Eight of thirty accounts come back, ranked, from 1,524 rows. Say that the top three are cash
   businesses planted to look like this: a lead is a place to look.

### Act two, about three minutes

1. Choose **Review decided alerts** and press **Start**.
2. Each finding names one alert, the recorded decision and what the evidence shows.
3. Say what it is: questions for a reviewer. It changes no decision, and the reviewers' written
   rationales are withheld from it.

## What was measured

One machine, 2026-12-07, the development adapter with the `sonnet` alias, synthetic data. These are
single runs, not an evaluation. A model will not do the same thing twice.

| Run | Time | First finding | Queries | Result |
|---|---|---|---|---|
| Explore, first attempt | 108 s | 39 s | 19 | 5 findings, then stopped by the outbound check on its own prose |
| Explore, after the change in ADR 0179 | 173 s | 48 s | 24 | Finished. 8 findings, including the planted cash, pass-through and high-risk country patterns |
| Review, first attempt | 83 s | none | 9 | Could check nothing: every result was held back by the small-count rule |
| Review, after the instructions said how to shape queries | 121 s | 78 s | 14 | Finished. Questioned 4 decisions, which were the 4 planted ones, and no others |
| Explore, after ADR 0185 | 137 s | 42 s | 14 | Finished. 7 findings, including the planted cash, pass-through and high-risk country patterns |
| Review, after ADR 0185 | 142 s | 106 s | 12 | Finished. Questioned the 4 planted decisions and no others |

ADR 0185 holds groupings of single records to the listing rule. The 26 queries that ran in the last two runs
return the same rows with and without it, so those runs show that the demonstration still works and not how a
model copes when the rule bites. In earlier recorded runs it would have: the habit of one row per account with
occupation and rating beside the totals now returns nothing on this population.

In the last exploration run the first two cash findings could not become a concept and the third could. The
hunt that followed returned 8 of 30 accounts.

Promotion, approval and the hunt are code and took under 0.1 s each.

What went less well:

- Most findings (5 of 8, and 3 of 4) were marked "Code could not match every figure". The check compares with
  result summaries, not with every row the model was shown, so most of these are likely to be right and
  none of them has been checked by code.
- The screening-list matches were too few to be shown to the model in the exploration run. It said so
  and asked for a person to look.
- Some queries were refused (patterns over identifiers, nested forms the validator cannot check, cost).
  The model recovered each time.
- Only some findings can become a concept. In one run two of eight could not (no single-table filter),
  and a definition taken from a query filter can be broader than the finding it came from. Read it.
- The pauses are the model's. A run sits for 10 to 30 seconds between bursts.

## Limits to say out loud

- One source, SQLite, one process.
- A hunt's "at least N" is a setting of the hunt, not part of the approved concept (ADR 0183).
- The review is not held to the evidence available on the day of the decision.
- Small-count suppression limits what the model sees. It is not a guarantee against inference; see
  `docs/exploration.md`.
