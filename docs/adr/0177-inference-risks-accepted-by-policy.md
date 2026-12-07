# 0177. Inference risks that are accepted by policy, not prevented

Status: proposed, 2026-12-07

## Context

The controls in this package limit what a model provider could learn about individuals from what the model is
sent. The model sees tokens for names, identifiers and free text, and real values for amounts, dates and
categories. The user running the exploration is already entitled to the data and sees the real values in the
handle. So the aim is not to stop the user learning something; it is to stop the text that leaves for the
provider from carrying a person's content, and to stop it carrying a figure about fewer than k people.

Each review round has tried to close more of the inference channels that remain, and each closing has made the
SQL analysis larger. Some channels cannot be closed without removing the tool.

## Decision

These are accepted and stated as accepted. None of them is described as closed anywhere in the docs.

1. Guessing a value with equality. `name = 'Smith'` says whether such a row exists, as a WHERE filter does. The
   model needs a candidate, the query and near-duplicate budgets bound the number of tries, and the answer is
   a yes or no about a value the model already wrote.
2. Differencing across queries. Two statements with different skeletons can be subtracted, a filtered count
   against an unfiltered total, a count over a population and the same count without one member. Suppression is
   per result, not per run. The near-duplicate budget (six per skeleton) limits the cheap form only.
3. Ties under an ORDER BY on a measure with a LIMIT. Which tied rows stay is the engine's choice, and for a
   GROUP BY it follows the order of the key.
4. A rare category value that is the MIN, MAX or GROUP_CONCAT of a group of five or more. It is one record's
   value in a group that is large enough.
5. The three-row masked sample that `describe` returns, and values the vault has not seen, which only the
   outbound pattern scan covers.
6. A filtered aggregate used as a predicate in a WHERE, HAVING or subquery. It says one thing about a small
   population per outer row.
7. Free-text content that the detectors do not recognise, on a source nobody registered with the vault.

## Why accept them

- The model sees tokens. Learning that a group exists, or that a guessed value is present, does not give it a
  person's name, an identifier or contact details. The thing the controls protect is the mapping from token to
  person, which stays on the server.
- The user is entitled to the data. Differencing across queries is something the user could do in a query
  tool. The control limits what leaves for the provider, not what the user may ask.
- Closing them costs the tool. Per-run differencing control needs a privacy accountant over every statement;
  tie control needs the server to sort and cut results itself; equality is the basis of every join and filter.
  Each is a larger analysis, which is the pattern these reviews have shown does not hold.

## Consequences

- A reviewer who reproduces one of these is looking at an accepted risk. A finding that gets a name, an
  identifier, a denied column, a figure about fewer than k records in a single result, or the sort order of
  names to the model is not.
- If the deployment context changes (a provider that is not trusted with grouped figures at all, or a user who
  is not entitled to the data) these need another decision, and tier T2 (banding and date shifting) is the
  place for it.
