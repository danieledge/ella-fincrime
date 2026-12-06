"""Privilege inspection. Read-only: it asks the cluster what the account may do and never
tries a write.

Elasticsearch has an endpoint for this (`_security/user/_has_privileges`, a POST that only
reports). OpenSearch has none for index privileges: a non-admin account can see its role
names (account endpoint) but usually not their definitions. So on OpenSearch the answer is
"verified" only when every role is a known read-only built-in, or its definition could be
read or was supplied by the administrator. Otherwise the result is a finding that says the
account could not be verified, which an administrator has to acknowledge.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from ella_connector_sdk import ConnectorError

from .client import HttpStatusError, SearchIndexClient
from .scope import pattern_within

ES_CLUSTER_WRITE = [
    "all",
    "manage",
    "manage_security",
    "manage_ingest_pipelines",
    "manage_index_templates",
    "manage_ilm",
    "manage_pipeline",
    "manage_transform",
    "manage_rollup",
    "manage_ml",
    "manage_api_key",
]
ES_INDEX_WRITE = [
    "all",
    "write",
    "index",
    "create",
    "create_doc",
    "delete",
    "create_index",
    "delete_index",
    "manage",
    "manage_ilm",
    "manage_follow_index",
    "manage_leader_index",
]
# Built-in OpenSearch roles that cannot write to data indices.
OS_READ_ONLY_ROLES = frozenset({"readall", "readall_and_monitor", "opendistro_security_anonymous"})
_OS_SAFE_ACTION = re.compile(
    r"^(read|search|get|get_all|"
    r"indices:data/read/.*|indices:admin/(mappings|aliases)/get|indices:admin/get|"
    r"indices:admin/resolve/index|indices:admin/mappings/fields/get.*|"
    r"indices:monitor/.*|cluster:monitor/.*|cluster_monitor|indices_monitor|"
    r"cluster_composite_ops_ro|cluster:admin/opensearch/ql/async_query/get)$"
)


def _os_actions_unsafe(actions: Iterable[str]) -> list[str]:
    return [a for a in actions if not _OS_SAFE_ACTION.match(a)]


def _os_role_findings(name: str, definition: dict[str, Any]) -> list[str]:
    bad = _os_actions_unsafe(definition.get("cluster_permissions", []) or [])
    for ip in definition.get("index_permissions", []) or []:
        bad += _os_actions_unsafe(ip.get("allowed_actions", []) or [])
    return [f"role {name}: permission {a}" for a in sorted(set(bad))]


def elasticsearch_findings(client: SearchIndexClient, scope: list[str], attest: bool) -> list[str]:
    body = {
        "cluster": ES_CLUSTER_WRITE,
        "index": [{"names": scope, "privileges": ES_INDEX_WRITE}],
    }
    try:
        resp = client.es_has_privileges(body)
    except ConnectorError as e:
        return [] if attest else [f"cannot verify privileges: {type(e).__name__}"]
    if resp.status != 200 or not isinstance(resp.body, dict):
        return [] if attest else [f"cannot verify privileges: HTTP {resp.status}"]
    out: list[str] = []
    for priv, held in (resp.body.get("cluster") or {}).items():
        if held:
            out.append(f"cluster privilege {priv}")
    for pattern, privs in (resp.body.get("index") or {}).items():
        for priv, held in privs.items():
            if held:
                out.append(f"index privilege {priv} on {pattern}")
    return out


def opensearch_findings(
    client: SearchIndexClient,
    scope: list[str],
    attest: bool,
    role_definitions: dict[str, dict[str, object]],
) -> list[str]:
    try:
        resp = client.opensearch_account()
    except ConnectorError as e:
        return [] if attest else [f"cannot verify privileges: {type(e).__name__}"]
    if resp.status != 200 or not isinstance(resp.body, dict):
        return (
            []
            if attest
            else [f"cannot verify privileges: security plugin returned HTTP {resp.status}"]
        )
    roles = sorted({*resp.body.get("roles", []), *resp.body.get("backend_roles", [])} - {""})
    out: list[str] = []
    user = str(resp.body.get("user_name", "")).lower()
    for role in roles:
        if role in OS_READ_ONLY_ROLES:
            continue
        if role == "own_index":
            # Every authenticated user gets this one: full rights, but only on an index named
            # after the user. It matters only if that name falls inside the configured scope.
            if pattern_within(user, scope):
                out.append(f"role own_index: full access to index {user}, which is in scope")
            continue
        definition: dict[str, Any] | None = role_definitions.get(role)
        if definition is None:
            try:
                r = client.opensearch_role(role)
                if r.status == 200 and isinstance(r.body, dict):
                    definition = r.body.get(role)
            except (HttpStatusError, ConnectorError):
                definition = None
        if definition is None:
            if not attest:
                out.append(f"role {role}: definition not readable, cannot verify")
            continue
        out += _os_role_findings(role, definition)
    return out
