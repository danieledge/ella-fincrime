"""UrlJwks: unknown key ids cannot be used to make the service hammer the identity provider."""

from __future__ import annotations

from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from ella_api.auth import AuthError, UrlJwks
from jwt.algorithms import RSAAlgorithm

KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def jwks(key: Any, kid: str = "k1") -> dict[str, Any]:
    jwk = RSAAlgorithm.to_jwk(key.public_key(), as_dict=True)
    return {"keys": [{**jwk, "kid": kid, "use": "sig", "alg": "RS256"}]}


URL = "https://idp.example.test/jwks"


class Rig:
    def __init__(self, doc: dict[str, Any] | Exception) -> None:
        self.doc = doc
        self.fetches = 0
        self.now = 1000.0

    def fetch(self) -> dict[str, Any]:
        self.fetches += 1
        if isinstance(self.doc, Exception):
            raise self.doc
        return self.doc

    def make(self, **kw: Any) -> UrlJwks:
        return UrlJwks(URL, fetch=self.fetch, clock=lambda: self.now, min_refetch_s=45, **kw)


def test_burst_of_unknown_kids_causes_one_fetch() -> None:
    r = Rig(jwks(KEY))
    j = r.make()
    for i in range(1000):
        with pytest.raises(AuthError):
            j.key_for(f"random-{i}")
    assert r.fetches == 1
    assert j.key_for("k1") is not None and r.fetches == 1


def test_rotation_is_picked_up_after_the_window() -> None:
    r = Rig(jwks(KEY))
    j = r.make()
    j.key_for("k1")
    r.doc = jwks(OTHER, kid="k2")
    with pytest.raises(AuthError):  # inside the window: refused from the cache, no fetch
        j.key_for("k2")
    assert r.fetches == 1
    r.now += 46
    assert j.key_for("k2") is not None
    assert r.fetches == 2


def test_fetch_failure_keeps_cached_keys_and_backs_off() -> None:
    r = Rig(jwks(KEY))
    j = r.make()
    j.key_for("k1")
    r.doc = httpx.ConnectError("down")
    r.now += 46
    with pytest.raises(AuthError):
        j.key_for("nope")
    assert r.fetches == 2
    for _ in range(50):  # backed off after the failure
        with pytest.raises(AuthError):
            j.key_for("nope")
    assert r.fetches == 2
    assert j.key_for("k1") is not None  # the good key set survived


def test_failed_first_load_is_backed_off() -> None:
    r = Rig(httpx.ConnectError("down"))
    j = r.make()
    for _ in range(20):
        with pytest.raises(AuthError):
            j.key_for("k1")
    assert r.fetches == 1


@pytest.mark.parametrize("kid", ["", "a b", "x" * 129, "k1;drop", "../etc", "k\n1", "é"])
def test_malformed_kid_is_rejected_without_a_fetch(kid: str) -> None:
    r = Rig(jwks(KEY))
    j = r.make()
    with pytest.raises(AuthError, match="malformed"):
        j.key_for(kid)
    assert r.fetches == 0


def test_normal_ttl_refresh_still_happens() -> None:
    r = Rig(jwks(KEY))
    j = r.make(ttl_s=600)
    j.key_for("k1")
    r.now += 601
    j.key_for("k1")
    assert r.fetches == 2
