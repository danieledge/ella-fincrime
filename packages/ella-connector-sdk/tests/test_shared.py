from __future__ import annotations

import httpx
import pytest
from ella_connector_sdk import (
    EgressDenied,
    EnvFileSecretResolver,
    HttpAuth,
    HttpRequest,
    HttpxTransport,
    ResponseTooLarge,
    Secret,
    SecretError,
    SourceTimeout,
    SsrfPolicy,
    build_auth_headers,
)
from pydantic import ValidationError

CANARY = "hunter2-canary"


def test_secret_masks_itself_everywhere() -> None:
    s = Secret(CANARY)
    for text in (str(s), repr(s), f"{s}", f"{s!r}", "%s" % s):  # noqa: UP031
        assert CANARY not in text
    assert s.scrub(f"token={CANARY}") == "token=***"
    with pytest.raises(TypeError):
        import pickle

        pickle.dumps(s)


def test_resolver_reads_env_and_files_and_never_echoes(tmp_path: object) -> None:
    r = EnvFileSecretResolver({"A": CANARY})
    assert r.resolve("env://A").reveal() == CANARY
    for bad in ("env://MISSING", CANARY, "http://x", "file://relative", "env://a b"):
        with pytest.raises(SecretError) as e:
            r.resolve(bad)
        assert CANARY not in str(e.value)
    with pytest.raises(SecretError, match="disabled"):
        EnvFileSecretResolver({"A": "x"}, allow_env=False).resolve("env://A")


def test_file_reference(tmp_path: pytest.TempPathFactory) -> None:
    from pathlib import Path

    p = Path(str(tmp_path)) / "pw"
    p.write_text(CANARY + "\n", encoding="utf-8")
    assert EnvFileSecretResolver().resolve(f"file://{p}").reveal() == CANARY
    with pytest.raises(SecretError) as e:
        EnvFileSecretResolver().resolve(f"file://{p}.missing")
    assert CANARY not in str(e.value)


def test_auth_config_refuses_literals_without_echo() -> None:
    with pytest.raises(ValidationError) as e:
        HttpAuth(mode="bearer", token_ref=CANARY)
    assert CANARY not in str(e.value) and CANARY not in repr(e.value)
    with pytest.raises(ValidationError):
        HttpAuth(mode="basic", username="u")  # no password reference
    h, secrets = build_auth_headers(
        HttpAuth(mode="api_key", header="X-Key", token_ref="env://K"),
        EnvFileSecretResolver({"K": CANARY}),
    )
    assert h == {"X-Key": CANARY} and CANARY not in repr(secrets)


def test_request_repr_hides_headers_and_body() -> None:
    req = HttpRequest("POST", "https://h/x", {"Authorization": f"Bearer {CANARY}"}, {"s": CANARY})
    assert CANARY not in repr(req)


def policy(*, resolved: list[str], **kw: bool) -> SsrfPolicy:
    return SsrfPolicy(frozenset({"api.example.test"}), resolver=lambda _: resolved, **kw)


@pytest.mark.parametrize(
    "addr",
    [
        "169.254.169.254",
        "169.254.1.1",
        "fe80::1",
        "fd00:ec2::254",
        "::ffff:169.254.169.254",
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",
        "127.0.0.1",
    ],
)
def test_ssrf_blocks_metadata_link_local_unspecified_multicast_and_loopback(addr: str) -> None:
    with pytest.raises(EgressDenied):
        policy(resolved=[addr]).check_host("api.example.test")


def test_ssrf_rules() -> None:
    policy(resolved=["10.1.2.3"]).check_host("api.example.test")  # private is the firm's own
    with pytest.raises(EgressDenied):
        policy(resolved=["10.1.2.3"]).check_host("other.example.test")  # not on the allow-list
    with pytest.raises(EgressDenied):  # one bad address among good ones is enough
        policy(resolved=["10.1.2.3", "169.254.169.254"]).check_host("api.example.test")
    policy(resolved=["127.0.0.1"], allow_loopback=True).check_host("api.example.test")
    # allowing link-local never allows the metadata addresses' siblings by accident
    policy(resolved=["169.254.5.5"], allow_link_local=True).check_host("api.example.test")
    with pytest.raises(EgressDenied):
        SsrfPolicy(frozenset({"127.0.0.1"})).check_host("127.0.0.1")


def transport(handler: object, max_bytes: int = 1000) -> HttpxTransport:
    return HttpxTransport(
        ssrf=policy(resolved=["10.0.0.5"]),
        timeout_s=2,
        max_bytes=max_bytes,
        client=httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=False),  # type: ignore[arg-type]
    )


def test_transport_returns_json_and_lowercased_headers() -> None:
    t = transport(lambda r: httpx.Response(200, json={"a": 1}, headers={"Link": "<x>; rel=next"}))
    resp = t(HttpRequest("GET", "https://api.example.test/x", {}))
    assert resp.status == 200 and resp.body == {"a": 1} and resp.headers["link"] == "<x>; rel=next"


def test_transport_caps_size_refuses_redirects_and_hides_urls() -> None:
    big = transport(lambda r: httpx.Response(200, content=b"x" * 5000))
    with pytest.raises(ResponseTooLarge):
        big(HttpRequest("GET", "https://api.example.test/x", {}))
    redirect = transport(lambda r: httpx.Response(302, headers={"Location": "https://evil.test/"}))
    with pytest.raises(EgressDenied):
        redirect(HttpRequest("GET", "https://api.example.test/x", {}))

    def boom(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"failed for https://api.example.test/x?token={CANARY}")

    with pytest.raises(Exception) as e:
        transport(boom)(HttpRequest("GET", "https://api.example.test/x", {}))
    assert CANARY not in str(e.value)

    def slow(_: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow")

    with pytest.raises(SourceTimeout):
        transport(slow)(HttpRequest("GET", "https://api.example.test/x", {}))


def test_transport_checks_the_host_before_sending() -> None:
    sent: list[int] = []
    t = transport(lambda r: sent.append(1) or httpx.Response(200))
    with pytest.raises(EgressDenied):
        t(HttpRequest("GET", "https://elsewhere.test/x", {}))
    assert sent == []
