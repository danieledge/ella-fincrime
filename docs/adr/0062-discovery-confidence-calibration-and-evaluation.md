# 0062. Confidence, calibration and how discovery is measured

Status: accepted, 2026-12-06

## Context

A reviewer reads "0.97" as a probability. A raw similarity score is not one. Bulk accept is only
safe if high confidence means mostly right, and the claim has to be checked on data the tuning
did not see.

## Decision

Each candidate target gets evidence items (name, type, shape, values, key behaviour), combined by
noisy-or into a raw score. Look-alike names (load time, update time) and a single constant value
on a date field reduce it, since those are common wrong matches. The raw score is mapped to a
confidence by a piecewise-linear isotonic curve stored in `calibration.json` and fitted by
`evals/discovery_eval.py --fit` on the dev variants. The curve is capped at the observed ceiling
so nothing is reported as certain.

A proposal is flagged needs-you when it is critical, validation failed, the top two candidates
are close, a hard flag is present (unit or time zone unknown, unknown codes, denormalised table,
look-alike name) or the model disagreed. Bulk accept takes only proposals that are not critical,
not flagged, validated, above a floor, and not in a sensitive class, and then leaves a QA sample
for a person to confirm.

Measurement uses synthetic sources generated from the canonical world: SQL and search-index
renderings with different naming styles, code spellings, date and amount formats. Dev and
held-out name pools share nothing. A "hard" profile replaces about a third of the field names by
positional ones (f01, f02), so only the values can help. The eval reports top-1 and top-3, how
many fields with no canonical target were left alone, how many wrong mappings carry the flag,
the false auto-accept rate among bulk-eligible proposals, expected calibration error and Brier
score with a reliability table, and the review burden.

## Consequences

The name pools were written by the same person as the synonym lists, so the numbers are
optimistic about real schemas. The positional-name subset is the pessimistic end. Real numbers
for a real source can only come from a person checking that source, and the review flow records
what they changed, which is the data a later calibration would need.
