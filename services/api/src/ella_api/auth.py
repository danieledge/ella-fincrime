"""Authentication and roles.

Every route except the liveness probe depends on `current_principal`, which fails closed:
no credentials is 401, a bad token is 401, and a valid token with no ELLA role is 403.

`Authenticator` is the seam. Two implementations ship: static bearer tokens held as SHA-256
digests in an environment variable (for a single-user or evaluation deployment), and JWT
validation against a JWKS (for an OIDC provider). Roles are ordered: viewer < investigator <
admin.
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import sys
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import jwt
from fastapi import HTTPException, Request
from jwt import PyJWKSet

log = logging.getLogger("ella.auth")

ROLES = ("viewer", "investigator", "admin")
_RANK = {r: i for i, r in enumerate(ROLES)}


class AuthError(Exception):
    """Credentials are missing or invalid. Never carries the credential."""


class AuthConfigError(RuntimeError):
    """The service has no usable authentication configured."""


@dataclass(frozen=True)
class Principal:
    subject: str
    roles: frozenset[str]

    def at_least(self, role: str) -> bool:
        need = _RANK[role]
        return any(_RANK.get(r, -1) >= need for r in self.roles)

    @property
    def is_admin(self) -> bool:
        return "admin" in self.roles


class Authenticator(Protocol):
    def authenticate(self, token: str) -> Principal: ...


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class StaticTokenAuthenticator:
    """Entries are `subject:role:sha256hex`, comma separated. The tokens themselves are not stored.

    Every entry is compared on every call, in constant time, so timing does not reveal which
    entry matched or how close a guess was.
    """

    def __init__(self, spec: str) -> None:
        self._entries: list[tuple[str, frozenset[str], bytes]] = []
        for raw in filter(None, (p.strip() for p in spec.split(","))):
            parts = raw.split(":")
            if len(parts) != 3 or parts[1] not in _RANK or len(parts[2]) != 64:
                raise AuthConfigError("ELLA_API_TOKENS entries are subject:role:sha256hex")
            try:
                digest = bytes.fromhex(parts[2])
            except ValueError as e:
                raise AuthConfigError("ELLA_API_TOKENS entries are subject:role:sha256hex") from e
            self._entries.append((parts[0], frozenset({parts[1]}), digest))
        if not self._entries:
            raise AuthConfigError("no API tokens configured")

    def authenticate(self, token: str) -> Principal:
        presented = hashlib.sha256(token.encode("utf-8")).digest()
        found: Principal | None = None
        for subject, roles, digest in self._entries:
            if hmac.compare_digest(presented, digest) and found is None:
                found = Principal(subject, roles)
        if found is None:
            raise AuthError("invalid token")
        return found


class JwksSource(Protocol):
    def key_for(self, kid: str | None) -> Any: ...


class StaticJwks:
    def __init__(self, jwks: dict[str, Any]) -> None:
        self._set = PyJWKSet.from_dict(jwks)

    def key_for(self, kid: str | None) -> Any:
        keys = [k for k in self._set.keys if kid is None or k.key_id == kid]
        if len(keys) != 1:
            raise AuthError("no matching signing key")
        return keys[0].key


class UrlJwks:
    """JWKS fetched over https and cached. A key id that is not in the cache forces one refetch."""

    def __init__(self, url: str, *, ttl_s: float = 600, timeout_s: float = 5) -> None:
        if not url.startswith("https://"):
            raise AuthConfigError("the JWKS URL must be https")
        self._url, self._ttl, self._timeout = url, ttl_s, timeout_s
        self._cached: StaticJwks | None = None
        self._at = 0.0

    def key_for(self, kid: str | None) -> Any:
        for force in (False, True):
            if self._cached is None or force or time.monotonic() - self._at > self._ttl:
                try:
                    r = httpx.get(self._url, timeout=self._timeout, follow_redirects=False)
                    r.raise_for_status()
                    self._cached, self._at = StaticJwks(r.json()), time.monotonic()
                except (httpx.HTTPError, ValueError, jwt.PyJWTError) as e:
                    raise AuthError("signing keys unavailable") from e
            try:
                return self._cached.key_for(kid)
            except AuthError:
                if force:
                    raise
        raise AuthError("no matching signing key")


class JwtAuthenticator:
    """Validates a signed JWT: signature, issuer, audience, expiry. Asymmetric algorithms only."""

    def __init__(
        self,
        jwks: JwksSource,
        *,
        issuer: str,
        audience: str,
        role_claim: str = "roles",
        role_map: dict[str, str] | None = None,
        algorithms: tuple[str, ...] = ("RS256", "ES256"),
        leeway_s: int = 30,
    ) -> None:
        if not set(algorithms) <= {"RS256", "RS384", "RS512", "ES256", "ES384", "PS256"}:
            raise AuthConfigError("only asymmetric JWT algorithms are allowed")
        self._jwks, self._iss, self._aud = jwks, issuer, audience
        self._claim, self._map = role_claim, role_map or {r: r for r in ROLES}
        self._algs, self._leeway = list(algorithms), leeway_s

    def authenticate(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") not in self._algs:
                raise AuthError("algorithm not allowed")
            claims = jwt.decode(
                token,
                self._jwks.key_for(header.get("kid")),
                algorithms=self._algs,
                audience=self._aud,
                issuer=self._iss,
                leeway=self._leeway,
                options={"require": ["exp", "iss", "aud", "sub"]},
            )
        except jwt.PyJWTError as e:
            raise AuthError("invalid token") from e
        raw = claims.get(self._claim, [])
        names = raw.split() if isinstance(raw, str) else [x for x in raw if isinstance(x, str)]
        roles = frozenset(self._map[n] for n in names if n in self._map)
        return Principal(str(claims["sub"]), roles)


class InsecureDevAuthenticator:
    """Accepts any request as an admin. Only built when ELLA_INSECURE_DEV=1."""

    def authenticate(self, token: str) -> Principal:
        return Principal("dev", frozenset({"admin"}))


def current_principal(request: Request) -> Principal:
    """FastAPI dependency. Fails closed."""
    auth: Authenticator = request.app.state.authenticator
    if isinstance(auth, InsecureDevAuthenticator):
        return auth.authenticate("")
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "bearer token required", headers={"WWW-Authenticate": "Bearer"})
    try:
        principal = auth.authenticate(token.strip())
    except AuthError:
        raise HTTPException(
            401, "invalid credentials", headers={"WWW-Authenticate": "Bearer"}
        ) from None
    if not principal.roles & set(ROLES):
        raise HTTPException(403, "no ELLA role granted")
    request.state.principal = principal
    return principal


class RequireRole:
    """Dependency factory: `Depends(RequireRole("investigator"))`."""

    def __init__(self, role: str) -> None:
        if role not in _RANK:
            raise ValueError(role)
        self.role = role

    def __call__(self, request: Request) -> Principal:
        principal = current_principal(request)
        if not principal.at_least(self.role):
            audit = request.app.state.services.audit
            audit.record(
                "auth.forbidden",
                {"subject": principal.subject, "needs": self.role, "path": request.url.path},
            )
            raise HTTPException(403, f"{self.role} role required")
        return principal


def build_authenticator(
    *,
    tokens: str,
    jwt_issuer: str | None,
    jwt_audience: str | None,
    jwt_jwks_url: str | None,
    jwt_role_claim: str,
    insecure_dev: bool,
) -> Authenticator:
    """Pick the configured authenticator, or refuse to start."""
    chosen: Authenticator | None = None
    if jwt_jwks_url:
        if not (jwt_issuer and jwt_audience):
            raise AuthConfigError("JWT auth needs ELLA_JWT_ISSUER and ELLA_JWT_AUDIENCE")
        chosen = JwtAuthenticator(
            UrlJwks(jwt_jwks_url),
            issuer=jwt_issuer,
            audience=jwt_audience,
            role_claim=jwt_role_claim,
        )
    elif tokens.strip():
        chosen = StaticTokenAuthenticator(tokens)
    if chosen is not None:
        return chosen
    if insecure_dev:
        log.critical(
            "ELLA_INSECURE_DEV=1: authentication is OFF and every caller is an administrator. "
            "Never use this with real data."
        )
        print("WARNING: ELLA_INSECURE_DEV=1, authentication is off", file=sys.stderr)
        return InsecureDevAuthenticator()
    raise AuthConfigError(
        "no authentication configured: set ELLA_API_TOKENS or ELLA_JWT_*; "
        "ELLA_INSECURE_DEV=1 disables auth for local development only"
    )


if __name__ == "__main__":  # python -m ella_api.auth: print the digest of a token read from stdin
    print(hash_token(sys.stdin.readline().strip()))
