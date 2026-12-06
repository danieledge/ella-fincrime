"""HTTP transport shared by the adapters: timeouts, retry with backoff, cancellation.

Retried: connection errors, timeouts, and status 408, 409, 425, 429, 500, 502, 503, 504, 529.
`Retry-After` is honoured up to `max_delay_s`. Anything else (400, 401, 403, 404, 422) fails at
once. Streaming calls are retried only until the first byte arrives; a stream that breaks
half-way is an error, because replaying it could duplicate text or tool calls.

Errors carry the status and a redacted, truncated body. They are raised `from None`: the
httpx exception holds the request and its headers, which hold the key.
"""

from __future__ import annotations

import contextlib
import json
import logging
import random
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Any

import httpx

from .credentials import Redactor
from .errors import Cancelled, ProviderError
from .port import CancelToken

log = logging.getLogger("ella.llm")
RETRY_STATUS = frozenset({408, 409, 425, 429, 500, 502, 503, 504, 529})


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    base_delay_s: float = 0.5
    max_delay_s: float = 20.0
    jitter: float = 0.25  # fraction of the delay


@dataclass(frozen=True)
class Timeouts:
    connect_s: float = 10.0
    read_s: float = 120.0


DEFAULT_TIMEOUTS = Timeouts()
DEFAULT_RETRY = RetryPolicy()


class Transport:
    def __init__(
        self,
        *,
        base_url: str,
        headers: Callable[[], dict[str, str]],
        redact: Redactor,
        timeouts: Timeouts = DEFAULT_TIMEOUTS,
        retry: RetryPolicy = DEFAULT_RETRY,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._headers = headers
        self._redact = redact
        self._timeouts = timeouts
        self._retry = retry
        self._client = client or httpx.Client()
        self._sleep = sleep
        self._rng = rng or random.Random()  # noqa: S311  jitter only
        self.attempts = 0

    @property
    def host(self) -> str:
        return httpx.URL(self._base).host

    def _timeout(self, override: float | None) -> httpx.Timeout:
        read = override if override is not None else self._timeouts.read_s
        return httpx.Timeout(read, connect=self._timeouts.connect_s)

    def _delay(self, attempt: int, retry_after: str | None) -> float:
        d = self._retry.base_delay_s * (2 ** (attempt - 1))
        if retry_after:
            with contextlib.suppress(ValueError):
                d = max(d, float(retry_after))
        d = min(d, self._retry.max_delay_s)
        return float(d * (1 + self._rng.uniform(-self._retry.jitter, self._retry.jitter)))

    def _wait(self, delay: float, cancel: CancelToken | None) -> None:
        if cancel is not None:
            if cancel.wait(delay):
                raise Cancelled("cancelled while waiting to retry")
        elif self._sleep is not None:
            self._sleep(delay)
        else:
            time.sleep(delay)

    def _fail(self, resp: httpx.Response | None, exc: Exception | None) -> ProviderError:
        if resp is not None:
            try:
                body = resp.read().decode("utf-8", "replace") if not resp.is_closed else resp.text
            except httpx.HTTPError:
                body = ""
            msg = f"provider returned {resp.status_code}: {self._redact(body)[:300]}"
            return ProviderError(
                msg, status=resp.status_code, retryable=resp.status_code in RETRY_STATUS
            )
        kind = type(exc).__name__ if exc else "error"
        return ProviderError(f"could not reach the provider ({kind})", retryable=True)

    def _send(
        self,
        path: str,
        body: dict[str, Any],
        cancel: CancelToken | None,
        timeout_s: float | None,
        stream: bool,
    ) -> tuple[httpx.Response, int]:
        last: ProviderError | None = None
        for attempt in range(1, self._retry.max_attempts + 1):
            if cancel is not None and cancel.cancelled:
                raise Cancelled("cancelled before sending")
            self.attempts += 1
            retry_after: str | None = None
            try:
                req = self._client.build_request(
                    "POST", self._base + path, content=json.dumps(body),
                    headers={"content-type": "application/json", **self._headers()},
                    timeout=self._timeout(timeout_s),
                )  # fmt: skip
                resp = self._client.send(req, stream=stream)
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last = self._fail(None, e)
                log.debug("provider call failed (%s), attempt %d", type(e).__name__, attempt)
            else:
                if resp.status_code < 400:
                    return resp, attempt
                retry_after = resp.headers.get("retry-after")
                last = self._fail(resp, None)
                resp.close()
                log.debug("provider returned %d, attempt %d", resp.status_code, attempt)
                if not last.retryable:
                    raise last from None
            if attempt < self._retry.max_attempts:
                self._wait(self._delay(attempt, retry_after), cancel)
        assert last is not None  # noqa: S101
        raise last from None

    def post_json(
        self,
        path: str,
        body: dict[str, Any],
        *,
        cancel: CancelToken | None = None,
        timeout_s: float | None = None,
    ) -> tuple[dict[str, Any], httpx.Headers, int]:
        resp, attempts = self._send(path, body, cancel, timeout_s, stream=False)
        try:
            data = resp.json()
        except ValueError:
            raise ProviderError("provider returned a body that is not JSON") from None
        finally:
            resp.close()
        if not isinstance(data, dict):
            raise ProviderError("provider returned JSON that is not an object")
        return data, resp.headers, attempts

    def post_stream(
        self,
        path: str,
        body: dict[str, Any],
        *,
        cancel: CancelToken | None = None,
        timeout_s: float | None = None,
    ) -> Iterator[tuple[str, str]]:
        """Yield (event, data) pairs from a server-sent-events response."""
        resp, _ = self._send(path, body, cancel, timeout_s, stream=True)
        event = ""
        try:
            for raw in resp.iter_lines():
                if cancel is not None and cancel.cancelled:
                    raise Cancelled("cancelled while streaming")
                line = raw.strip()
                if not line:
                    event = ""
                    continue
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif line.startswith("data:"):
                    yield event, line[5:].strip()
        except httpx.HTTPError:
            raise ProviderError("the stream broke before it finished", retryable=False) from None
        finally:
            resp.close()


def get_json(t: Transport, path: str, *, timeout_s: float = 10.0) -> dict[str, Any] | None:
    """One GET, no retries, None on any failure. For optional metadata lookups."""
    try:
        resp = t._client.get(t._base + path, headers=t._headers(), timeout=timeout_s)
        if resp.status_code != 200:
            return None
        data = resp.json()
    except (httpx.HTTPError, ValueError):
        return None
    return data if isinstance(data, dict) else None
