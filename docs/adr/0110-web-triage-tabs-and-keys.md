# 0110. Triage evidence tabs and keys

Status: accepted, 2026-12-06

## Context

The triage screen needs flows, timeline, network, records and documents tabs and the keys e, g, t, n, c, r. The existing e opens the evidence list, and t already toggles the list on the graph screen.

## Decision

The tabs draw server view specs through the registry, so each chart has the registry's table twin. Keys: f flows, t timeline, g network, v chart or table, e evidence list (unchanged), n note, c copy rationale, r record view. The g then a chord still works because the chord needs a second key within a second. c asks the server for the text so the copy is audited, then writes the clipboard, and shows the text in a dialog if the browser refuses. Documents is a tab that says it is not connected.

## Consequences

f is an addition to the requested list. Pressing a plain key does nothing while typing or in a dialog.
