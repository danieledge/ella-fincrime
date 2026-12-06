"""Read-only connector SDK: protocol, manifest, SQL validator, read-only sessions, egress guard."""

from .conformance import check_instance, check_interface, protocol_members, public_interface
from .egress import EgressPolicy, HttpRequest, HttpResponse, ReadOnlyHttpClient
from .errors import (
    ConnectorError,
    EgressDenied,
    InvalidRequest,
    ReadOnlyViolation,
    SourceTimeout,
    SqlRejected,
    UnknownDataset,
    WriteCapabilityDetected,
)
from .manifest import EgressRule, Limits, Manifest
from .protocol import (
    LIFECYCLE,
    VERBS,
    AggregateRequest,
    Column,
    ConnectorResult,
    DatasetDescription,
    Filter,
    GetRequest,
    Metric,
    ReadOnlyConnector,
    SearchRequest,
)
from .sqlguard import validate_select
from .sqlsession import (
    ReadOnlySqlSession,
    connect_checked,
    open_readonly_sqlite,
    write_capability_findings,
)

__all__ = [
    "LIFECYCLE",
    "VERBS",
    "AggregateRequest",
    "Column",
    "ConnectorError",
    "ConnectorResult",
    "DatasetDescription",
    "EgressDenied",
    "EgressPolicy",
    "EgressRule",
    "Filter",
    "GetRequest",
    "HttpRequest",
    "HttpResponse",
    "InvalidRequest",
    "Limits",
    "Manifest",
    "Metric",
    "ReadOnlyConnector",
    "ReadOnlyHttpClient",
    "ReadOnlySqlSession",
    "ReadOnlyViolation",
    "SearchRequest",
    "SourceTimeout",
    "SqlRejected",
    "UnknownDataset",
    "WriteCapabilityDetected",
    "check_instance",
    "check_interface",
    "connect_checked",
    "open_readonly_sqlite",
    "protocol_members",
    "public_interface",
    "validate_select",
    "write_capability_findings",
]
