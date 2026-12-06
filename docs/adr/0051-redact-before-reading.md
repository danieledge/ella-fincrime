# 0051. Redact secrets before anything else reads uploaded files

Status: accepted, 2026-12-06

## Context

Uploaded SQL and documents contain connection strings, keys and passwords. The pipeline stores
copies for citations, shows excerpts in the review screen, and sends snippets to a model.

## Decision

Ingestion reads files in memory, with limits on file count, file size and total bytes (counted while
unpacking, so a compressed bomb stops early), safe relative paths only, and no execution. Then, before parsing, a secret scan runs: built-in rules,
plus gitleaks when it is on the path. Each secret span is replaced by `[SECRET:rule:n]` with the
newline count kept, so line numbers in citations still match the original file. A finding stores
the path, line, rule and a salted digest, never the value. The original bytes are dropped once the
redacted text exists. More than 25 findings pauses the run until someone confirms.

File content is also treated as hostile text. Lines that read like instructions to an assistant
are flagged, listed as a gap, lowered in confidence, and withheld from model snippets. Snippets are
wrapped in a per-call delimiter as data, and the system prompt says so.

## Consequences

A false positive removes a harmless value from the stored copy; the original is not recoverable
from ELLA, and the owner still has the file. DOCX is read with the standard library after
refusing DOCTYPE and entity declarations; PDF is read with pypdf. Neither is run or rendered.
