"""Envelope encryption for the mapping store.

Three layers, as in docs/privacy-llm-boundary.md section 3.4:

  key-encryption key (KEK)   held by a `KeyProvider`; the store never sees it
  per-case keys              a data key (AES-256-GCM) and a lookup key (HMAC-SHA-256), random,
                             stored only wrapped under the KEK
  token ciphertexts          AES-256-GCM under the case data key, with the case id and the
                             token as associated data, so a row cannot be moved between cases

`LocalKeyProvider` reads KEKs from secret references (`env://NAME` or `file:///path`) through
the connector SDK's resolver. A KMS or transit backend implements the same two calls
(`wrap`, `unwrap`) and the vault does not change.

KEK rotation (runbook in the README): add the new key as current, keep the old one in
`previous`, call `Vault.rotate_kek()`, then drop the old key after the report says every
case was re-wrapped. Data is not re-encrypted; only the small wrapped keys change.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from ella_connector_sdk.secretrefs import EnvFileSecretResolver, Secret, SecretResolver

from .errors import KeyError_

_NONCE = 12


class KeyProvider(Protocol):
    @property
    def current_id(self) -> str: ...

    def wrap(self, plaintext: bytes, aad: bytes) -> tuple[str, bytes]:
        """Return (kek_id, blob) under the current key."""
        ...

    def unwrap(self, kek_id: str, blob: bytes, aad: bytes) -> bytes: ...


def seal(key: bytes, plaintext: bytes, aad: bytes) -> bytes:
    nonce = os.urandom(_NONCE)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def unseal(key: bytes, blob: bytes, aad: bytes) -> bytes:
    try:
        return AESGCM(key).decrypt(blob[:_NONCE], blob[_NONCE:], aad)
    except InvalidTag as e:
        raise KeyError_("authentication failed: wrong key or altered data") from e


def hmac_tag(key: bytes, *parts: str) -> bytes:
    return hmac.new(key, "\0".join(parts).encode("utf-8"), hashlib.sha256).digest()


def parse_kek(secret: Secret) -> tuple[str, bytes]:
    """A KEK secret is `<id>:<base64 of 32 bytes>`. The id is stored with each wrapped key."""
    kid, sep, b64 = secret.reveal().partition(":")
    if not sep or not kid:
        raise KeyError_("a key secret must look like <id>:<base64 key>")
    try:
        key = base64.b64decode(b64, validate=True)
    except ValueError as e:
        raise KeyError_("key secret is not valid base64") from e
    if len(key) != 32:
        raise KeyError_("key secret must decode to 32 bytes")
    return kid, key


@dataclass
class LocalKeyProvider:
    """KEKs held in process memory, read from secret references."""

    _keys: dict[str, bytes]
    _current: str

    @classmethod
    def from_refs(
        cls,
        current: str,
        previous: tuple[str, ...] = (),
        resolver: SecretResolver | None = None,
    ) -> LocalKeyProvider:
        r = resolver or EnvFileSecretResolver()
        cid, ckey = parse_kek(r.resolve(current))
        keys = {cid: ckey}
        for ref in previous:
            pid, pkey = parse_kek(r.resolve(ref))
            keys[pid] = pkey
        return cls(keys, cid)

    @classmethod
    def from_keys(cls, current: Mapping[str, bytes], current_id: str) -> LocalKeyProvider:
        return cls(dict(current), current_id)

    @property
    def current_id(self) -> str:
        return self._current

    def wrap(self, plaintext: bytes, aad: bytes) -> tuple[str, bytes]:
        return self._current, seal(self._keys[self._current], plaintext, aad)

    def unwrap(self, kek_id: str, blob: bytes, aad: bytes) -> bytes:
        key = self._keys.get(kek_id)
        if key is None:
            raise KeyError_(f"key {kek_id!r} is not available to this process")
        return unseal(key, blob, aad)


def new_kek_secret(kid: str) -> str:
    """A fresh KEK in the secret format. For setup scripts and tests; never logged."""
    return f"{kid}:{base64.b64encode(os.urandom(32)).decode()}"
