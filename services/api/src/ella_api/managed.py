"""Keeps a connector manageable while its write-access warning is unacknowledged.

A connector that refuses to construct would take the whole service down, and then an
administrator could not acknowledge anything through the API. This wrapper holds the factory,
reports a blocked status, fails every verb closed, and retries construction on `recheck`.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from ella_connector_sdk import (
    AggregateRequest,
    ConnectorResult,
    DatasetDescription,
    GetRequest,
    PrivilegeStatus,
    ReadOnlyConnector,
    SearchRequest,
    WriteCapabilityDetected,
    blocked_status,
)


class ManagedConnector:
    def __init__(self, factory: Callable[[], ReadOnlyConnector]) -> None:
        self._factory = factory
        self._inner: ReadOnlyConnector | None = None
        self._blocked = PrivilegeStatus(state="blocked", write_access=True)
        self._connect()

    def _connect(self) -> None:
        try:
            self._inner = self._factory()
        except WriteCapabilityDetected as e:
            self._inner = None
            self._blocked = (
                blocked_status(e.finding)
                if e.finding is not None
                else PrivilegeStatus(
                    state="blocked",
                    write_access=True,
                    privileges=tuple(e.findings),
                    banner="account has write access and is not acknowledged",
                )
            )

    def _need(self) -> ReadOnlyConnector:
        if self._inner is None:
            raise WriteCapabilityDetected(list(self._blocked.privileges))
        return self._inner

    @property
    def manifest(self) -> Any:
        return self._need().manifest

    @property
    def status(self) -> PrivilegeStatus:
        return self._inner.status if self._inner is not None else self._blocked

    def recheck(self) -> PrivilegeStatus:
        if self._inner is not None:
            result: PrivilegeStatus = self._inner.recheck()
            return result
        self._connect()
        if self._inner is None:
            raise WriteCapabilityDetected(list(self._blocked.privileges))
        return self._inner.status

    def describe(self, dataset: str) -> DatasetDescription:
        return self._need().describe(dataset)

    def search(self, request: SearchRequest) -> ConnectorResult:
        return self._need().search(request)

    def get(self, request: GetRequest) -> ConnectorResult:
        return self._need().get(request)

    def aggregate(self, request: AggregateRequest) -> ConnectorResult:
        return self._need().aggregate(request)

    def dispose(self) -> None:
        if self._inner is not None:
            self._inner.dispose()
