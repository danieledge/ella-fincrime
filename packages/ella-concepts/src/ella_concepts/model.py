"""The concept object and its definition language.

A definition is a small tree over canonical fields. The model has no field in which to write
SQL, so a defined term cannot carry a raw query. Unknown keys are rejected, not ignored.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

API_VERSION = "ella.concepts/v1"
ID_SHAPE = re.compile(r"^[a-z][a-z0-9_.]{1,63}$")
FIELD_SHAPE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")

Status = Literal["draft", "in_review", "approved", "retired"]
Scope = Literal["personal", "shared"]
Scalar = str | int | float


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Param(_Strict):
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    type: Literal["integer"] = "integer"
    default: int
    min: int
    max: int

    def check(self, value: int) -> int:
        if isinstance(value, bool) or not self.min <= value <= self.max:
            raise ValueError(f"parameter {self.name} must be between {self.min} and {self.max}")
        return value


class CountRange(_Strict):
    """Expected number of rows of the entity the concept selects, on the data it is tested on."""

    kind: Literal["count_range"] = "count_range"
    min: int = Field(ge=0)
    max: int = Field(ge=0)


class Citation(_Strict):
    source: str = Field(min_length=1, max_length=300)
    locator: str = ""


class ConceptDef(_Strict):
    """What an author writes. Governance state lives on the stored version, not here."""

    id: str
    type: Literal["predicate"] = "predicate"
    entity: str = Field(pattern=r"^[a-z][a-z0-9_]{0,63}$")
    label: str = Field(min_length=1, max_length=80)
    synonyms: list[str] = Field(default_factory=list, max_length=20)
    near_misses: list[str] = Field(default_factory=list, max_length=20)
    description: str = Field(default="", max_length=1000)
    parameters: list[Param] = Field(default_factory=list, max_length=8)
    expr: dict[str, Any]
    owner: str = Field(default="", max_length=120)
    effective_from: date | None = None
    effective_to: date | None = None
    citations: list[Citation] = Field(default_factory=list, max_length=10)
    tests: list[CountRange] = Field(default_factory=list, max_length=10)
    examples: list[str] = Field(default_factory=list, max_length=10)

    @field_validator("id")
    @classmethod
    def _id(cls, v: str) -> str:
        if not ID_SHAPE.match(v):
            raise ValueError("id is lowercase letters, digits, underscore and dot")
        return v

    @field_validator("synonyms", "near_misses", "examples")
    @classmethod
    def _short(cls, v: list[str]) -> list[str]:
        if any(not s.strip() or len(s) > 120 for s in v):
            raise ValueError("entries must be 1 to 120 characters")
        return v


def concept_from_yaml(text: str) -> ConceptDef:
    """Parse the YAML envelope (apiVersion, kind, names, governance, effective, provenance)."""
    raw = yaml.safe_load(text)
    if not isinstance(raw, dict):
        raise ValueError("concept YAML must be a mapping")
    if raw.get("apiVersion") != API_VERSION or raw.get("kind") != "Concept":
        raise ValueError(f"expected apiVersion {API_VERSION} and kind Concept")
    names = raw.get("names") or {}
    gov = raw.get("governance") or {}
    eff = raw.get("effective") or {}
    prov = raw.get("provenance") or {}
    defn = raw.get("definition") or {}
    unknown = set(raw) - {
        "apiVersion", "kind", "id", "version", "type", "entity", "names", "description",
        "parameters", "definition", "governance", "effective", "provenance", "tests", "examples",
    }  # fmt: skip
    if unknown:
        raise ValueError(f"unknown keys: {sorted(unknown)}")
    if set(defn) != {"expr"}:
        raise ValueError("definition must have exactly one key, 'expr'")
    return ConceptDef(
        id=raw.get("id", ""),
        type=raw.get("type", "predicate"),
        entity=raw.get("entity", ""),
        label=names.get("preferred", ""),
        synonyms=names.get("synonyms", []),
        near_misses=names.get("near_misses", []),
        description=(raw.get("description") or "").strip(),
        parameters=raw.get("parameters", []),
        expr=defn["expr"],
        owner=gov.get("owner", ""),
        effective_from=eff.get("from"),
        effective_to=eff.get("to"),
        citations=prov.get("citations", []),
        tests=raw.get("tests", []),
        examples=raw.get("examples", []),
    )


class ConceptVersion(_Strict):
    """A stored, immutable definition plus its governance state."""

    definition: ConceptDef
    version: int
    scope: Scope
    owner_subject: (
        str  # personal: whose concept it is. shared: "" (the group is in definition.owner)
    )
    author: str
    status: Status
    created_at: str
    submitted_at: str | None = None
    approved_by: str | None = None
    approved_at: str | None = None
    retired_at: str | None = None
    promoted_from: str | None = None

    @property
    def ref(self) -> str:
        return f"{self.scope}:{self.definition.id}@{self.version}"

    @property
    def basis(self) -> Literal["approved", "personal", "draft"]:
        """The lowest trust label this version carries. Only approved shared is governed."""
        if self.scope == "personal":
            return "personal"
        # a version that was approved and has since been superseded keeps its label for old runs
        return "approved" if self.status == "approved" or self.approved_by else "draft"

    @property
    def governed(self) -> bool:
        return self.basis == "approved"
