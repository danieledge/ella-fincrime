"""Where exploratory results are stopped.

Handles from exploration carry `assumption=True` and a `definition_basis` of `exploratory`, set by
code. The existing assumption guard (ella-concepts) therefore refuses them wherever it is
applied: recommendations, indicators, exports and evidence packs. This module gives those call
sites one function that names the handles and the use.
"""

from __future__ import annotations

from collections.abc import Iterable

from ella_concepts import refuse_assumptions
from ella_tools.query import HandleMeta, HandleStore


class _Basis:
    def __init__(self, meta: HandleMeta) -> None:
        self.assumption = (
            meta.assumption or meta.provenance.get("definition_basis") == "exploratory"
        )


def assert_governed(handles: HandleStore, ids: Iterable[str], *, use: str) -> None:
    """Raise `AssumptionRefused` if any handle is exploratory. A handle that cannot be found is
    refused too: nothing unknown may support a governed use."""
    from ella_concepts import AssumptionRefused

    items = []
    for h in ids:
        meta = handles.meta(h)
        if meta is None:
            raise AssumptionRefused(f"result {h} is not available, so it cannot be used for {use}")
        items.append(_Basis(meta))
    refuse_assumptions(items, use=use)
