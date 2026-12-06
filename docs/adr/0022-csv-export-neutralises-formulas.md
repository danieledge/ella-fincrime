# 0022. CSV export neutralises formulas

Status: accepted, 2026-12-06

## Context

A spreadsheet reads a cell that starts with `=`, `+`, `-` or `@` as a formula. The handle export
wrote source values as they were, so a hostile cell could run on the analyst's machine.

## Decision

`services/api/src/ella_api/csvsafe.py` writes every export. A cell gets a leading single quote when
its first visible character is one of `= + - @`, or when it starts with a tab or carriage return.
Visible means after skipping white space, look-alike spaces (no-break, em, ideographic), zero-width
characters and the byte-order mark. Each character is folded with NFKC first, so the full-width
look-alikes of the four characters count. Every field is quoted, and headers are treated like cells.
Real numbers are written as they are.

## Consequences

- A text cell such as `-5` gains a quote. That is the safe side of the trade, and a real number does not.
- Every export path goes through `to_csv`, so a new path has no way to skip the rule.
