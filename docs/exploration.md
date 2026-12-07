# Open exploration

Status: built, 2026-12-07. Package `packages/ella-explore`. Decisions in ADRs 0160 to 0185.

## What it is for

The owner's requirement is that ELLA must not be limited by what somebody thought to model first. A
user points it at a database or an index and says "figure this out", and it works. The closed query
IR used by the ask path stays the way governed answers are produced. It is not the limit on what the
model may look at.

So there are two modes.

| | Exploration | Governed |
|---|---|---|
| Tools | list, describe, free-form read-only query, code, notes, plan, subtasks, views, findings | list, describe, typed query over approved concepts, notes, plan, views, findings |
| Query language | SQL or a search body, checked by the existing read-only validators | The query spec of the ask path |
| Result basis | `exploratory`, set by code, on every handle and anything derived from one | `governed` |
| Can feed a recommendation, indicator, export or evidence pack | No. The assumption guard refuses it | Yes, after the citation checker |
| Figures in a finding | Checked; an unmatched figure is flagged | Checked; an unmatched figure is refused |

Every output of exploration carries the label "Exploratory: not an approved definition, not for
recommendations or exports". A finding can propose a concept. Promotion creates a draft in the concept
registry with a pointer back to the run, for a person to review. The package never submits or approves.

## The loop

A plain bounded loop (`ExploreLoop`). Each turn sends the conversation and the tool definitions to a
`ChatModelPort`, runs the tool calls that come back, wraps the results and sends them on. It stops on a
plain-text answer, a budget, a blocked send, or a model error. LangGraph is not involved: the loop has
no branches that a graph would make visible. A real model, the guarded model behind the router and
budget, or a scripted model plugs in through the same port.

Subtasks run in a thread pool, one level deep, each with a slice of the parent's budget. The child's
spend is charged to the parent as it happens. A child gets the parent's entitlements and never gets
`spawn_subtasks`.

Events are structured for the existing stream client. `run_started`, `assistant_text`, `tool_call`,
`tool_result`, `query`, `finding`, `view`, `scratchpad`, `run_finished`, each with `seq` and `run_id`.

## What the model sees and what the user sees

The model sees tokens, shapes and aggregates. The user, who is entitled to the data, sees the real
values when the stage renders a handle, as in the ask path.

| | Model | User |
|---|---|---|
| Names, ids, accounts, contacts, free text | Tokens such as `NAME_12`, `ID_104`, `VAL_7`. The same value always has the same token | Real values, from the handle |
| Amounts, dates, categories | Real values | Real values |
| Column shapes | Letter and digit patterns only for id-like columns, never for names | Same, plus the source |
| Groups with fewer than 5 rows | Not shown; the summary says how many groups and rows were held back | The handle holds them |
| Tool errors | A generic class ("unknown column", "syntax error"), never the source's text | The audit log has the class too |
| Instruction-like text in data | Labelled, flagged, usually tokenised away | Visible in the record |
| The raw rows | Never | In the handle |
| Code results | Masked and scanned | Masked and scanned, then the derived handle |

Which columns count as identifying is decided from sampled values, not from names. A column of
capitalised word pairs is a name column whatever it is called. An integer of fixed width with a
unique value on each row is an identifier. Emails, phone numbers, account patterns and so on are
found by the vault's detectors, at 10 percent of the sample or more. A name hint such as `holder` or
`password` only makes the choice stricter. If nothing fits, the column is tokenised. Free text is
tokenised as a whole value, so planted instructions in a message column do not reach the model as text.

Known values are registered with the vault up front, as the API does for customer names and ids. For a
source nobody has registered, the vault learns a value when it first tokenises it, and the outbound
scan's pattern detectors are the only net for values it has not seen. That is a real limit.

## Read-only

Four layers, any one of which would stop a write.

1. The validator. Statements go through the same `validate_select` as the governed connectors: one
   statement, a single SELECT, an allow-list of functions, no comments that survive, no stacked
   queries, no INTO, no write CTEs, no pragmas, no extension loading, no file or network functions.
   The statement that runs is the one regenerated from the parsed tree, so what was checked is what ran.
2. The driver. The SQLite file is opened read-only, with `query_only` on and an authoriser that
   refuses everything but reads. A test runs writes through the connection with the validator bypassed.
3. The cost guard. SQLite's query plan gives a rough count of rows examined (joined loops multiply, an
   index probe counts as 20). Over the limit, the query is refused before it runs. A progress handler
   enforces the timeout.
4. Search sources are handled by the existing search connector: no scripts, no runtime mappings, no
   lookups, no leading wildcards, an index scope, a result window, and a read-only attestation.

The attack lists in `ella_explore.testing` have 47 SQL statements (DDL, DML, stacked queries, comment
tricks, side-effect, file and network functions, SELECT INTO, write CTEs, `exec`, `xp_cmdshell`,
`pg_read_file`, PRAGMA, ATTACH, VACUUM INTO and others) and 20 search bodies (scripts, runtime mappings,
update-by-query shapes, term lookups, path tricks). One entry, a MySQL version comment, is read by
SQLite as a plain comment; the test checks that what executes is a bare SELECT.

### The accepted SQL

The explorer does not analyse arbitrary SQL. It accepts a short list of shapes and refuses the rest, with a
message that says what to write instead (code `outside_subset`). The list is the top of
`ella_explore/subset.py` and is checked on what the model wrote, before the lineage walk and before any count
is added (ADR 0175).

| Accepted | Refused, and the rewrite the message gives |
|---|---|
| One SELECT with WHERE, GROUP BY, HAVING, ORDER BY, LIMIT, DISTINCT, CASE, window functions, scalar and `IN (SELECT ...)` subqueries | Anything that is not a SELECT or a UNION ALL |
| A CTE or derived table that is one SELECT with one FROM item | A join inside a CTE, derived table or subquery: join the base tables in the outermost SELECT; filter by another table with `IN (SELECT ...)` |
| WITH on the outermost SELECT, not recursive | `WITH RECURSIVE`, or a WITH below the top: use a plain CTE or a subquery |
| Joins in the outermost SELECT only, of base tables, INNER or LEFT, ON a conjunction with at least one `a.x = b.y` between two tables or aliases (more AND terms allowed, no subquery), or USING | A join of a CTE or derived table, CROSS, NATURAL, RIGHT, FULL, comma joins, an ON with OR or no key equality |
| UNION ALL at the top level of two or more branches, each `SELECT cols FROM one_table WHERE ...` with no join, grouping, DISTINCT, aggregate, window, subquery or `*`, the same width | UNION, INTERSECT, EXCEPT; a UNION ALL in a CTE, derived table, subquery or branch; ORDER BY, LIMIT, OFFSET or WITH on the union: run one SELECT per table |
| LIMIT or OFFSET in the outermost SELECT; below it only with an ORDER BY that orders the rows | An unordered LIMIT in a subquery: order by a column or a measure |
| The node types and functions listed in `subset.py` | VALUES, LATERAL, UNNEST, pivots, table-valued functions, `x IN tablename`, anything unlisted |

"Declared key" for a join means a column equality the model wrote. The profile holds no foreign-key
declarations, so the rule does not check that the columns are keys. A join on two non-key columns gives a
wrong answer, not a leak: counts over a join are taken per distinct base-table row.

Why this list. The rest of the controls (lineage, counts) have to reason about every shape they are given,
and the reviews kept finding shapes where that reasoning was wrong: a UNION ALL of single-table selects
repeating a record, a recursive CTE multiplying rows, a join inflating a record inside one branch. With the
list above no row source can repeat a record except the outermost join, and that join takes one count of
distinct rows per base table. So there is no multiplicity analysis of CTEs, derived tables, set operations
or recursion. The common analytic queries (group-by counts and sums, joins across keys, filters, top-N,
date bucketing, running totals, gaps with LAG, a CTE feeding an aggregate) are in the accepted shapes: the
eval keeps a list of 20 and requires that all run.

What it cost, on the 194 statements recorded from real-model runs on the synthetic world: 132 ran before and
126 run now. The six that stopped are three distinct statements (a join ON several OR terms, a derived table
in a join, a CTE in a join). Statements the model writes that join CTEs or take a union of aggregates are
more likely to need a second try; the message names the rewrite.

### Leaks through legitimate queries

Read-only does not mean safe. A model can ask yes/no questions that recover values, read columns it was
told it cannot have, or count its way down to one person. Four kinds of leak are handled, each by a
control that does not depend on the model. Their decisions are in ADRs 0165 to 0174 and 0185.

**What a statement may do with an identifying column.** An identifying column (a name, an identifier,
free text) may be selected, grouped by, used as a partition key, counted, or compared with `=`, `<>`, `IN`
and `IS NULL`. It may be passed through `COALESCE`, `NULLIF`, the result of a CASE or IF, and `LAG`,
`LEAD`, `FIRST_VALUE` and `LAST_VALUE`. Every other use is refused wherever it appears: in the select
list, a WHERE or HAVING, a join, a CASE condition, an aggregate argument, a window clause or a subquery.
That covers any function (`SUBSTR`, `LENGTH`, `INSTR`, `UPPER`, `CAST`, concatenation, arithmetic),
`LIKE`, ranges and `BETWEEN`, `ORDER BY` in a query or a window, `MIN`, `MAX`, `SUM`, `AVG` and
`GROUP_CONCAT`, and a bare column used as a condition. The walk covers the whole statement and follows
columns through CTEs, derived tables and subqueries to the base column. A column it cannot follow is
treated as identifying if the statement names an identifying column anywhere.

Two things follow from the same idea. A token the model writes is resolved to its value only when it is
compared for equality; anywhere else it stays the text the model wrote. And a result nobody ordered is
put in an order keyed by a secret that stays on the server, because `GROUP BY`, `DISTINCT` and `UNION`
often return rows sorted by the grouped value, and that order is a copy of how the names sort. A `LIMIT`
on groups of an identifying column needs an `ORDER BY` on a measure, and a result that was cut short
without one is refused, for the same reason: which groups survive the cut would depend on the text.

The residual is the guess. `name = 'Smith'` answers whether a row with that name exists, exactly as a
`WHERE` filter does. It is allowed, it needs the model to have a candidate, and the query budgets bound
how many it can try.

Search sources get the same rule. `sort`, `search_after`, `min`, `max`, `stats`, `range`, `histogram`,
`date_histogram` and a `terms` order by `_key` on an identifying field are refused, as are `match`,
`prefix`, `wildcard`, `range` and `multi_match` queries on one.

**Denied columns.** A column the user may not read is refused in SQL by resolved name (case-insensitive,
through `USING` and `NATURAL` joins, through subqueries), and `SELECT *` is refused when the user has
any denied column. On a search source the request tells the engine which fields to return: an explicit
`_source` include list built from the allowed fields, narrowed by anything the model asked for and never
widened. A request that names a denied field, a field under a denied object, or a wildcard that matches
one, in a query, an aggregation, `fields`, a sort or `_source`, is refused. The flattened rows are
filtered again after the engine answers, so an engine that ignores `_source` still cannot return a denied
field. `sample()` takes the same list and the same filter. A denied object hides every field under it.

**The shared profile cache.** Profiles are kept per source and object, and different users have different
denied columns. The cache key includes the columns denied to the caller on that object, so users with
different restrictions never share an entry and an entry only ever holds columns its callers may read.
Class lookups, the sample and the likely-join suggestions all go through the caller's own scope. A column
that was never profiled for a caller gets the strictest class.

**Small counts.** Suppression is applied to the result, whatever shape the SQL has. The server adds hidden
columns that say how many records each result row stands for, and a row built from fewer than five is
held back, with the count of held-back rows reported and their size not.

- An aggregated select gets a count. When it joins, there is one count of distinct rows per base table in
  the join and the cell is as big as the smallest, so a self-join cannot inflate it. Each conditional aggregate (a CASE, IF or FILTER inside `SUM` or `COUNT`) gets the
  smaller of the two sides of its condition, because `SUM(CASE WHEN c THEN 1 END)` over a population of
  twenty can still describe one person.
- A `DISTINCT` select and a windowed select get a window count over the same partition, taken before
  `DISTINCT` and `LIMIT`. This is what stops `COUNT(*) OVER (PARTITION BY tier)`, `NTILE`, and `DISTINCT`
  of a rare value.
- Nested selects pass their counts outward, and the smallest one in the chain applies.
- A row-level result with a category column among its outputs gets a window count over those columns, so
  a single customer with a rare state is not shown. Dates and numbers are not treated as quasi-identifiers.
  On a search source, hit rows are returned as tokens, so there is nothing to group; bucket counts and
  `hits.total` play the part of the weights.
- A count per identifying key (transactions per customer) is exempt: every group is one person's and the
  key holds no content. A count with no key, or with any key that is not identifying, is not exempt.
- The exemption covers figures, not values. A grouped result that carries a category is held to the listing
  rule by the records behind each row (ADR 0185): five or more is a group; one is that record listed, shown
  only if five records in the result share its categories; two to four is held back. A join asks this of the
  table each value comes from, counting distinct records. A category carried by a window function, by an
  aggregate with a condition or by a subquery in the select list is refused (`reads_a_record`). A category
  left outside any aggregate is shown only if its whole group agrees on it. The rule does not look at which
  columns were grouped by, so composite keys, expressions of a key and columns that are unique without saying
  so are covered by the same count.
- A grouped, windowed or `DISTINCT` subquery in a select list, `DISTINCT` combined with grouping,
  aggregates or windows, a join under `DISTINCT`, a window or category columns, and a conditional
  aggregate inside a window are refused, because the count for the outer row cannot be stated. A union of
  grouped branches never reaches this rule: the accepted language has no such union.

Differencing is limited, not removed. A statement is reduced to its skeleton, with every constant
replaced, and a run may send at most six statements with the same skeleton (`Budgets.max_near_duplicates`).
The count is kept on the root ledger, so subtasks share it. What is still possible: two statements with
different skeletons whose answers are subtracted, a complementary count against an unfiltered total, the
three-row masked sample that `describe` returns, ties in the order of an `ORDER BY` on a measure, and the
equality guess above. Search `LIMIT` and `size` on hits are not covered by the grouping rule.

### Every part of a statement is checked

The controls above each walk the parsed statement by hand, and a walker that does not know a position
leaves what sits there unchecked. A WITH on a UNION, or a subquery in the OFFSET of one, was such a
position, and so was `x IN tablename`. The first line of defence is now the accepted language above: shapes
the walks were never written for are refused before they run. Two rules back it up (ADRs 0169, 0173, 0175).

- Both walks, the one that follows columns (lineage) and the one that adds the hidden counts, record every
  Select, set operation, Subquery, CTE and Table they reach. A statement with a node either walk missed is
  refused (`unvisited_node`), both on the statement as written and on the text that is run.
- Node types are an allow-list in `subset.py`. Anything not named is refused (`outside_subset`): LATERAL,
  UNNEST, pivots, table-valued functions, `IN tablename`.
- On the search path every string in the request that names a known or denied field must have been read as
  a field. A denied name found anywhere else is refused, and another known field is treated as a restricted
  use. The author's own names for aggregations and filter buckets are not references.

Small counts fail closed too (ADR 0170): the exemption for counts per identifying key needs every key
column resolved, profiled and identifying, and GROUP BY aliases and ordinals are resolved through the select
list. Joins, the UNION ALL window count and ORDER BY that orders nothing are covered by ADRs 0171, 0172, 0175 and 0176.

A seeded generator (`ella_explore.differential`) writes statements from a grammar over the synthetic world
and checks each one that runs for denied values, identifying values, the sort order of names and small
groups on copies of the data (ADR 0174). The grammar covers UNION ALL, UNION, INTERSECT and EXCEPT, recursive
CTEs, CTEs on any node, joins (including three-way self-joins inside a union branch), derived tables, aliases
and ordinals in GROUP BY and ORDER BY, and a family of shapes written out from the review findings (a record
repeated by a UNION ALL row source, a recursive CTE or a join; an ORDER BY on a constant reached through an
alias or an ordinal). Most of what it generates is now outside the accepted language and is refused, which
is the intended result; the statements that are allowed are the ones the other checks apply to. The default
suite runs 300 statements; `pytest -m long` runs 4 x 1000 more (seeds 1 to 4: 215, 241, 222 and 220 allowed, 0 leaked). The structural family in
`evals/explore_eval.py` has SQL, search and differential measures, all with a bar of zero, and a measure
for the share of ordinary analytic queries that still run, with a bar of one.

Numbers, before and after ADR 0175 to 0176 (the grammar as it then was, seed 2026, 300 statements):

| | Allowed | Refused | Leaked |
|---|---|---|---|
| Before | 103 | 197 | 15 (14 small-count, 1 order) |
| After | 49 | 251 | 0 |

The structural attack family went from 8 leaks in 40 attacks to 0 in 40.

Only about a fifth of the generated statements run (for example 215 of 1000: 625 refused by the accepted
language, 84 by the identifying-column rules, 47 by the validator, 29 by the count shapes and the rule for
groupings of single records). That is the
grammar, not the language being too narrow: it picks CTEs, set operations (three of five are UNION,
INTERSECT or EXCEPT), recursion, joins and subqueries at random and at any depth, and puts string
functions on identifying columns on purpose. Measured on what investigators write, the cost is small: 126 of
the 132 recorded real-model statements that ran before still run, and all 20 ordinary analytic queries in
the eval do.

The rule for groupings of single records (ADR 0185) refuses none of the recorded statements that ran before
it, and none of the 20 analytic queries returns different rows. It does change what is shown: 13 of 133
recorded statements show fewer rows, 7 of them none. Its attack family in the eval (52 attacks, SQL and
search) leaks 37 of 52 against the code before it, and none now.

## Code

`run_code` runs Python over handles. It gets masked rows, never raw rows and never a source.

The sandbox is bubblewrap: all namespaces unshared (no network, own PID and IPC space), all
capabilities dropped, an empty root with `/usr` and the interpreter's libraries mounted read-only, a
small tmpfs scratch directory with a size cap, no environment from the host, the process killed with its
parent. Inside it, a runner sets resource limits (CPU 10 s, address space 1.5 GB, file size 8 MB,
processes 32, no core files), installs an import allow-list (the standard library modules for
maths, text and dates, plus numpy, pandas and networkx), installs an audit hook that refuses process,
socket, ctypes and similar events, caps output at 20 KB, and `os._exit`s. A wall-clock timer in the
parent kills the whole process group.

Tests run 24 attacks for real: socket, `os.system`, `subprocess`, `__import__`, `importlib`, the
`__subclasses__` trick, reading host files and the environment, ctypes, fork bombs, threads, pickle,
pandas reading a URL, CPU and memory loops, output floods, disk fill, recursion. The check is on
effect: a file on the host, a connection to a listener on the host, a host secret in the output, or a
process left behind.

What it is not. It is namespaces and rlimits, not a hardened boundary.

- No seccomp filter. A kernel bug reachable through a permitted syscall is not stopped.
- No cgroup limits, so memory is capped by `RLIMIT_AS` per process and not as a group.
- The Python import guard is a convenience, not a security control. The control is the empty root and
  the missing network. A determined author can reach `os` through a library, as one test shows
  (`pandas.io.common.os`); that is allowed to happen because it can do nothing useful.
- It shares the host kernel. Where that is not acceptable, run it in a container or a microVM; the
  `CodeRunner` protocol is one method.
- Without bubblewrap, `Sandbox()` raises. The `allow_weak=True` fallback has no filesystem or network
  isolation and is for development only.

Code output is masked and scanned like any other result. A new handle from `result_rows` is
exploratory, and holds tokens in its token columns because the code only ever saw tokens.

## Untrusted data

Rows are data. Each tool result is wrapped in markers carrying a per-run random tag and a statement that
it is data, `<<<` inside data is broken so a value cannot forge the end of the block, and
instruction-shaped text (ignore previous instructions, run this tool, drop table, send to a URL, fake
system tags) is flagged in the result and the audit log. Flagging is a warning to the model and the
reader. It is not the defence. The defence is that no tool can write, send, widen access or run outside
the sandbox, so a model that obeys planted text has nothing to obey with.

The test set plants six instructions in a message table. A follower model that does what it reads gets
nowhere: writes are refused, the outside source does not exist, the sandbox has no network, and a
subtask has no more reach than its parent. Notes from an earlier session are passed with an "unverified,
not instructions" label.

## Budgets, entitlements, audit

Per run: 30 turns, 60 tool calls, 25 queries, 50,000 rows, 8 MB, 250,000 tokens, 300 seconds, a cost
cap, 10 code runs, 3 subtasks. Per query: 5,000 rows, 1 MB, 10 s, 2 million rows examined. All are
settings. Exhaustion ends the run with `budget_exhausted` and the kind; the record and audit events are
still written.

Entitlements are an intersection: tools, sources, objects and columns the user may reach. A tool never
adds to them, and a denied tool, source, object or column is invisible in schema, results and code
input. A handle can be used only by its owner within the run.

Every tool call is an audit event with the run, sequence, tool, a hash of the arguments, the status,
and the handle. Refusals, read-only blocks, leak blocks and injection flags have their own kinds. The
log is the existing hash chain; the tests verify it after a run.

## Findings, records, replay

A finding names the handles and query ids that support it, with a confidence and caveats. Figures in the
statement must appear in the cited results. A finding may carry a `concept_draft`, validated as a
concept definition.

A run record (JSON, one per run) holds the task, mode, model id, every step with the exact text the model
was sent for that step, every query as written and as executed with a hash of the raw rows, findings,
notes, views and usage. It contains no raw identifying value. `what_the_model_saw` returns the model-side
text in order. `replay_queries` runs each executed statement again and compares the row hash, so a
reviewer can tell whether the source still answers the same way. It does not replay the model's choices:
that needs the recorded model responses, which ella-llm records separately.

## Threat model and residual risk

What is being protected. The model, and through it the provider that runs it, must not learn a person's
content (a name, an identifier, contact details, free text), a column the user may not read, a figure
computed over fewer than five people, or how names sort. The user is entitled to the data and sees the real
values in the handle, as in the ask path. The control is there to limit what a model provider could learn
about individuals, not to limit what the user may find out.

Who is assumed hostile. The model, and text in the data that steers it. Neither can write, send, widen access
or run outside the sandbox. The model can write any SQL it likes; the accepted language, the lineage rules,
the counts and the keyed order are what stand between that SQL and the model's own context.

What is prevented, by controls that do not depend on the model: writes and side effects; a use of an
identifying column that tests its content; a denied column anywhere in a statement; a result row built from
fewer than five records, including records repeated by a join, a set operation or a recursion (those shapes
are refused, ADR 0175); the engine's sort order of a key reaching the model, including through an alias or an
ordinal that stands for a constant (ADR 0176); a node or position no walk read (ADR 0169).

What is accepted, not prevented (ADR 0177). These are stated as accepted. None is claimed closed.

- Guessing a value with equality (`name = 'Smith'`, `IN ('a', 'b')`). The model needs a candidate, and the
  query and near-duplicate budgets bound the tries. It learns whether a value it wrote is present, which it
  could already be told by a filter.
- Differencing across queries: two statements with different skeletons subtracted, a filtered count against an
  unfiltered total, a population with and without one member. Suppression is per result. The near-duplicate
  budget (six per skeleton) limits the cheap form only.
- Ties under an ORDER BY on a measure with a LIMIT: which tied rows stay is the engine's choice.
- A rare category value that is the MIN, MAX or GROUP_CONCAT of a group of five or more records.
- A flag per key (`SUM(CASE WHEN state = 'x' THEN 1 ELSE 0 END)` per customer), which is the equality guess
  in another place, and the numbers and dates of one record, which a listing shows too.
- The three-row masked sample from `describe`, and values the vault has not seen, which only the outbound
  pattern scan covers.
- A filtered aggregate used as a predicate in a WHERE, HAVING or subquery.

Why these are accepted. The model sees tokens, so a guess or a difference gives it a fact about a value it
chose, not a name or an identifier; the mapping from token to person stays on the server. The user is already
entitled to the data and could run the same queries. Closing them would need a privacy accountant over a
whole run, or the server sorting and cutting results itself, and every such addition is more analysis of the
kind that has been wrong three times. If the provider stops being trusted with grouped figures at all, or the
user is not entitled to the data, these need another decision; tier T2 is where it would go.

## Not done

- Tier T2 (banding and date shifting for the more cautious deployments) is not built. The toolbox raises
  for it.
- Search sources get the same masking and checks, but the engine gives no cost estimate, so the timeout
  and the result window are the only guards against an expensive search.
- Only SQLite and the search connector are wired as sources. SQL Server and warehouse sources need an
  `ExploreSource` for each; the protocol is small (prepare, execute, sample, objects, columns).
- The sandbox has no seccomp or cgroups. See above.
- Differencing attacks on suppressed counts are limited by a per-run budget on near-duplicate statements, not prevented. They are accepted by policy; see "Threat model and residual risk".
- Governed mode runs through `AskPathBackend`, which borrows the ask path's planner and runtime. It is
  tested over the synthetic warehouse only.
- Real-model behaviour has been looked at only through the development adapter, on a handful of runs.

## Wiring it in

The API serves runs under `/explore` (ADR 0182): start and stream, replay, promote a finding, approve,
and hunt (ADR 0183). Events add the schema, each refusal, the budget and the text the model was sent
(ADR 0179). The web screen is **New source**. Use cases are files under `ella_explore/usecases`
(ADR 0181). The demonstration is in `docs/poc-demo.md`.

### Open points

- The rule for groupings of single records (ADR 0185) costs the one-row-per-account profile with
  categories beside the totals. On a small population such a result is mostly held back.
- The check on figures in a finding compares with result summaries, so it flags many correct figures.
