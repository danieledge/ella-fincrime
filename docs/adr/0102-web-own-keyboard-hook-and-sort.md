# 0102. Own key-binding hook and table sorting

Status: accepted, 2026-12-06

## Context

The shortcut set (j, k, Enter, r, e, g then t, n, c, /) needs chords, and single keys must be
off while typing in a field or inside a dialog. tinykeys and TanStack Table were both tried.
tinykeys has no notion of the typing guard, so every binding would have repeated it. The tables
here sort and highlight rows from a spec; they do not group, pivot or virtualise.

## Decision

`useKeys` in `app/src/lib/keys.ts` is about 70 lines and holds the guard (typing, dialogs,
controls that already use Enter or the arrows). Table sorting is done in
`view-registry/src/shape/table.ts`. TanStack Table and Perspective are not installed.

## Consequences

- Both are tested directly. If tables need grouping or large row counts, TanStack Table and
  Perspective come back, as docs/ui-ux.md section 3 says.
