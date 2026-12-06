"""From physical names in code to the canonical entities and fields of the semantic model.

The mapping is read from what the connected schema already says (a table called `customers`
with a column `segment_code`) and from an optional mapping file in the upload:

    tables:  {core.cust_mast: customers}
    columns: {core.cust_mast.seg_cd: segment_code}

A name that resolves neither way stays unmapped. A predicate that touches an unmapped column is
kept as a candidate marked "blocked: unmapped attribute", and the coverage report asks for the
mapping. No model is involved.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

import yaml
from ella_tools.query import SemanticModel


class MappingError(ValueError):
    """The mapping file is not usable."""


@dataclass
class Mapper:
    schema: SemanticModel
    tables: dict[str, str] = field(default_factory=dict)
    columns: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, schema: SemanticModel, text: str | None) -> Mapper:
        if not text:
            return cls(schema)
        try:
            raw: Any = yaml.safe_load(text) or {}
        except yaml.YAMLError as e:
            raise MappingError("the mapping file is not valid YAML") from e
        if not isinstance(raw, dict) or set(raw) - {"tables", "columns"}:
            raise MappingError("the mapping file has 'tables' and 'columns' only")
        out = cls(schema)
        for key in ("tables", "columns"):
            sec = raw.get(key) or {}
            if not isinstance(sec, dict) or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in sec.items()
            ):
                raise MappingError(f"'{key}' must map names to names")
            getattr(out, key).update({k.lower(): v.lower() for k, v in sec.items()})
        return out

    @staticmethod
    def _singular(name: str) -> str:
        return name[:-1] if name.endswith("s") and not name.endswith("ss") else name

    def entity_of(self, table: str) -> str | None:
        t = table.lower().strip('"`[]')
        if t in self.tables:
            return self.tables[t]
        last = t.rsplit(".", 1)[-1]
        if last in self.tables:
            return self.tables[last]
        for e in self.schema.datasets:
            if last in (e, self._singular(e)) or self._singular(last) == self._singular(e):
                return e
        return None

    def field_of(self, table: str, column: str) -> tuple[str, str] | None:
        """(entity, field) or None."""
        t = table.lower().strip('"`[]')
        c = column.lower().strip('"`[]')
        entity = self.entity_of(t)
        if entity is None:
            return None
        for key in (f"{t}.{c}", f"{t.rsplit('.', 1)[-1]}.{c}"):
            if key in self.columns:
                f = self.columns[key]
                return (entity, f) if f in (self.schema.fields(entity) or set()) else None
        return (entity, c) if c in (self.schema.fields(entity) or set()) else None

    def physical_label(self, table: str, column: str) -> str:
        return f"{table}.{column}"


_WORDS = re.compile(r"[a-z0-9]+")


def words(name: str) -> list[str]:
    return _WORDS.findall(name.lower())
