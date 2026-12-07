# Open exploration

Status: built, 2026-12-07. Package `packages/ella-explore`. Decisions in ADRs 0160 to 0164.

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

### Leaks through legitimate queries

Read-only does not mean safe. A model can ask yes/no questions that recover values.

- Range, pattern and function predicates on a column classed as identifying or free text are refused
  (`LIKE 'A%'`, `name > 'M'`, `SUBSTR(name,1,1) = 'A'`). Equality and IN are allowed, because a token
  on the model side resolves to its value on the trusted side and an equality check reveals nothing the
  model did not already hold.
- Any output that derives from an identifying column is tokenised whole, found by lineage through
  expressions, subqueries and CTEs. A predicate on an alias from a CTE is refused when the statement
  touches an identifying column anywhere.
- Small groups are held back, as above. This is the usual count suppression and has the usual limit:
  differencing across two queries (`n` for a group and `n` for the group plus one person) can still
  work. The query and row budgets limit how much of that is possible; they do not remove it.
- `SELECT *` is refused when the user has denied columns on the object.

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

## Not done

- Tier T2 (banding and date shifting for the more cautious deployments) is not built. The toolbox raises
  for it.
- Search sources get the same masking and checks, but the engine gives no cost estimate, so the timeout
  and the result window are the only guards against an expensive search.
- Only SQLite and the search connector are wired as sources. SQL Server and warehouse sources need an
  `ExploreSource` for each; the protocol is small (prepare, execute, sample, objects, columns).
- The sandbox has no seccomp or cgroups. See above.
- Differencing attacks on suppressed counts are limited, not prevented.
- Governed mode runs through `AskPathBackend`, which borrows the ask path's planner and runtime. It is
  tested over the synthetic warehouse only.
- Real-model behaviour has been looked at only through the development adapter, on a handful of runs.

## Wiring it in

The API needs an endpoint that builds `Shared` from its sources, vault, handle store and audit log, builds
`Entitlements` from the principal, and streams the loop's events like the ask stream. The web app needs
to label exploratory handles and findings, show scratchpad notes, and offer "promote to concept draft"
on a finding, which calls `promote_finding` with the user's actor. Both belong to the other agents'
areas and were not touched.
