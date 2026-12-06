"""Credentials for providers: secret references only, and redaction of anything that is logged.

A key is never a string in configuration. Configuration holds a reference (`env://NAME` or
`file:///path`, the connector SDK's mechanism) and `resolve_key` returns a `Secret` that masks
itself in str, repr and format output. `Redactor` removes the key value, and anything shaped
like an API key or bearer token, from text before it goes into an exception or a log line.
"""

from __future__ import annotations

import re

from ella_connector_sdk.secretrefs import EnvFileSecretResolver, Secret, SecretError, SecretResolver

from .errors import ConfigError

_KEYSHAPES = re.compile(
    r"(?i)\b(?:sk|pk|rk)-[A-Za-z0-9_\-]{8,}|\bBearer\s+[A-Za-z0-9._~+/=\-]{8,}|"
    r"x-api-key['\":\s=]+[A-Za-z0-9._\-]{8,}|\bsk-ant-[A-Za-z0-9_\-]{6,}"
)


def resolve_key(ref: str, resolver: SecretResolver | None = None) -> Secret:
    try:
        return (resolver or EnvFileSecretResolver()).resolve(ref)
    except SecretError as e:
        raise ConfigError(f"cannot resolve credential reference: {e}") from None


class Redactor:
    def __init__(self, secrets: list[Secret] | None = None) -> None:
        self._secrets: list[Secret] = list(secrets or [])

    def add(self, *secrets: Secret) -> None:
        self._secrets.extend(secrets)

    def __call__(self, text: str) -> str:
        for s in self._secrets:
            text = s.scrub(text)
            # also the value as a header might have been split or quoted
        return _KEYSHAPES.sub("***", text)
