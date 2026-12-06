# 0001. The Phase 0 connector protocol has four read verbs

Status: accepted, 2026-12-06

## Context

PLAN.md section 6 and docs/plugin-framework.md define seven verbs: discover, describe, search,
get, aggregate, traverse, stream. The Phase 0 brief names four: describe, search, get, aggregate.
The plugin document also sets the manifest `apiVersion` to a string built on a name that was set
aside in PLAN.md section 2.

## Decision

- The SDK implements `describe`, `search`, `get`, `aggregate` and the lifecycle members
  `manifest` and `dispose`. `discover`, `traverse` and `stream` are not implemented. Nothing in
  the slice needs them: datasets are configured, there is no graph source, and extracts are small.
- The verb list is a closed enum in the manifest model. A manifest naming any other verb does not
  validate. Adding a verb needs a new ADR, the same as adding one in the full design.
- `apiVersion` is `ella.connector/v1`.
- The seven-verb design is unchanged. This is a subset, not a change of direction.

## Consequences

The conformance test (`tests/test_readonly_proof.py`, layer c) pins the public interface to
exactly these members. When `discover`, `traverse` or `stream` arrive, that test and this ADR
change together.
