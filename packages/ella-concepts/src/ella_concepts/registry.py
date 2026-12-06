"""Registry: authoring, governance and term resolution.

Segregation rules are enforced here, not in the API layer, so no caller can skip them:
  * only an administrator or an approver may approve or retire a shared concept;
  * nobody approves a concept they authored, whatever their role;
  * a personal concept is never approved; promoting it makes a new shared draft;
  * an approval that fails the concept's own tests is refused.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol

from ella_connector_sdk import Predicate
from ella_domain import AuditSink

from .compiler import Compiled, ConceptError, FieldCheck, compile_concept, validate_definition
from .model import ConceptDef, ConceptVersion, Scope
from .store import ConceptStore

Counter = Callable[[str, Predicate], int]  # (entity, predicate) -> matching rows


class GovernanceError(PermissionError):
    """The actor may not do this. The message is safe to show."""


@dataclass(frozen=True)
class Actor:
    subject: str
    roles: frozenset[str]

    @property
    def is_approver(self) -> bool:
        return bool(self.roles & {"admin", "approver"})

    @property
    def can_author_shared(self) -> bool:
        return bool(self.roles & {"investigator", "admin", "approver"})


@dataclass(frozen=True)
class Candidate:
    concept_id: str
    version: int
    scope: Scope
    status: str
    label: str
    definition_text: str
    basis: str
    score: float
    count: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "concept_id": self.concept_id, "version": self.version, "scope": self.scope,
            "status": self.status, "label": self.label, "definition_text": self.definition_text,
            "basis": self.basis, "count": self.count,
        }  # fmt: skip


@dataclass(frozen=True)
class Resolved:
    term: str
    concept: ConceptVersion
    assumption: bool  # True unless the version is approved and shared
    note: str = ""


@dataclass(frozen=True)
class Ambiguity:
    term: str
    reason: Literal["several", "near_match", "unknown"]
    candidates: list[Candidate] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "term": self.term, "reason": self.reason,
            "candidates": [c.to_dict() for c in self.candidates],
        }  # fmt: skip


class TermMatcher(Protocol):
    """Scores how well a user's term names a concept. Replace with an embedding matcher later."""

    def score(self, term: str, d: ConceptDef) -> float: ...


_STOP = {"a", "an", "the", "of", "with", "and"}


def normalise(text: str) -> tuple[str, ...]:
    out = []
    for t in re.sub(r"[^a-z0-9]+", " ", text.lower()).split():
        if t in _STOP:
            continue
        if t.endswith("ies") and len(t) > 4:
            t = t[:-3] + "y"
        elif t.endswith("s") and not t.endswith("ss") and len(t) > 3:
            t = t[:-1]
        out.append(t)
    return tuple(out)


class LexicalMatcher:
    """1.0 for an exact name or synonym, 0.9 for a listed near miss, else token overlap below 0.9."""

    def score(self, term: str, d: ConceptDef) -> float:
        t = normalise(term)
        if not t:
            return 0.0
        names = [d.label, d.id.split(".")[-1].replace("_", " "), *d.synonyms]
        if any(normalise(n) == t for n in names):
            return 1.0
        if any(normalise(n) == t for n in d.near_misses):
            return 0.9
        best = 0.0
        for n in names:
            a, b = set(t), set(normalise(n))
            if a and b and (a & b):
                best = max(best, 0.8 * len(a & b) / len(a | b))
        return best


@dataclass(frozen=True)
class TestResult:
    kind: str
    ok: bool
    count: int
    min: int
    max: int


@dataclass(frozen=True)
class Preview:
    count: int
    tests: list[TestResult]
    text: str
    params: dict[str, int]


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class ConceptRegistry:
    def __init__(
        self,
        store: ConceptStore,
        audit: AuditSink,
        *,
        fields: FieldCheck | None = None,
        matcher: TermMatcher | None = None,
        counter: Counter | None = None,
    ) -> None:
        self.store, self._audit = store, audit
        self._fields, self._matcher, self._counter = fields, matcher or LexicalMatcher(), counter

    # ---- authoring ----------------------------------------------------------------------
    def create_draft(
        self,
        actor: Actor,
        definition: ConceptDef,
        scope: Scope = "personal",
        *,
        promoted_from: str | None = None,
    ) -> ConceptVersion:
        if scope == "shared" and not actor.can_author_shared:
            raise GovernanceError("a shared concept needs the investigator role or above")
        if scope == "shared" and not definition.owner.strip():
            raise ConceptError("a shared concept needs an owner (a group, not a person)")
        validate_definition(definition, self._fields)
        owner_key = actor.subject if scope == "personal" else ""
        cv = ConceptVersion(
            definition=definition,
            version=self.store.next_version(scope, owner_key, definition.id),
            scope=scope,
            owner_subject=owner_key,
            author=actor.subject,
            status="draft",
            created_at=_now(),
            promoted_from=promoted_from,
        )
        self.store.add(cv)
        self._audit.record(
            "concept.created",
            {
                "concept": cv.ref,
                "by": actor.subject,
                "scope": scope,
                "promoted_from": promoted_from,
            },
        )
        return cv

    def promote(
        self, actor: Actor, cid: str, version: int | None = None, owner: str = ""
    ) -> ConceptVersion:
        src = self.get_personal(actor, cid, version)
        if src is None:
            raise GovernanceError("no such personal concept")
        draft = src.definition.model_copy(update={"owner": owner or src.definition.owner or ""})
        return self.create_draft(actor, draft, "shared", promoted_from=src.ref)

    def submit(self, actor: Actor, cid: str, version: int) -> ConceptVersion:
        cv = self._shared(cid, version)
        if cv.status != "draft":
            raise GovernanceError(f"only a draft can be submitted (this one is {cv.status})")
        if actor.subject != cv.author and "admin" not in actor.roles:
            raise GovernanceError("only the author or an administrator can submit")
        results = self.run_tests(cv, self._counter) if self._counter else []
        if any(not r.ok for r in results):
            raise GovernanceError("the concept's own tests fail; fix them before submitting")
        out = self.store.set_state(cv, status="in_review", submitted_at=_now())
        self._audit.record("concept.submitted", {"concept": cv.ref, "by": actor.subject})
        return out

    def approve(self, actor: Actor, cid: str, version: int) -> ConceptVersion:
        cv = self._shared(cid, version)
        if not actor.is_approver:
            self._deny("approve", actor, cv, "role")
            raise GovernanceError("approving needs the approver or admin role")
        if actor.subject == cv.author:
            self._deny("approve", actor, cv, "author")
            raise GovernanceError("the author cannot approve their own concept")
        if cv.status != "in_review":
            raise GovernanceError(
                f"only a concept in review can be approved (this one is {cv.status})"
            )
        results = self.run_tests(cv, self._counter) if self._counter else []
        if any(not r.ok for r in results):
            raise GovernanceError("the concept's own tests fail; not approved")
        now = _now()
        for old in self.store.all(status="approved"):
            if old.scope == "shared" and old.definition.id == cid and old.version != version:
                self.store.set_state(old, status="retired", retired_at=now)
        out = self.store.set_state(
            cv, status="approved", approved_by=actor.subject, approved_at=now
        )
        self._audit.record(
            "concept.approved",
            {"concept": cv.ref, "by": actor.subject, "author": cv.author,
             "tests": [r.__dict__ for r in results]},
        )  # fmt: skip
        return out

    def request_changes(self, actor: Actor, cid: str, version: int) -> ConceptVersion:
        cv = self._shared(cid, version)
        if not actor.is_approver or actor.subject == cv.author:
            raise GovernanceError("only another approver can send a concept back")
        if cv.status != "in_review":
            raise GovernanceError("not in review")
        self._audit.record("concept.returned", {"concept": cv.ref, "by": actor.subject})
        return self.store.set_state(cv, status="draft", submitted_at=None)

    def retire(self, actor: Actor, cid: str) -> list[ConceptVersion]:
        if not actor.is_approver:
            self._audit.record(
                "concept.denied", {"action": "retire", "concept": cid, "by": actor.subject}
            )
            raise GovernanceError("retiring needs the approver or admin role")
        live = [
            c
            for c in self.store.all(status="approved")
            if c.scope == "shared" and c.definition.id == cid
        ]
        if not live:
            raise GovernanceError("no approved version to retire")
        now = _now()
        out = [self.store.set_state(c, status="retired", retired_at=now) for c in live]
        self._audit.record(
            "concept.retired",
            {"concept": cid, "versions": [c.version for c in live], "by": actor.subject},
        )
        return out

    def _deny(self, action: str, actor: Actor, cv: ConceptVersion, why: str) -> None:
        self._audit.record(
            "concept.denied", {"action": action, "concept": cv.ref, "by": actor.subject, "why": why}
        )

    def _shared(self, cid: str, version: int) -> ConceptVersion:
        cv = self.store.get("shared", "", cid, version)
        if cv is None:
            raise GovernanceError("no such shared concept version")
        return cv

    # ---- reading ------------------------------------------------------------------------
    def get_personal(self, actor: Actor, cid: str, version: int | None) -> ConceptVersion | None:
        v = version or (self.store.next_version("personal", actor.subject, cid) - 1)
        return self.store.get("personal", actor.subject, cid, v) if v else None

    def get(self, viewer: Actor, scope: Scope, cid: str, version: int) -> ConceptVersion | None:
        cv = self.store.get(scope, viewer.subject if scope == "personal" else "", cid, version)
        if cv is None or not self._visible(viewer, cv):
            return None
        return cv

    def _visible(self, viewer: Actor, cv: ConceptVersion) -> bool:
        if cv.scope == "personal":
            return cv.owner_subject == viewer.subject
        if cv.status in ("approved", "retired"):
            return True
        return (
            cv.author == viewer.subject or viewer.is_approver
        )  # drafts are for author and approvers

    def list_visible(self, viewer: Actor) -> list[ConceptVersion]:
        return [c for c in self.store.all() if self._visible(viewer, c)]

    def _usable(
        self, viewer: Actor, as_of: date, purpose: str, pins: Mapping[str, tuple[str, int]] | None
    ) -> list[ConceptVersion]:
        """Latest usable version of each concept. Personal shadows shared of the same id."""
        latest: dict[tuple[str, str], ConceptVersion] = {}
        for c in self.store.all():
            d = c.definition
            if pins and d.id in pins:
                if (c.scope, c.version) == pins[d.id] and self._visible(viewer, c):
                    latest[(d.id, c.scope)] = c
                continue
            if c.scope == "personal":
                if purpose != "exploration" or c.owner_subject != viewer.subject:
                    continue
            elif c.status == "approved":
                if (d.effective_from and d.effective_from > as_of) or (
                    d.effective_to and d.effective_to < as_of
                ):
                    continue
            elif not (
                purpose == "exploration" and c.author == viewer.subject and c.status != "retired"
            ):
                continue
            key = (d.id, c.scope)
            cur = latest.get(key)
            # an author's own draft never displaces the approved version of the same concept
            if cur is None or (
                (c.status == "approved", c.version) > (cur.status == "approved", cur.version)
            ):
                latest[key] = c
        out: dict[str, ConceptVersion] = {}
        for (cid, scope), c in sorted(latest.items(), key=lambda kv: kv[0][1]):  # personal first
            if scope == "shared" and cid in out:
                continue
            out.setdefault(cid, c)
        return sorted(out.values(), key=lambda c: c.definition.id)

    # ---- resolution ---------------------------------------------------------------------
    def resolve(
        self,
        term: str,
        viewer: Actor,
        *,
        as_of: date,
        entity: str | None = None,
        purpose: str = "exploration",
        pins: Mapping[str, tuple[str, int]] | None = None,
    ) -> Resolved | Ambiguity:
        scored: list[tuple[float, ConceptVersion]] = []
        for c in self._usable(viewer, as_of, purpose, pins):
            if entity and c.definition.entity != entity:
                continue
            s = self._matcher.score(term, c.definition)
            if s > 0.3:
                scored.append((s, c))
        scored.sort(key=lambda x: (-x[0], x[1].definition.id))
        exact = [c for s, c in scored if s >= 1.0]
        if len(exact) == 1:
            c = exact[0]
            note = ""
            if c.scope == "personal" and any(
                o.definition.id == c.definition.id and o.scope == "shared"
                for o in self.store.all(status="approved")
            ):
                note = f"your personal '{c.definition.id}' is used instead of the shared one"
            return Resolved(term, c, assumption=not c.governed, note=note)
        if len(exact) > 1:
            return Ambiguity(term, "several", self._cands([(1.0, c) for c in exact], as_of))
        if scored:
            return Ambiguity(term, "near_match", self._cands(scored[:5], as_of))
        return Ambiguity(term, "unknown", [])

    def _cands(self, items: list[tuple[float, ConceptVersion]], as_of: date) -> list[Candidate]:
        out = []
        for s, c in items:
            n: int | None = None
            try:
                comp = compile_concept(c.definition, as_of=as_of, fields=self._fields)
                if self._counter is not None:
                    n = self._counter(c.definition.entity, comp.predicate)
                text = comp.text
            except (ConceptError, ValueError):
                text = "(cannot be compiled on this data)"
            out.append(
                Candidate(
                    c.definition.id,
                    c.version,
                    c.scope,
                    c.status,
                    c.definition.label,
                    text,
                    c.basis,
                    s,
                    n,
                )
            )
        return out

    def compile(
        self, cv: ConceptVersion, *, as_of: date, params: Mapping[str, Any] | None = None
    ) -> Compiled:
        return compile_concept(cv.definition, as_of=as_of, params=params, fields=self._fields)

    # ---- tests and preview --------------------------------------------------------------
    def run_tests(
        self, cv: ConceptVersion, counter: Counter | None, as_of: date | None = None
    ) -> list[TestResult]:
        if counter is None or not cv.definition.tests:
            return []
        comp = self.compile(cv, as_of=as_of or date.today())
        n = counter(cv.definition.entity, comp.predicate)
        return [
            TestResult(t.kind, t.min <= n <= t.max, n, t.min, t.max) for t in cv.definition.tests
        ]

    def preview(
        self, definition: ConceptDef, *, as_of: date, params: Mapping[str, Any] | None = None
    ) -> Preview:
        """Count what a definition would select. Does not store anything."""
        if self._counter is None:
            raise ConceptError("no data source is attached for previews")
        validate_definition(definition, self._fields)
        comp = compile_concept(definition, as_of=as_of, params=params, fields=self._fields)
        n = self._counter(definition.entity, comp.predicate)
        tests = [TestResult(t.kind, t.min <= n <= t.max, n, t.min, t.max) for t in definition.tests]
        return Preview(n, tests, comp.text, comp.params)
