"""Connector registry. Connector packages announce themselves under the `ella.connectors`
entry-point group, each with a `create_connector(config, *, audit, ...)` factory."""

from __future__ import annotations

from importlib.metadata import entry_points
from typing import Any

from ella_connector_sdk import ReadOnlyConnector


def available() -> list[str]:
    return sorted(ep.name for ep in entry_points(group="ella.connectors"))


def create(name: str, config: dict[str, Any], **kwargs: Any) -> ReadOnlyConnector:
    for ep in entry_points(group="ella.connectors", name=name):
        connector: ReadOnlyConnector = ep.load()(config, **kwargs)
        return connector
    raise KeyError(f"no connector registered as {name!r}; have {available()}")
