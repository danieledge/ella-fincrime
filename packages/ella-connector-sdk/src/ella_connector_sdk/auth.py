"""Authentication settings shared by the HTTP connectors.

Every credential field is a secret reference. `hide_input_in_errors` keeps submitted values
out of validation errors, so a literal pasted into the wrong field is not echoed back.
"""

from __future__ import annotations

import base64
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator

from .secretrefs import Secret, SecretRefStr, SecretResolver


class HttpAuth(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)

    mode: Literal["none", "basic", "bearer", "api_key", "es_api_key"] = "none"
    username: str | None = None  # not a secret
    password_ref: SecretRefStr | None = None
    token_ref: SecretRefStr | None = None
    header: str = "X-API-Key"  # api_key mode only

    @model_validator(mode="after")
    def _complete(self) -> HttpAuth:
        need = {
            "none": (),
            "basic": ("username", "password_ref"),
            "bearer": ("token_ref",),
            "api_key": ("token_ref",),
            "es_api_key": ("token_ref",),
        }[self.mode]
        missing = [n for n in need if not getattr(self, n)]
        if missing:
            raise ValueError(f"auth mode {self.mode} needs {', '.join(missing)}")
        if self.mode == "api_key" and self.header.lower() in {"host", "content-length", "cookie"}:
            raise ValueError("header name not allowed")
        return self


def build_auth_headers(
    auth: HttpAuth, resolver: SecretResolver
) -> tuple[dict[str, str], list[Secret]]:
    """Return the headers and every secret used, so the caller can scrub text with them."""
    if auth.mode == "none":
        return {}, []
    if auth.mode == "basic":
        pw = resolver.resolve(auth.password_ref or "")
        raw = base64.b64encode(f"{auth.username or ''}:{pw.reveal()}".encode()).decode()
        return {"Authorization": f"Basic {raw}"}, [pw, Secret(raw)]
    tok = resolver.resolve(auth.token_ref or "")
    if auth.mode == "bearer":
        return {"Authorization": f"Bearer {tok.reveal()}"}, [tok]
    if auth.mode == "es_api_key":
        return {"Authorization": f"ApiKey {tok.reveal()}"}, [tok]
    return {auth.header: tok.reveal()}, [tok]
