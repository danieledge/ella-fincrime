# 0073. Investigations: own store, append-only notes, audited export

Status: accepted, 2026-12-06

## Context

ui-ux 7.11 wants an evidence board and notebook. Nothing may be written to a source or case system.

## Decision

InvestigationStore is a separate SQLite file in ELLA's store directory. Items can be added, reordered and removed. Annotations are append-only, enforced by triggers, and carry author, initials and time. Promote from triage is idempotent per alert and owner and pins the alert's evidence. Export returns plain text with a DRAFT, ADVISORY header and citations, scrubbed through the masking seam; the screen offers download or copy only, and the sha256 of the text is audited. Removal is a POST to .../remove because the web client allows only GET and POST.

## Consequences

The tipping-off check (linter.py) is a stub: a short phrase list and a citation count. It never blocks and says it is a stub.
