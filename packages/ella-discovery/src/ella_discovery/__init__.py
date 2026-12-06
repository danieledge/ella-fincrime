"""Read-only source discovery for ELLA.

A person gives read access to a source and names the objects to look at. This package profiles
them with bounded samples, proposes how their fields map to the canonical model with evidence
and a confidence, and keeps the proposal as a versioned YAML mapping that a person reviews and
approves. Nothing is used until a version is approved and activated. See docs/adr/0060.
"""

from .calibration import calibrate
from .draft import build_doc
from .mapped import MappedConnector
from .mapping import (
    MappingDiff,
    MappingDoc,
    diff_mappings,
    from_yaml,
    semantic_from_mapping,
    to_yaml,
)
from .model import RunResult, SamplingLimits, ScopeSpec
from .pipeline import PipelineInput, run_pipeline
from .service import DiscoveryError, DiscoveryService
from .shadow import Gates, Reference, ShadowError, ShadowService, sampled
from .shadow_store import ShadowStore
from .store import DiscoveryStore

__all__ = [
    "DiscoveryError",
    "DiscoveryService",
    "DiscoveryStore",
    "Gates",
    "MappedConnector",
    "MappingDiff",
    "MappingDoc",
    "PipelineInput",
    "Reference",
    "RunResult",
    "SamplingLimits",
    "ScopeSpec",
    "ShadowError",
    "ShadowService",
    "ShadowStore",
    "build_doc",
    "calibrate",
    "diff_mappings",
    "from_yaml",
    "run_pipeline",
    "sampled",
    "semantic_from_mapping",
    "to_yaml",
]
