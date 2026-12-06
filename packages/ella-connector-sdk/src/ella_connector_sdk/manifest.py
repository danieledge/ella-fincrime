"""Connector manifest: what a connector declares about itself.

The verb list is a closed enum. A manifest that names any other verb does not validate.
Side effects must be declared; the default is none.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .protocol import VERBS

Verb = Literal["describe", "search", "get", "aggregate"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SideEffect(_Strict):
    id: str
    description: str


class EgressRule(_Strict):
    id: str
    host: str
    methods: list[Literal["GET", "HEAD", "POST"]]
    path: str  # anchored regular expression
    read_endpoint: bool = False  # required for POST

    @model_validator(mode="after")
    def _post_needs_read_endpoint(self) -> EgressRule:
        if "POST" in self.methods and not self.read_endpoint:
            raise ValueError("POST is allowed only on a declared read endpoint")
        return self


class Limits(_Strict):
    max_rows: int = Field(ge=1, le=5000)
    timeout_s: float = Field(gt=0, le=60)
    max_bytes: int = Field(ge=1_000, le=50_000_000)


class Capabilities(_Strict):
    verbs: list[Verb] = Field(min_length=1)

    @field_validator("verbs")
    @classmethod
    def _unique(cls, v: list[str]) -> list[str]:
        if len(set(v)) != len(v):
            raise ValueError("verbs must be unique")
        return v


class Manifest(_Strict):
    api_version: Literal["ella.connector/v1"] = "ella.connector/v1"
    id: str
    version: str
    connector_class: Literal["sql", "file-drop"]
    protocol: Literal["sqlite", "file"]
    capabilities: Capabilities
    side_effects: list[SideEffect] = []
    egress: list[EgressRule] = []
    limits: Limits
    classification: Literal["synthetic", "internal", "confidential"] = "internal"

    @classmethod
    def load(cls, path: str | Path) -> Manifest:
        return cls.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


if set(get_args(Verb)) != set(VERBS):
    raise RuntimeError("manifest Verb literal and protocol VERBS have drifted apart")
