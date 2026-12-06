"""The one real HTTP transport. Built on httpx, plugged into `ReadOnlyHttpClient`.

It adds what the egress guard does not cover: TLS verification (on by default), a timeout,
a cap on response size, no redirect following, and the SSRF checks. Errors from httpx are
re-raised without their text because that text can contain the URL.
"""

from __future__ import annotations

import json
from typing import Any
from urllib.parse import urlsplit

import httpx

from .egress import HttpRequest, HttpResponse
from .errors import ConnectorError, EgressDenied, SourceTimeout
from .netguard import SsrfPolicy


class ResponseTooLarge(ConnectorError):
    pass


class HttpxTransport:
    def __init__(
        self,
        *,
        ssrf: SsrfPolicy,
        timeout_s: float,
        max_bytes: int,
        verify: bool | str = True,
        client: httpx.Client | None = None,
    ) -> None:
        self._ssrf = ssrf
        self._max = max_bytes
        self._client = client or httpx.Client(
            timeout=timeout_s, verify=verify, follow_redirects=False, trust_env=False
        )

    def __call__(self, req: HttpRequest) -> HttpResponse:
        host = urlsplit(req.url).hostname or ""
        self._ssrf.check_host(host)
        headers = dict(req.headers)
        content: bytes | None = None
        if isinstance(req.body, str):
            content = req.body.encode("utf-8")
        elif req.body is not None:
            content = json.dumps(req.body, separators=(",", ":")).encode("utf-8")
            headers.setdefault("Content-Type", "application/json")
        headers.setdefault("Accept", "application/json")
        try:
            with self._client.stream(req.method, req.url, headers=headers, content=content) as resp:
                if 300 <= resp.status_code < 400:
                    raise EgressDenied("redirects are not followed")
                chunks: list[bytes] = []
                size = 0
                for chunk in resp.iter_bytes():
                    size += len(chunk)
                    if size > self._max:
                        raise ResponseTooLarge("response exceeded the size cap")
                    chunks.append(chunk)
                out_headers = {k.lower(): v for k, v in resp.headers.items()}
                status = resp.status_code
        except httpx.TimeoutException as e:
            raise SourceTimeout("request timed out") from e
        except httpx.HTTPError as e:
            raise ConnectorError(f"transport error: {type(e).__name__}") from None
        return HttpResponse(status, _decode(b"".join(chunks), out_headers), out_headers)

    def close(self) -> None:
        self._client.close()


def _decode(raw: bytes, headers: dict[str, str]) -> Any:
    if not raw:
        return None
    text = raw.decode("utf-8", errors="replace")
    ctype = headers.get("content-type", "")
    if "json" in ctype or text[:1] in "{[":
        try:
            return json.loads(text)
        except ValueError:
            return text
    return text
