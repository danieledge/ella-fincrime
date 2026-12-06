"""Authentication, roles, run scoping, minimised alerts, and the connector warning over HTTP."""

from __future__ import annotations

import contextlib
import logging
import sqlite3
import time
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from ella_api import Settings, create_app
from ella_api.auth import (
    AuthConfigError,
    InsecureDevAuthenticator,
    JwtAuthenticator,
    StaticJwks,
    StaticTokenAuthenticator,
    hash_token,
)
from ella_audit import AuditLog
from ella_connector_sdk import WriteCapabilityDetected
from fastapi.testclient import TestClient
from jwt.algorithms import RSAAlgorithm

from conftest import SPEC, hdr, make_client


def audit_kinds(tmp: Path) -> list[str]:
    return [e["kind"] for e in AuditLog(tmp / "store" / "audit.sqlite").events()]


# ---- fail closed ------------------------------------------------------------------------


def test_service_refuses_to_start_without_authentication(tmp_path: Path) -> None:
    with pytest.raises(AuthConfigError, match="ELLA_INSECURE_DEV"):
        create_app(Settings(data_dir=tmp_path))


def test_insecure_dev_must_be_explicit_and_is_loud(
    tmp_path: Path, caplog: pytest.LogCaptureFixture, capsys: pytest.CaptureFixture[str]
) -> None:
    with caplog.at_level(logging.WARNING):
        c = TestClient(create_app(Settings(data_dir=tmp_path, insecure_dev=True)))
    assert any("authentication is OFF" in m for m in caplog.messages)
    assert "authentication is off" in capsys.readouterr().err
    assert c.get("/alerts?view=raw").status_code == 200  # no header needed, admin everywhere


def test_insecure_dev_comes_only_from_the_exact_environment_value(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("ELLA_DATA_DIR", str(tmp_path))
    for value in ("true", "yes", "0", ""):
        monkeypatch.setenv("ELLA_INSECURE_DEV", value)
        with pytest.raises(AuthConfigError):
            create_app()
    monkeypatch.setenv("ELLA_INSECURE_DEV", "1")
    assert create_app()


@pytest.mark.parametrize(
    "spec", ["a:admin", "a:root:" + "0" * 64, "a:admin:xyz", "a:admin:" + "0" * 63, ","]
)
def test_malformed_token_config_is_refused(spec: str, tmp_path: Path) -> None:
    with pytest.raises(AuthConfigError):
        create_app(Settings(data_dir=tmp_path, auth_tokens=spec))


def test_the_settings_never_hold_a_token(tmp_path: Path) -> None:
    assert "tok-ann" not in SPEC and hash_token("tok-ann") in SPEC


# ---- 401 and 403 ------------------------------------------------------------------------


def test_every_route_but_liveness_rejects_anonymous_callers(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    c.headers.pop("Authorization")
    seen = 0
    for r in c.app.routes:  # type: ignore[attr-defined]
        path = r.path.replace("{alert_id}", "ALT-0001").replace("{run_id}", "x")  # type: ignore[attr-defined]
        path = path.replace("{connector_id}", "file-drop")
        for method in getattr(r, "methods", set()) - {"HEAD", "OPTIONS"}:
            if path == "/healthz":
                assert c.request(method, path).status_code == 200
                continue
            seen += 1
            resp = c.request(method, path, json={"reason": "xxx", "privileges": []})
            assert resp.status_code == 401, (method, path)
            assert resp.headers["www-authenticate"] == "Bearer"
    assert seen >= 6
    assert c.get("/docs").status_code == 404 and c.get("/openapi.json").status_code == 404


@pytest.mark.parametrize(
    "header",
    ["Bearer wrong", "Basic dGVzdDp0ZXN0", "Bearer", "bearer ", "tok-ann", "Bearer tok-ann-extra"],
)
def test_bad_credentials_are_401_and_not_echoed(tmp_path: Path, header: str) -> None:
    c = make_client(tmp_path)
    r = c.get("/alerts", headers={"Authorization": header})
    assert r.status_code == 401 and "tok-ann" not in r.text and "wrong" not in r.text


def test_roles_gate_each_route(tmp_path: Path) -> None:
    v = make_client(tmp_path, "viewer")
    assert v.get("/alerts").status_code == 200
    assert v.get("/alerts?view=raw").status_code == 403
    assert v.post("/triage/ALT-0001").status_code == 403
    assert v.get("/runs/x").status_code == 403 and v.get("/runs/x/replay").status_code == 403
    assert v.get("/connectors").status_code == 200
    ack = {"reason": "because", "privileges": []}
    assert v.post("/connectors/file-drop/privilege-acknowledgement", json=ack).status_code == 403
    ann = make_client(tmp_path, "ann")
    assert ann.post("/connectors/file-drop/privilege-acknowledgement", json=ack).status_code == 403
    assert "auth.forbidden" in audit_kinds(tmp_path)


# ---- run scoping ------------------------------------------------------------------------


def test_runs_and_replays_belong_to_their_creator_or_an_admin(tmp_path: Path) -> None:
    ann, bob, root = (make_client(tmp_path, w) for w in ("ann", "bob", "root"))
    rid = ann.post("/triage/ALT-0001").json()["run_id"]
    assert ann.get(f"/runs/{rid}").status_code == 200
    assert ann.get(f"/runs/{rid}").json()["created_by"] == "ann"
    assert ann.get(f"/runs/{rid}/replay").json()["match"] is True
    for path in (f"/runs/{rid}", f"/runs/{rid}/replay"):
        assert bob.get(path).status_code == 404  # indistinguishable from a missing run
    assert root.get(f"/runs/{rid}").status_code == 200
    assert root.get(f"/runs/{rid}/replay").json()["match"] is True
    assert "auth.forbidden" in audit_kinds(tmp_path)


def test_replaying_the_same_run_many_times_is_not_starved(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    rid = c.post("/triage/ALT-0001").json()["run_id"]
    for _ in range(25):  # several times the 40 call budget in total
        assert c.get(f"/runs/{rid}/replay").status_code == 200


def test_a_failed_replay_is_a_clean_error(tmp_path: Path) -> None:
    c = make_client(tmp_path)
    rid = c.post("/triage/ALT-0001").json()["run_id"]
    db = sqlite3.connect(tmp_path / "store" / "evidence.sqlite", isolation_level=None)
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'trigger'").fetchall():
        db.execute(f'DROP TRIGGER "{name}"')
    db.execute("DELETE FROM evidence")
    r = c.get(f"/runs/{rid}/replay")
    assert r.status_code == 422 and "replay failed" in r.json()["detail"]
    assert "run.replay_failed" in audit_kinds(tmp_path)
    # and the next replay of a healthy run is unaffected by the failed one
    rid2 = c.post("/triage/ALT-0002").json()["run_id"]
    assert c.get(f"/runs/{rid2}/replay").status_code == 200


# ---- alerts: minimised by default, raw audited --------------------------------------------


def test_alerts_are_minimised_by_default(tmp_path: Path) -> None:
    for who in ("viewer", "ann", "root"):
        rows = make_client(tmp_path, who).get("/alerts").json()
        text = str(rows)
        assert "narrative" not in rows[0] and "CUST-0" not in text and "ACC-0" not in text
        assert rows[0]["customer_id"].startswith("CUST_") and rows[0]["alert_id"] == "ALT-0001"


def test_raw_alert_access_is_audited_with_who_and_how_many(tmp_path: Path) -> None:
    c = make_client(tmp_path, "ann")
    rows = c.get("/alerts?view=raw").json()
    assert "narrative" in rows[0] and rows[0]["customer_id"].startswith("CUST-")
    ev = [e for e in AuditLog(tmp_path / "store" / "audit.sqlite").events("alerts.raw_read")]
    assert len(ev) == 1 and ev[0]["payload"]["subject"] == "ann"
    assert ev[0]["payload"]["rows"] == 23
    make_client(tmp_path, "viewer").get("/alerts?view=raw")
    assert "alerts.raw_denied" in audit_kinds(tmp_path)
    assert c.get("/alerts?view=everything").status_code == 422


# ---- the static authenticator --------------------------------------------------------------


def test_static_tokens_compare_by_digest() -> None:
    a = StaticTokenAuthenticator(f"x:viewer:{hash_token('t1')},y:admin:{hash_token('t2')}")
    assert a.authenticate("t2").subject == "y" and a.authenticate("t2").is_admin
    assert a.authenticate("t1").at_least("viewer") and not a.authenticate("t1").at_least("admin")
    from ella_api.auth import AuthError

    with pytest.raises(AuthError):
        a.authenticate("t3")
    assert InsecureDevAuthenticator().authenticate("").is_admin


# ---- JWT --------------------------------------------------------------------------------

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
ISS, AUD = "https://idp.example.test", "ella"


def jwks(key: Any, kid: str = "k1") -> dict[str, Any]:
    jwk = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": kid, "use": "sig", "alg": "RS256"}]}


def token(key: Any = KEY, **over: Any) -> str:
    claims = {
        "iss": ISS,
        "aud": AUD,
        "sub": "carol",
        "exp": int(time.time()) + 300,
        "roles": ["investigator"],
        **over,
    }
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "k1"})


@pytest.fixture
def jwt_client(tmp_path: Path) -> TestClient:
    auth = JwtAuthenticator(StaticJwks(jwks(KEY)), issuer=ISS, audience=AUD)
    return TestClient(create_app(Settings(data_dir=tmp_path), authenticator=auth))


def get(c: TestClient, tok: str, path: str = "/alerts") -> int:
    return c.get(path, headers={"Authorization": f"Bearer {tok}"}).status_code


def test_a_valid_jwt_is_accepted_and_roles_come_from_the_claim(jwt_client: TestClient) -> None:
    assert get(jwt_client, token()) == 200
    assert get(jwt_client, token(), "/alerts?view=raw") == 200
    assert get(jwt_client, token(roles=["viewer"]), "/alerts?view=raw") == 403
    assert get(jwt_client, token(roles=["admin"]), "/connectors") == 200
    assert get(jwt_client, token(roles=["something-else"])) == 403  # valid token, no ELLA role
    assert get(jwt_client, token(roles=None)) == 403


@pytest.mark.parametrize(
    "tok",
    [
        token(exp=int(time.time()) - 3600),
        token(aud="someone-else"),
        token(iss="https://evil.example.test"),
        token(OTHER),
        token(sub=None),
        token(exp=None),
        jwt.encode(
            {"iss": ISS, "aud": AUD, "sub": "x", "exp": int(time.time()) + 99}, "k" * 32, "HS256"
        ),
        jwt.encode(
            {"iss": ISS, "aud": AUD, "sub": "x", "exp": int(time.time()) + 99}, None, "none"
        ),
        "not.a.jwt",
        token()[:-4] + "AAAA",
    ],
)
def test_bad_jwts_are_401(jwt_client: TestClient, tok: str) -> None:
    assert get(jwt_client, tok) == 401


def test_jwt_role_claim_can_be_a_string_and_mapped(tmp_path: Path) -> None:
    auth = JwtAuthenticator(
        StaticJwks(jwks(KEY)),
        issuer=ISS,
        audience=AUD,
        role_claim="groups",
        role_map={"aml-analysts": "investigator"},
    )
    c = TestClient(create_app(Settings(data_dir=tmp_path), authenticator=auth))
    assert get(c, token(groups="aml-analysts other")) == 200
    assert get(c, token(groups="other")) == 403


def test_symmetric_algorithms_cannot_be_configured() -> None:
    with pytest.raises(AuthConfigError):
        JwtAuthenticator(StaticJwks(jwks(KEY)), issuer=ISS, audience=AUD, algorithms=("HS256",))


def test_jwt_settings_need_issuer_and_audience(tmp_path: Path) -> None:
    with pytest.raises(AuthConfigError):
        create_app(Settings(data_dir=tmp_path, jwt_jwks_url="https://idp.example.test/jwks"))
    with pytest.raises(AuthConfigError, match="https"):
        create_app(
            Settings(
                data_dir=tmp_path,
                jwt_jwks_url="http://idp.example.test/jwks",
                jwt_issuer=ISS,
                jwt_audience=AUD,
            )
        )


# ---- the connector warning over HTTP -----------------------------------------------------


def make_writable_feed(tmp: Path) -> None:
    from ella_synth import generate

    world = generate(tmp / "synth", 7)
    (world.feed_dir / "tm_alerts.json").chmod(0o666)


def test_write_access_blocks_until_an_admin_acknowledges_and_stays_visible(tmp_path: Path) -> None:
    make_writable_feed(tmp_path)
    app = make_client(tmp_path, "root")  # one service; the caller is chosen per request

    def call(who: str, method: str, path: str, **kw: Any) -> Any:
        return app.request(method, path, headers=hdr(who), **kw)

    status = {c["id"]: c for c in call("viewer", "GET", "/connectors").json()}
    assert status["file-drop"]["state"] == "blocked" and status["file-drop"]["write_access"]
    assert "privileges" not in status["file-drop"]  # the detail is for administrators
    assert status["sql-warehouse"]["state"] == "ok"
    assert call("ann", "POST", "/triage/ALT-0001").status_code == 503
    assert call("viewer", "GET", "/alerts").status_code == 503

    detail = {c["id"]: c for c in call("root", "GET", "/connectors").json()}["file-drop"]
    assert detail["privileges"] == ["write permission bits set on tm_alerts.json"]
    url = "/connectors/file-drop/privilege-acknowledgement"
    body = {"reason": "feed share is writable until the platform team fixes it", "privileges": []}
    assert call("ann", "POST", url, json=body).status_code == 403
    assert call("root", "POST", url, json=body).status_code == 409  # not what the finding lists
    assert (
        call("root", "POST", "/connectors/nope/privilege-acknowledgement", json=body).status_code
        == 404
    )
    body["privileges"] = detail["privileges"]
    r = call("root", "POST", url, json=body)
    assert r.status_code == 200 and r.json()["state"] == "acknowledged"

    assert call("ann", "POST", "/triage/ALT-0001").status_code == 200  # proceeds now
    for who in ("viewer", "ann", "root"):  # and the warning is still on show
        row = {c["id"]: c for c in call(who, "GET", "/connectors").json()}["file-drop"]
        assert row["write_access"] and row["state"] == "acknowledged"
        assert "acknowledged by root on" in row["banner"] and row["expires_at"]
    kinds = audit_kinds(tmp_path)
    assert "connector.privilege_warning" in kinds and "connector.privilege_acknowledged" in kinds
    ev = AuditLog(tmp_path / "store" / "audit.sqlite").events("connector.privilege_acknowledged")[0]
    p = ev["payload"]
    assert p["by"] == "root" and p["reason"] and p["privileges"] and p["expires_at"]


def test_the_acknowledgement_survives_a_restart_and_a_new_privilege_voids_it(
    tmp_path: Path,
) -> None:
    make_writable_feed(tmp_path)
    root = make_client(tmp_path, "root")
    body = {
        "reason": "known and accepted",
        "privileges": ["write permission bits set on tm_alerts.json"],
    }
    assert (
        root.post("/connectors/file-drop/privilege-acknowledgement", json=body).status_code == 200
    )
    restarted = make_client(tmp_path, "ann")
    row = {c["id"]: c for c in restarted.get("/connectors").json()}["file-drop"]
    assert row["state"] == "acknowledged" and "acknowledged by root" in row["banner"]

    (tmp_path / "synth" / "feed" / "watchlist.csv").chmod(0o666)  # a second write path appears
    for c in restarted.app.state.services.connectors.values():  # type: ignore[attr-defined]
        with contextlib.suppress(WriteCapabilityDetected):
            c.recheck()
    row = {c["id"]: c for c in restarted.get("/connectors").json()}["file-drop"]
    assert row["state"] == "blocked"
    assert restarted.post("/triage/ALT-0001").status_code == 503


def test_expired_acknowledgements_stop_covering_the_account(tmp_path: Path) -> None:
    make_writable_feed(tmp_path)
    root = make_client(tmp_path, "root")
    body = {
        "reason": "short lived",
        "privileges": ["write permission bits set on tm_alerts.json"],
        "ttl_days": 1,
    }
    assert (
        root.post("/connectors/file-drop/privilege-acknowledgement", json=body).status_code == 200
    )
    svc = root.app.state.services  # type: ignore[attr-defined]
    ack = svc.gate.store.get("file-drop")
    svc.gate.store.put(ack.model_copy(update={"expires_at": ack.acknowledged_at}))
    with contextlib.suppress(WriteCapabilityDetected):
        svc.connectors["file-drop"].recheck()
    row = {c["id"]: c for c in root.get("/connectors").json()}["file-drop"]
    assert row["state"] == "blocked"


def test_the_spec_in_this_file_matches_the_headers() -> None:
    assert hdr("root")["Authorization"] == "Bearer tok-root"
