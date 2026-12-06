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
import re
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

import httpx
import jwt
from fastapi import HTTPException, Request
from jwt import PyJWKSet

log = logging.getLogger("ella.auth")

ROLES = ("viewer", "investigator", "admin")
# Not part of the ladder: a person who may approve shared business concepts. Held alongside a rank.
APPROVER = "approver"
ALL_ROLES = (*ROLES, APPROVER)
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

    @property
    def is_approver(self) -> bool:
        return APPROVER in self.roles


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
            roles = frozenset(parts[1].split("+")) if len(parts) == 3 else frozenset()
            if len(parts) != 3 or not roles or not roles <= set(ALL_ROLES) or len(parts[2]) != 64:
                raise AuthConfigError("ELLA_API_TOKENS entries are subject:role[+role]:sha256hex")
            try:
                digest = bytes.fromhex(parts[2])
            except ValueError as e:
                raise AuthConfigError("ELLA_API_TOKENS entries are subject:role:sha256hex") from e
            self._entries.append((parts[0], roles, digest))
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


_KID_SHAPE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")


class UrlJwks:
    """JWKS fetched over https and cached.

    An unknown key id may force a refetch (key rotation), but at most one fetch per
    `min_refetch_s`, and never more than one at a time. Inside that window an unknown kid is
    refused from the cache. A failed fetch keeps the last good key set and is backed off too, but
    only up to `max_stale_s` after the last good fetch. Past that, keys are refused rather than
    trusted forever, so a revoked key stops working once the identity provider has been
    unreachable for that long.
    """

    def __init__(
        self,
        url: str,
        *,
        ttl_s: float = 600,
        timeout_s: float = 5,
        min_refetch_s: float = 45,
        max_stale_s: float | None = None,
        fetch: Callable[[], dict[str, Any]] | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not url.startswith("https://"):
            raise AuthConfigError("the JWKS URL must be https")
        self._url, self._ttl, self._timeout = url, ttl_s, timeout_s
        self._min = min_refetch_s
        self._max_stale = max_stale_s if max_stale_s is not None else ttl_s * 3
        if self._max_stale < ttl_s:
            raise AuthConfigError("the JWKS maximum age cannot be shorter than its refresh time")
        self._fetch_fn = fetch or self._http_fetch
        self._clock = clock
        self._cached: StaticJwks | None = None
        self._at = 0.0  # last successful fetch
        self._last_attempt: float | None = None  # last fetch attempt, success or not
        self._lock = threading.Lock()

    def _http_fetch(self) -> dict[str, Any]:
        r = httpx.get(self._url, timeout=self._timeout, follow_redirects=False)
        r.raise_for_status()
        data = r.json()
        if not isinstance(data, dict):
            raise ValueError("JWKS is not an object")
        return data

    def _refresh(self, *, forced: bool) -> None:
        """Fetch at most once per window. Callers that lose the race use whatever is cached."""
        if not self._lock.acquire(blocking=False):
            return
        try:
            now = self._clock()
            fresh_enough = self._cached is not None and now - self._at <= self._ttl
            recent = self._last_attempt is not None and now - self._last_attempt < self._min
            if recent or (fresh_enough and not forced):
                return
            self._last_attempt = now
            try:
                self._cached, self._at = StaticJwks(self._fetch_fn()), now
            except (httpx.HTTPError, ValueError, jwt.PyJWTError):
                log.warning("JWKS fetch failed; keeping the cached keys")
        finally:
            self._lock.release()

    def key_for(self, kid: str | None) -> Any:
        if kid is not None and not _KID_SHAPE.match(kid):
            raise AuthError("malformed key id")
        self._refresh(forced=False)  # normal TTL refresh, and the first load
        cached = self._usable()
        try:
            return cached.key_for(kid)
        except AuthError:
            self._refresh(forced=True)  # rotation; rate limited, so random kids cost nothing
            return self._usable().key_for(kid)

    def _usable(self) -> StaticJwks:
        """The cached key set, unless there is none or it is older than the hard maximum."""
        cached = self._cached
        if cached is None or self._clock() - self._at > self._max_stale:
            raise AuthError("signing keys unavailable")
        return cached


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
        self._claim, self._map = role_claim, role_map or {r: r for r in ALL_ROLES}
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
    if not principal.roles & set(ALL_ROLES):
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
    jwks_max_stale_s: float | None = None,
) -> Authenticator:
    """Pick the configured authenticator, or refuse to start."""
    chosen: Authenticator | None = None
    if jwt_jwks_url:
        if not (jwt_issuer and jwt_audience):
            raise AuthConfigError("JWT auth needs ELLA_JWT_ISSUER and ELLA_JWT_AUDIENCE")
        chosen = JwtAuthenticator(
            UrlJwks(jwt_jwks_url, max_stale_s=jwks_max_stale_s),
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
