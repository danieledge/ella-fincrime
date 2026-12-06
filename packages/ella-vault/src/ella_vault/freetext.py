"""The free-text policy: free text goes to a cloud model only through a redaction pipeline that
has been measured and has passed a release gate. Otherwise it is left out.

Why this exists. Known values are removed by lookup and identifiers by pattern, but a name that
is in neither the case data nor any list passes through free text (docs/adr/0034: 86 percent
for uncommon names with the pattern detectors alone). Free text is the main residual risk of a
cloud-only deployment, so the default is to withhold it.

How it works.

  * A field is free text when its class is `DataClass.FREE_TEXT` (narratives, notes, comments,
    adverse media, emails, uploaded document text, and any column the semantic layer marks as
    text). `is_free_text_key` is the key-name side of that. What a person types as the question
    is instruction text, not evidence: it cannot be withheld without making the product
    useless, so it takes the strict scrub path and the outbound scanner (`instruction_text`).
  * A `FreeTextGate` holds a pipeline and the `Qualification` measured for it. The gate is
    open for a tier (T1 or T2) only when the pipeline's fingerprint equals the one that was
    measured, the measurement was on the held-out split, and recall for each gated kind meets
    the deployment's `ReleaseGate`. Change the pipeline (a different model, another detector)
    and the gate closes until it is measured again. Tighten the gate and it re-checks at once.
  * Gate closed: the text is replaced by a TEXT token and a fixed placeholder. The token is
    rehydratable for an authorised reader; the model sees the placeholder only. A structured
    notice (`notice` in `FreeTextResult`) says what was withheld and why.
  * Gate open: known values are replaced, the pipeline's spans are tokenised, and a notice says
    which pipeline did it. A redactor that fails (model not installed, local endpoint down)
    closes the gate for that text, not just for that detector.

The gate is recorded in the run record (`status()`), so a stored run says which policy and
which measurement its prompt rested on.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterator, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal, Protocol

from .policy import Tier
from .redact import RedactionPipeline, RedactorError

POLICY_VERSION = "free-text/v1"
PLACEHOLDER_REASON = "free text withheld: no approved redactor"

# Dict keys that carry evidence text. A string under one of these is free text.
FREE_TEXT_KEYS = frozenset(
    {
        "narrative", "note", "notes", "comment", "comments", "teach_text", "memo",
        "payment_reference", "snippet", "excerpt", "article", "email_body", "document_text",
        "transcript", "adverse_media", "analyst_note", "case_note", "remarks", "free_text",
    }
)  # fmt: skip
# Keys are deliberately specific. Generic names such as `text`, `body` or `content` also carry
# text the system wrote (answers, view specs), and withholding those would break the product.
# A column the semantic layer marks with role `text` is free text whatever its name is.
# What a person types into the product to ask something. Not withheld by default.
INSTRUCTION_KEYS = frozenset({"question", "utterance", "message"})


# Keys whose strings a person typed as the request (the question, teach text). Names found in
# them are registered before anything else in the same payload is scrubbed (`register_typed`).
# Notes are not here: they go through the free-text gate, and the strict name heuristic over
# longer prose would register organisations and place names as people.
TYPED_KEYS = INSTRUCTION_KEYS | frozenset({"teach_text"})


def iter_typed(obj: Any, key: str = "") -> Iterator[str]:
    """Every string in `obj` that sits under a key a person types into."""
    if isinstance(obj, str):
        if key.casefold() in TYPED_KEYS:
            yield obj
    elif isinstance(obj, Mapping):
        for k, v in obj.items():
            yield from iter_typed(v, str(k))
    elif isinstance(obj, list | tuple):
        for x in obj:
            yield from iter_typed(x, key)


def is_free_text_key(name: str) -> bool:
    return name.casefold() in FREE_TEXT_KEYS


def is_instruction_key(name: str) -> bool:
    return name.casefold() in INSTRUCTION_KEYS


class Tokeniser(Protocol):
    def token(self, kind: str, raw: str) -> str: ...
    def scrub(self, obj: Any) -> Any: ...


# ---- statistics ------------------------------------------------------------------------------
def wilson(hits: int, total: int, z: float = 1.96) -> tuple[float, float]:
    """95 percent Wilson score interval for a proportion. Assumes independent trials; names in
    one document are correlated, so the true interval is somewhat wider."""
    if total == 0:
        return (0.0, 1.0)
    p = hits / total
    d = 1 + z * z / total
    centre = (p + z * z / (2 * total)) / d
    half = z * math.sqrt(p * (1 - p) / total + z * z / (4 * total * total)) / d
    return (max(0.0, centre - half), min(1.0, centre + half))


# ---- the release gate and the qualification --------------------------------------------------
@dataclass(frozen=True)
class ReleaseGate:
    """Per-deployment threshold. `min_recall` maps a detection kind to the recall the pipeline
    must reach on the held-out corpus. `bound` says whether the lower end of the 95 percent
    interval (the default) or the point estimate has to clear it; the default is the lower end
    so that a pipeline cannot qualify on a lucky sample. `min_samples` stops a tiny corpus from qualifying
    anything. `instruction_text` is "scrub" (strict scrub plus scanner) or "gate" (treat the
    typed question like any other free text, so it is withheld unless a pipeline qualified)."""

    min_recall: Mapping[str, float] = field(default_factory=lambda: {"NAME": 0.95})
    min_samples: int = 300
    bound: Literal["point", "wilson_lower"] = "wilson_lower"
    instruction_text: Literal["scrub", "gate"] = "scrub"

    def to_dict(self) -> dict[str, Any]:
        return {
            "min_recall": dict(sorted(self.min_recall.items())),
            "min_samples": self.min_samples,
            "bound": self.bound,
            "instruction_text": self.instruction_text,
        }


@dataclass(frozen=True)
class Qualification:
    """What was measured for one pipeline: counts, not a verdict. The verdict is `meets`."""

    pipeline: str  # RedactionPipeline.fingerprint()
    components: tuple[dict[str, str], ...]
    corpus_version: str
    corpus_seed: int
    split: str
    corpus_sha256: str
    docs: int
    recall: dict[str, tuple[int, int]]  # kind -> (covered, total)
    measured_at: str = ""

    def rate(self, kind: str) -> tuple[float, float, float, int]:
        """(point, low, high, n) for a kind; n is 0 when the kind was not in the corpus."""
        hits, total = self.recall.get(kind, (0, 0))
        lo, hi = wilson(hits, total)
        return (hits / total if total else 0.0, lo, hi, total)

    def meets(self, gate: ReleaseGate) -> tuple[bool, list[str]]:
        why: list[str] = []
        if self.split != "heldout":
            why.append(f"measured on the {self.split!r} split, not the held-out split")
        for kind, need in sorted(gate.min_recall.items()):
            point, lo, _hi, n = self.rate(kind)
            if n < gate.min_samples:
                why.append(f"{kind}: {n} labelled spans, the gate needs {gate.min_samples}")
                continue
            got = point if gate.bound == "point" else lo
            if got < need:
                label = "recall" if gate.bound == "point" else "recall (95% lower bound)"
                why.append(f"{kind} {label} {got:.3f} is below the gate {need:.3f}")
        return (not why, why)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["recall"] = {k: list(v) for k, v in sorted(self.recall.items())}
        d["components"] = list(self.components)
        return d

    @classmethod
    def from_dict(cls, d: Mapping[str, Any]) -> Qualification:
        return cls(
            pipeline=str(d["pipeline"]),
            components=tuple(dict(c) for c in d["components"]),
            corpus_version=str(d["corpus_version"]),
            corpus_seed=int(d["corpus_seed"]),
            split=str(d["split"]),
            corpus_sha256=str(d["corpus_sha256"]),
            docs=int(d["docs"]),
            recall={k: (int(v[0]), int(v[1])) for k, v in d["recall"].items()},
            measured_at=str(d.get("measured_at", "")),
        )

    def save(self, path: str | Path) -> None:
        Path(path).write_text(json.dumps(self.to_dict(), indent=2, sort_keys=True) + "\n")

    @classmethod
    def load(cls, path: str | Path) -> Qualification:
        return cls.from_dict(json.loads(Path(path).read_text()))


def now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# ---- the gate ---------------------------------------------------------------------------------
@dataclass(frozen=True)
class FreeTextResult:
    text: str
    notice: dict[str, Any] | None


class FreeTextLog:
    """Notices from one vault object. Holds no raw text. `mark`/`since` let a graph report only
    the notices of its own run when the vault object is shared across runs."""

    def __init__(self) -> None:
        self._items: list[dict[str, Any]] = []

    def add(self, notice: dict[str, Any]) -> None:
        self._items.append(notice)

    def mark(self) -> int:
        return len(self._items)

    def since(self, mark: int = 0) -> list[dict[str, Any]]:
        """Notices after `mark`, repeated ones merged: same code and source count once, with the
        number of times it happened in `occurrences`."""
        merged: dict[tuple[str, str], dict[str, Any]] = {}
        for n in self._items[mark:]:
            key = (str(n["code"]), str(n["source"]))
            if key in merged:
                merged[key]["occurrences"] += 1
            else:
                merged[key] = {**n, "occurrences": 1}
        return list(merged.values())


class FreeTextGate:
    def __init__(
        self,
        pipeline: RedactionPipeline | None = None,
        qualification: Qualification | None = None,
        release: ReleaseGate | None = None,
    ) -> None:
        self.pipeline = pipeline
        self.qualification = qualification
        self.release = release or ReleaseGate()

    @classmethod
    def closed(cls, release: ReleaseGate | None = None) -> FreeTextGate:
        """No pipeline: every free text is withheld. The default."""
        return cls(None, None, release)

    # ---- decision -----------------------------------------------------------------------
    def decision(self, tier: str = "T1") -> tuple[bool, str]:
        """(open, reason). Open means free text may be sent after redaction."""
        if tier == "T0":
            return True, "T0 is inside the perimeter"
        if self.pipeline is None:
            return False, "no redaction pipeline is configured"
        if not self.pipeline.local_only:
            return False, "the pipeline has a redactor that is not local"
        if self.qualification is None:
            return False, "the pipeline has no qualification measurement"
        if self.qualification.pipeline != self.pipeline.fingerprint():
            return False, "the pipeline changed since it was measured"
        ok, why = self.qualification.meets(self.release)
        if not ok:
            return False, "; ".join(why)
        return True, "qualified"

    def is_open(self, tier: str = "T1") -> bool:
        return self.decision(tier)[0]

    def status(self, tier: str = "T1") -> dict[str, Any]:
        """Plain data for the run record and for the API."""
        ok, why = self.decision(tier)
        q = self.qualification
        out: dict[str, Any] = {
            "policy": POLICY_VERSION,
            "tier": tier,
            "qualified": ok,
            "reason": why,
            "gate": self.release.to_dict(),
            "pipeline": self.pipeline.fingerprint() if self.pipeline else None,
            "components": self.pipeline.describe() if self.pipeline else [],
            "instruction_text": self.release.instruction_text,
        }
        if q is not None:
            point, lo, hi, n = q.rate("NAME")
            out["measured"] = {
                "split": q.split, "corpus": q.corpus_version, "corpus_sha256": q.corpus_sha256,
                "name_recall": round(point, 4), "name_recall_ci95": [round(lo, 4), round(hi, 4)],
                "name_spans": n, "measured_at": q.measured_at,
            }  # fmt: skip
        return out

    # ---- applying -----------------------------------------------------------------------
    def process(
        self,
        tok: Tokeniser,
        text: str,
        *,
        source: str,
        tier: str = "T1",
        pre: Callable[[str], str] | None = None,
    ) -> FreeTextResult:
        """Free text in, text that may go to a model out, and a notice. `pre` replaces known
        values first (the vault's own matcher); `tok` mints tokens."""
        if not text or not text.strip():
            return FreeTextResult(text, None)
        if tier == "T0":
            return FreeTextResult(text, None)
        ok, why = self.decision(tier)
        base = {"source": source, "chars": len(text), "policy": POLICY_VERSION, "tier": tier}
        if not ok:
            return self._withhold(tok, text, base, "free_text_withheld", PLACEHOLDER_REASON, why)
        pipeline = self.pipeline
        if pipeline is None:  # decision() said open, so this cannot happen
            return self._withhold(tok, text, base, "free_text_withheld", PLACEHOLDER_REASON, why)
        try:
            staged = pre(text) if pre else text
            out, counts = pipeline.apply(staged, lambda kind, raw: tok.token(kind, raw))
        except RedactorError:
            return self._withhold(
                tok, text, base, "free_text_redactor_failed",
                "free text withheld: the redactor failed", "a redactor raised an error",
            )  # fmt: skip
        return FreeTextResult(
            out,
            {**base, "code": "free_text_redacted", "pipeline": pipeline.fingerprint(),
             "replaced": dict(sorted(counts.items())),
             "reason": "free text redacted by an approved pipeline"},
        )  # fmt: skip

    def _withhold(
        self, tok: Tokeniser, text: str, base: dict[str, Any], code: str, reason: str, detail: str
    ) -> FreeTextResult:
        handle = tok.token("TEXT", text)
        return FreeTextResult(
            f"{handle} [{reason}]", {**base, "code": code, "reason": reason, "detail": detail}
        )


DEFAULT_GATE = FreeTextGate.closed()


def apply_free_text(
    tok: Tokeniser,
    gate: FreeTextGate | None,
    log: FreeTextLog | None,
    text: str,
    source: str,
    tier: str = "T1",
) -> str:
    """The call the vaults make. Returns the text for the prompt and logs the notice."""
    g = gate or DEFAULT_GATE
    res = g.process(tok, text, source=source, tier=tier, pre=lambda t: str(tok.scrub(t)))
    if res.notice is not None and log is not None:
        log.add(res.notice)
    return res.text


class FreeTextMixin:
    """The free-text calls of a vault, for any class that has `token` and `scrub`. The stand-in
    vaults use it too, so every vault the graphs can be given has the same fail-closed default.
    Set `free_text_gate` on the instance to give it a pipeline."""

    free_text_gate: FreeTextGate | None = None

    @property
    def free_text_log(self) -> FreeTextLog:
        log: FreeTextLog | None = self.__dict__.get("_free_text_log")
        if log is None:
            log = self.__dict__["_free_text_log"] = FreeTextLog()
        return log

    def free_text(self, text: str, *, source: str = "text", tier: str = "T1") -> str:
        """Free text for a model: redacted by a qualified pipeline, otherwise withheld behind a
        TEXT token and a placeholder. Every call leaves a notice in `free_text_log`."""
        return apply_free_text(
            self,  # type: ignore[arg-type]  # the concrete classes that mix this in are Tokenisers
            self.free_text_gate,
            self.free_text_log,
            text,
            source,
            tier,
        )

    def instruction_text(self, text: str, *, source: str = "question") -> str:
        """What a person typed to ask something. Known values and name-shaped pairs are
        tokenised (the strict scrub of docs/adr/0033), then the pipeline runs if the gate is
        open. With `ReleaseGate(instruction_text="gate")` it is withheld like any free text.
        The same call as `CaseVault.instruction_text`, for the stand-in vaults."""
        from .detectors import TOKEN_TYPE, detect

        gate = self.free_text_gate or DEFAULT_GATE
        if gate.release.instruction_text == "gate":
            return self.free_text(text, source=source)
        if not text or not text.strip():
            return text
        out = str(self.scrub(text))  # type: ignore[attr-defined]  # a Tokeniser has scrub
        for d in reversed([d for d in detect(out, pairs=True) if d.confidence >= 0.5]):
            tok = self.token(TOKEN_TYPE[d.kind], out[d.start : d.end])  # type: ignore[attr-defined]
            out = out[: d.start] + tok + out[d.end :]
        if gate.pipeline is not None and gate.is_open():
            try:
                out, _ = gate.pipeline.apply(
                    out,
                    lambda kind, raw: self.token(kind, raw),  # type: ignore[attr-defined]
                )
            except RedactorError:
                return self.free_text(text, source=source)
        return out

    def register_typed(self, obj: Any) -> int:
        """Register the names and identifiers in everything a person typed in `obj`, before any
        string of the payload is scrubbed. Without this a lowercase copy that sits earlier in the
        payload than the capitalised one that gives the name away would be read first and pass.
        Returns how many values were registered."""
        from .detectors import TOKEN_TYPE, detect

        n = 0
        for text in iter_typed(obj):
            for d in detect(text, pairs=True):
                if d.confidence >= 0.5:
                    self.token(TOKEN_TYPE[d.kind], text[d.start : d.end])  # type: ignore[attr-defined]
                    n += 1
        return n

    def free_text_mark(self) -> int:
        return self.free_text_log.mark()

    def free_text_notices(self, since: int = 0) -> list[dict[str, Any]]:
        return self.free_text_log.since(since)

    def free_text_status(self, tier: str = "T1") -> dict[str, Any]:
        return (self.free_text_gate or DEFAULT_GATE).status(tier)


__all__ = [
    "DEFAULT_GATE",
    "FREE_TEXT_KEYS",
    "INSTRUCTION_KEYS",
    "PLACEHOLDER_REASON",
    "POLICY_VERSION",
    "TYPED_KEYS",
    "FreeTextGate",
    "FreeTextLog",
    "FreeTextMixin",
    "FreeTextResult",
    "Qualification",
    "ReleaseGate",
    "Tier",
    "apply_free_text",
    "is_free_text_key",
    "is_instruction_key",
    "iter_typed",
    "wilson",
]
