# 0060. Discovery mapping format and how it differs from the semantic layer

Status: accepted, 2026-12-06

## Context

The planner works on `SemanticModel` (datasets, columns with a role, relations), which the slice
declares by hand for the synthetic warehouse. docs/data-model-and-semantic-layer.md describes the
canonical model that real sources are meant to be mapped to. Something has to sit between a source
nobody has described and that model, and a person has to be able to read it, review it and
approve it.

## Decision

Discovery writes one versioned YAML document per source connector (`apiVersion: ella/v1`). For
each source object it lists the canonical entity the object holds, the key, and each field's
target, transform and review status. It also lists links between objects, the assumptions the
proposal made, the open items, and a fingerprint and type map of the schema as it was read. It
holds no credentials, host names or sampled values.

How it differs from the semantic layer:

- The semantic model is canonical names only. The mapping holds source names as well, and a
  closed set of value transforms: identity, scale, scale by a currency exponent, code map, date
  prefix, epoch seconds, epoch milliseconds. There is no expression language and no code in the
  file, so a reviewed file cannot do more than it says.
- The semantic model is built from the mapping, not the other way round. `semantic_from_mapping`
  emits only fields with an accepted or edited status. A field nobody approved is invisible to the
  planner.
- The mapping carries review state: who accepted, edited or rejected each field, and the approval
  record (approver, run, reviewers, QA confirmation, diff). The semantic model has none.
- Versions are semantic: initial, patch (review metadata only), minor (fields added or removed
  that are not critical), major (a critical field or an object changed). The next number comes
  from the diff against the active version, not from a counter.
- A document has a content hash over the mapping. The stored text is hashed again at activation
  and a mismatch stops it.

The canonical catalogue used for matching is a code-side subset of the model document, limited to
the entities the planner and triage tools can query today (customers, accounts, transactions). It
carries its own version string so a mapping says which catalogue it was proposed against.

## Consequences

Two places now list canonical field names: the model document and `canonical.py`. A test per
entity keeps `canonical.py` inside the planner's field set, and the full model remains the source
for new entities. The mapping format is a new surface to keep stable; the `apiVersion` field is
there for that.
