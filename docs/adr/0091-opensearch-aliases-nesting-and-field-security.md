# 0091. OpenSearch quirks found against a real server

Status: accepted, 2026-12-06

## Context

The first run against OpenSearch 2.19 with the security plugin showed four things the in-process fake never did.

## Decision

- Aliases. Hits from an alias carry the concrete index name, so the scope filter dropped every row. An alias in scope now brings its backing indices into scope for hit filtering. The alias lookup tries `/_alias/<name>` and, on 403 or 404, `/<name>/_alias`, because a role limited to an alias may not call the first form.
- Missing cluster rights. `_cat/indices` needs cluster permissions a data reader does not have. Introspection falls back to `_resolve/index` and `_stats/docs`, per scope entry, so one forbidden entry does not blank the others.
- Nested fields. Fields of mapping type `nested` are queried inside a `nested` query and sorted with a nested sort. Aggregations on them are refused. Document counts for nested indices include the inner documents, so the row estimate is dropped and a count aggregation is used.
- Field-level security. A hidden field is gone from the mapping and from the documents, so discovery cannot see that it is missing. The connector reads the role definitions it is given and adds a note per field restriction, masked field or document filter to the snapshot gaps, so the report says what this account could not see.
- 403 is a `PermissionDenied`, separate from other HTTP errors.

## Consequences

The result depends on a role definition being supplied to the connector; without it the report only says that field-level security may be in force. Elasticsearch was not tested (no image available here). Its security model differs in detail and these paths should be rerun against it.
