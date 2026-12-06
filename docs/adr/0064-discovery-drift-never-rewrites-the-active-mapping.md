# 0064. Drift is reported and never changes the active mapping

Status: accepted, 2026-12-06

## Context

Sources change. A column is renamed, a type changes, a new status code appears. A system that
silently re-maps would change what investigators see without anyone approving it. One that never
notices would return wrong or empty answers.

## Decision

A drift check (administrator only) reads the schema again and compares it with the fingerprint
and type map stored in the active version. It reports objects that vanished, objects that are
new, fields removed, added or retyped, and values in coded fields that the code map does not
know (one grouped aggregate per coded field, bounded). Severity is break when a mapped field or
object is gone, warn when a mapped field changed type or has unknown codes, info otherwise. The
report is stored and shown with the version. It says plainly that the active mapping was not
changed and, from warn upward, suggests a new discovery run.

The new run goes through the same review and approval as the first, and its diff against the
active version is what the approver reads. Nothing is applied automatically.

## Consequences

Between a source change and an approved update, questions on the changed fields can fail or
return nothing. They fail visibly (the translation layer refuses or the source reports an
error), not with a quietly wrong answer. Scheduling the check is left to the deployment.
