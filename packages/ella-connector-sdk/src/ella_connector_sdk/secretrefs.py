"""Secret references and the resolver port.

Connector configuration holds references, never values. A reference is a URI:
`env://NAME` reads an environment variable, `file:///path` reads a file (a mounted secret).
Anything else is refused, and the refusal never repeats what was submitted, so a literal
password pasted into a config field does not end up in an error message or a log.

`Secret` holds the value and masks itself in str, repr, JSON and format output. The only way
to get the value back is `reveal()`, which only the code that builds an auth header calls.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Annotated, Any, Protocol, runtime_checkable

from pydantic import AfterValidator

from .errors import ConnectorError

MASK = "***"
_ENV = re.compile(r"^env://([A-Za-z_][A-Za-z0-9_]{0,127})$")
_FILE = re.compile(r"^file://(/[^\0\s]{1,512})$")


class SecretError(ConnectorError):
    """A reference is malformed or cannot be resolved. The message never contains a value."""


class Secret:
    __slots__ = ("_value",)

    def __init__(self, value: str) -> None:
        self._value = value

    def reveal(self) -> str:
        return self._value

    def scrub(self, text: str) -> str:
        """Replace the value in `text` with a mask. Used on anything that might be logged."""
        return text.replace(self._value, MASK) if self._value else text

    def __repr__(self) -> str:
        return f"Secret({MASK})"

    def __str__(self) -> str:
        return MASK

    def __format__(self, spec: str) -> str:
        return MASK

    def __reduce__(self) -> Any:
        raise TypeError("Secret cannot be pickled")

    def __bool__(self) -> bool:
        return bool(self._value)


def _check_ref(v: str) -> str:
    if not (_ENV.match(v) or _FILE.match(v)):
        raise ValueError("must be a secret reference: env://NAME or file:///absolute/path")
    return v


SecretRefStr = Annotated[str, AfterValidator(_check_ref)]


@runtime_checkable
class SecretResolver(Protocol):
    def resolve(self, ref: str) -> Secret: ...


class EnvFileSecretResolver:
    """Resolves env:// and file:// references. Production backends implement the same port."""

    def __init__(self, environ: dict[str, str] | None = None, *, allow_env: bool = True) -> None:
        self._environ = os.environ if environ is None else environ
        self._allow_env = allow_env

    def resolve(self, ref: str) -> Secret:
        m = _ENV.match(ref)
        if m:
            if not self._allow_env:
                raise SecretError("env:// references are disabled in this deployment mode")
            value = self._environ.get(m.group(1))
            if not value:
                raise SecretError(f"environment variable {m.group(1)} is not set")
            return Secret(value)
        m = _FILE.match(ref)
        if m:
            path = Path(m.group(1))
            try:
                value = path.read_text(encoding="utf-8").rstrip("\r\n")
            except OSError as e:
                raise SecretError(f"cannot read secret file {path.name}") from e
            if not value:
                raise SecretError(f"secret file {path.name} is empty")
            return Secret(value)
        raise SecretError("not a secret reference")
