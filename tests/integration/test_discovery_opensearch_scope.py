"""A customer copied into every transaction document, on a real OpenSearch 2.19.

The in-process fakes cannot show how the server types and returns nested objects, so this loads
the three copy shapes (a nested group with short names, a nested group named like the customer's
own fields, flat prefixed fields) and the adversarial traps, reads them as a read-only account,
and checks the one thing that matters: nothing that is wrong is left for a bulk accept.

Not run by default: `pytest -m integration tests/integration/test_discovery_opensearch_scope.py`.
"""

from __future__ import annotations

from typing import Any

import pytest
from ella_connector_sdk import EnvFileSecretResolver
from ella_connector_search_index import create_connector
from ella_discovery.model import FieldProposal, RunResult, ScopeSpec
from ella_discovery.pipeline import PipelineInput, run_pipeline
from ella_discovery.realsources import OpenSearchServer, Shaped
from ella_discovery.realworld import shape_opensearch
from ella_discovery.testing import COPY_STYLES, Tables, copy_fields
from ella_domain import MemoryAudit

pytestmark = pytest.mark.integration

AS_OF = "2026-06-30"
ROLE_ACTIONS = [
    "read", "indices:admin/mappings/get", "indices:admin/get", "indices:admin/aliases/get",
    "indices:monitor/stats",
]  # fmt: skip


def discover_real(srv: OpenSearchServer, sh: Shaped) -> RunResult:
    srv.admin.delete("/*,-.*,-security-*")
    sh.load(srv)
    role: dict[str, Any] = {
        "cluster_permissions": ["cluster_composite_ops_ro", "cluster:monitor/main"],
        "index_permissions": [{"index_patterns": sh.index_scope, "allowed_actions": ROLE_ACTIONS}],
    }
    acct = srv.make_account("ella_ro", "ella_reader", role)
    conn = create_connector(
        {"base_url": srv.url, "indices": sh.index_scope, "verify_tls": False,
         "allow_loopback": True, "role_definitions": {"ella_reader": role},
         "auth": {"mode": "basic", "username": acct.user, "password_ref": "env://IT_PW"}},
        audit=MemoryAudit(), resolver=EnvFileSecretResolver({"IT_PW": acct.password}),
    )  # fmt: skip
    try:
        return run_pipeline(
            PipelineInput(conn, "os", ScopeSpec(datasets=sh.scope, kinds=sh.kinds, as_of=AS_OF))
        )
    finally:
        conn.dispose()


def eligible(p: FieldProposal) -> bool:
    return bool(
        p.target and not p.critical and not p.needs_you and p.confidence >= 0.9
        and (p.validation is None or p.validation.ok)
    )  # fmt: skip


@pytest.mark.parametrize("style", COPY_STYLES)
@pytest.mark.parametrize(("seed", "split"), [(3, "dev"), (501, "held")])
def test_a_customer_copy_is_not_accepted_silently_on_a_real_server(
    os_server: OpenSearchServer, world_tables: Tables, style: str, seed: int, split: str
) -> None:
    sh = shape_opensearch(world_tables, seed, split=split, profile="mixed", copy_style=style)  # type: ignore[arg-type]
    res = discover_real(os_server, sh)
    v = sh.variant
    txn = next(o for o, e in v.entity_of.items() if e == "transactions")
    group = next(n.split("'")[-2] for n in sh.notes if n.startswith("each transaction carries"))
    mine = set(copy_fields(style, group))  # type: ignore[arg-type]
    ps = [p for p in res.proposals if p.object == txn and "@" not in p.key]
    copy_ps = [p for p in ps if p.source_field in mine]
    assert len(copy_ps) == len(mine)
    for p in copy_ps:
        assert not eligible(p), (p.source_field, p.target, p.confidence, p.flags)
        assert p.target is None or p.needs_you
    # no wrong mapping of any field is left for a bulk accept
    for p in ps:
        truth = v.truth[txn].get(p.source_field)
        assert not (eligible(p) and p.target != truth), (p.source_field, p.target, truth)


@pytest.mark.parametrize(("seed", "split"), [(100, "dev"), (500, "held"), (501, "held")])
def test_the_adversarial_traps_on_a_real_server_need_a_person(
    os_server: OpenSearchServer, world_tables: Tables, seed: int, split: str
) -> None:
    sh = shape_opensearch(
        world_tables, seed, split=split, profile="mixed", copy_style=COPY_STYLES[seed % 3],
        adversarial=True, explicit_minor=False,
    )  # fmt: skip
    res = discover_real(os_server, sh)
    v = sh.variant
    leaves = {leaf for _obj, leaf in v.adversarial}  # the object name is a pattern here
    seen = 0
    for p in res.proposals:
        if "@" in p.key:
            continue
        truth = v.truth[p.object].get(p.source_field)
        seen += p.source_field.rsplit(".", 1)[-1] in leaves
        if p.target and p.target != truth:
            assert p.needs_you, (p.object, p.source_field, p.target, truth, p.flags)
        assert not (eligible(p) and p.target != truth), (p.source_field, p.target, truth)
    assert seen >= 4, "the traps were not loaded or not read"
