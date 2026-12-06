"""The admission report: a body, its hash and an HMAC signature over the hash.

The signature proves the stored report is the one the harness produced, with a key the model
provider and the operators of the model endpoint do not hold. It is not a public-key
signature: whoever holds the key can sign, so the key lives in the platform's secret store and
only the harness process and the registry read it. A deployment may swap in an asymmetric
scheme later without changing the report body.
"""

from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Any

from ella_domain import canonical_json, sha256_hex

HARNESS_VERSION = "admission/v1"


def sign_body(body: dict[str, Any], key: bytes) -> tuple[str, str]:
    digest = sha256_hex(canonical_json(body))
    return digest, hmac.new(key, digest.encode(), hashlib.sha256).hexdigest()


def verify(body: dict[str, Any], body_sha256: str, signature: str, key: bytes) -> bool:
    digest = sha256_hex(canonical_json(body))
    good = hmac.new(key, digest.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(digest, body_sha256) and hmac.compare_digest(good, signature)


@dataclass(frozen=True)
class AdmissionReport:
    report_id: str
    body: dict[str, Any]
    body_sha256: str
    signature: str
    key_id: str

    @property
    def passed(self) -> bool:
        return bool(self.body.get("passed"))
