# 0165. Identifying columns may only be selected, grouped, counted and compared for equality

Status: proposed, 2026-12-07

## Context

ADR 0162 refused range, pattern and function predicates on identifying columns in WHERE, HAVING, joins and
ORDER BY, and treated a CASE or IF with literal results, and any bare comparison, as an output that holds
nothing from the column it tests. That second part was wrong. `SELECT CASE WHEN name LIKE 'A%' THEN 'a'
ELSE 'b' END` returns one of two constants, but which one is a function of the name. The same goes for
`IIF`, `COALESCE(NULLIF(...))`, `SUBSTR(name, 1, 1) = 'A'`, `LENGTH(name) > 8`, `INSTR`, and for ordering:
`GROUP BY name` returns rows sorted by name, so the order the model sees is a copy of the sort order. The
review that found this reproduced all of them.

## Decision

1. The rule is stated by use, not by output. An identifying column may be selected, grouped by, used as a
   partition key, counted (`COUNT(col)`, `COUNT(DISTINCT col)`), compared with `=`, `<>`, `IN` or `IS NULL`,
   or passed through `COALESCE`, `NULLIF`, the result branch of CASE or IF, and `LAG`, `LEAD`,
   `FIRST_VALUE`, `LAST_VALUE`. Any other use is refused, in every part of the statement. The check is
   `sqlrules.plain_use`, applied to every column reference after it is resolved to its base column.
2. A flag whose results are constants, and whose uses of identifying columns are all equality, is a
   category. A column reference that is not plain makes the statement refused, so the flag rule can no
   longer hide one.
3. Token literals are resolved to the value they stand for only where they are compared for equality.
   Elsewhere `SELECT 'NAME_1'` stays the token the model wrote and cannot echo a raw value.
4. A result nobody ordered is sorted by a keyed hash of the row, with the key held on the server for the
   run. A `LIMIT` on groups of an identifying key with no `ORDER BY`, and a result of such groups that was
   cut short, are refused: the groups kept would depend on the text.
5. On search sources, `sort`, `search_after`, `min`, `max`, `stats`, `range`, `histogram` and
   `date_histogram` aggregations, a `terms` order by `_key`, and `match`, `prefix`, `wildcard`, `range`,
   `multi_match` queries on an identifying field are refused. Hit rows are put in keyed order too.

## Consequences

- Statements that sort or take the maximum of a name are refused with a message that lists what is allowed.
  An analyst who needs the first customer alphabetically has to ask for it outside exploration.
- The model can still test a guess: `name = 'Smith'` is allowed in a WHERE and in a flag. It needs a
  candidate and spends query budget. ADR 0168 limits how many near-identical probes a run may send.
- The test for this is non-interference (`ella_explore.lab.observe`): the same statement runs on two copies
  of the synthetic data that differ in the spelling, length and sort order of identifying values, and what
  the model is shown must be the same. Forty-nine of 99 attacks (SQL and search) fail that check before this change; none do after.
- Rows come back in an order that changes between runs, so tests compare unordered results as sets.
