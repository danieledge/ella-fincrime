"""Real OpenSearch in docker. Not run by default: `pytest -m integration connectors/search-index`.

Starts one single-node container with the security plugin on and a throwaway admin password,
loads the synthetic world with a separate writer client (the connector cannot write), creates
a read-only user, and checks the connector against the real server.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from ella_connector_sdk import (
    EgressDenied,
    Filter,
    PrivilegeGate,
    SearchRequest,
    WriteCapabilityDetected,
)
from ella_connector_search_index import create_connector, introspect
from ella_connector_search_index.demo import KEYS, bulk_ndjson, synthetic_indices
from ella_domain import MemoryAudit
from ella_synth import World

pytestmark = pytest.mark.integration

NAME = "ella-it-opensearch"
PORT = 19200
IMAGE = "opensearchproject/opensearch:2.19.0"
URL = f"https://127.0.0.1:{PORT}"


def docker(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check)  # noqa: S603, S607


@pytest.fixture(scope="module")
def admin_pw() -> str:
    return "Aa1!" + secrets.token_urlsafe(18)


@pytest.fixture(scope="module")
def cluster(admin_pw: str) -> Iterator[None]:
    docker("rm", "-f", NAME, check=False)
    docker(
        "run", "-d", "--name", NAME, "-p", f"127.0.0.1:{PORT}:9200",
        "-e", "discovery.type=single-node",
        "-e", f"OPENSEARCH_INITIAL_ADMIN_PASSWORD={admin_pw}",
        "-e", "OPENSEARCH_JAVA_OPTS=-Xms512m -Xmx512m",
        IMAGE,
    )  # fmt: skip
    try:
        deadline = time.monotonic() + 240
        while time.monotonic() < deadline:
            try:
                r = httpx.get(URL, auth=("admin", admin_pw), verify=False, timeout=3)  # noqa: S501
                if r.status_code == 200:
                    break
            except httpx.HTTPError:
                pass
            time.sleep(3)
        else:
            raise RuntimeError(
                "opensearch did not start: " + docker("logs", "--tail", "30", NAME).stdout
            )
        yield
    finally:
        docker("rm", "-f", NAME, check=False)


@pytest.fixture(scope="module")
def writer(cluster: None, admin_pw: str) -> httpx.Client:
    return httpx.Client(base_url=URL, auth=("admin", admin_pw), verify=False, timeout=30)  # noqa: S501


@pytest.fixture(scope="module")
def loaded(writer: httpx.Client, world: World) -> dict[str, Any]:
    data = synthetic_indices(world.out_dir)
    for name, spec in data.items():
        r = writer.put(f"/{name}", json={"mappings": {"properties": spec["mappings"]}})
        assert r.status_code == 200, r.text
        r = writer.post(
            "/_bulk?refresh=true",
            content=bulk_ndjson(name, spec),
            headers={"Content-Type": "application/x-ndjson"},
        )
        assert r.status_code == 200 and not r.json()["errors"], r.text[:300]
    return data


@pytest.fixture(scope="module")
def ro_pw(writer: httpx.Client, loaded: dict[str, Any]) -> str:
    pw = "Rr1!" + secrets.token_urlsafe(18)
    r = writer.put("/_plugins/_security/api/internalusers/ella_ro", json={"password": pw})
    assert r.status_code in (200, 201), r.text
    r = writer.put("/_plugins/_security/api/roles/ella_reader", json=ROLE)
    assert r.status_code in (200, 201), r.text
    r = writer.put("/_plugins/_security/api/rolesmapping/ella_reader", json={"users": ["ella_ro"]})
    assert r.status_code in (200, 201), r.text
    return pw


# Read, plus the metadata calls discovery needs. A non-admin cannot read its own role
# definition, so the administrator supplies this same definition in the connector config.
ROLE = {
    "cluster_permissions": ["cluster_composite_ops_ro", "cluster:monitor/main"],
    "index_permissions": [
        {
            "index_patterns": list(KEYS),
            "allowed_actions": [
                "read",
                "indices:admin/mappings/get",
                "indices:admin/get",
                "indices:admin/aliases/get",
                "indices:monitor/stats",
            ],
        }
    ],
}


def conn_cfg(user: str, ref: str, **kw: Any) -> dict[str, Any]:
    return {
        "base_url": URL,
        "indices": list(KEYS),
        "auth": {"mode": "basic", "username": user, "password_ref": ref},
        "verify_tls": False,  # the demo certificate is self-signed
        "allow_loopback": True,
        **kw,
    }


def test_read_only_account_is_accepted_and_triage_matches_ground_truth(
    ro_pw: str, admin_pw: str, world: World, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from ella_audit import AuditLog
    from ella_connector_sdk import EnvFileSecretResolver
    from ella_llm import FakeChatModel
    from ella_orchestration import TriageConfig, run_triage
    from ella_tools import SqliteEvidenceLedger, ToolRuntime, build_triage_tools
    from ella_tools.catalogue import TRIAGE_TOOLS

    audit = AuditLog(tmp_path / "a.sqlite")
    resolver = EnvFileSecretResolver({"ELLA_IT_RO": ro_pw})
    c = create_connector(
        conn_cfg("ella_ro", "env://ELLA_IT_RO", role_definitions={"ella_reader": ROLE}),
        audit=audit,
        resolver=resolver,
    )
    assert c.status.state == "ok" and c.manifest.id == "search-index"
    schema = introspect(c)
    assert schema.cluster.product == "opensearch" and {i.name for i in schema.indices} == set(KEYS)
    # this role cannot list indices, aliases or data streams; the schema says so and falls back
    # to the configured scope, and the mappings (which the role can read) are all there
    assert schema.gaps and all(i.fields for i in schema.indices)
    assert next(i for i in schema.indices if i.name == "transactions").fields[0].searchable
    assert (
        c.search(
            SearchRequest(dataset="customers", filters=[Filter(field="country", value="XA")])
        ).rows
        is not None
    )

    rt = ToolRuntime(
        build_triage_tools(c, c),
        allow=set(TRIAGE_TOOLS),
        ledger=SqliteEvidenceLedger(tmp_path / "e.sqlite"),
        audit=audit,
    )
    got = {
        a: run_triage(
            a, f"r-{a}", tools=rt, model=FakeChatModel(), audit=audit, config=TriageConfig()
        )["recommendation"]["disposition"]
        for a in world.alert_ids
    }
    assert got == {a: v["expected_disposition"] for a, v in world.labels.items()}
    c.dispose()


def test_admin_account_is_refused_until_acknowledged(admin_pw: str, loaded: dict[str, Any]) -> None:
    from ella_connector_sdk import EnvFileSecretResolver

    audit = MemoryAudit()
    gate = PrivilegeGate(audit=audit)
    resolver = EnvFileSecretResolver({"ELLA_IT_ADMIN": admin_pw})
    cfgd = conn_cfg("admin", "env://ELLA_IT_ADMIN")
    with pytest.raises(WriteCapabilityDetected) as e:
        create_connector(cfgd, audit=audit, resolver=resolver, gate=gate)
    assert any("all_access" in f for f in e.value.findings)
    gate.acknowledge(e.value.finding, actor="it", roles={"admin"}, reason="throwaway container")
    c = create_connector(cfgd, audit=audit, resolver=resolver, gate=gate)
    assert c.status.state == "acknowledged"
    # the request layer holds even though the account could write
    before = httpx.get(f"{URL}/alerts/_count", auth=("admin", admin_pw), verify=False).json()  # noqa: S501
    for method, path in (("POST", "/alerts/_doc"), ("POST", "/_bulk"), ("DELETE", "/alerts")):
        with pytest.raises(EgressDenied):
            c._ops._http._send(method, path, {}, {"x": 1})
    with pytest.raises(Exception, match="script"):
        c._ops.search("alerts", {"query": {"script": {"script": {"source": "true"}}}})
    after = httpx.get(f"{URL}/alerts/_count", auth=("admin", admin_pw), verify=False).json()  # noqa: S501
    assert before == after
    assert json.dumps(audit.kinds()).count("egress.denied") >= 3
    c.dispose()
