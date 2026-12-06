"""Read-only Elasticsearch and OpenSearch connector."""

from .config import SearchIndexConfig
from .connector import SearchIndexConnector, create_connector
from .dsl import DslLimits, DslRejected, validate_msearch_body, validate_search_body
from .introspect import introspect
from .schema import SearchIndexSchema
from .scope import OutOfScope, check_index_expression, pattern_within

__all__ = [
    "DslLimits",
    "DslRejected",
    "OutOfScope",
    "SearchIndexConfig",
    "SearchIndexConnector",
    "SearchIndexSchema",
    "check_index_expression",
    "create_connector",
    "introspect",
    "pattern_within",
    "validate_msearch_body",
    "validate_search_body",
]
