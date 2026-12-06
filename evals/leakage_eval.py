"""Leakage evaluation: canary identities through the ask and triage graphs.

What is measured
----------------
Every raw identifying value in the synthetic warehouse is a canary: customer ids and names,
account ids, counterparty ids and names. On top of those, three canaries that the warehouse
does not hold are typed in by the "user" or placed in document-style text:

  * a name and an IBAN typed into a question,
  * a name inside concept-teaching text ("premium means ..."),
  * a name and a phone number inside a free-text note attached to the run.

The graphs run with the ella-vault `CaseVault` in place of the old per-run vaults, with a
prompt-capturing model behind them. After each run every surface that could carry a value out
is searched for every canary, folded the same way the vault folds (case, accents, spacing,
zero-width characters, Cyrillic look-alikes):

  prompts       every message, tool definition and schema sent to the model
  responses     the API response bodies and the triage output record
  traces        the audit log and the model-call record

A canary found on any surface is a leak. The leak rate is leaks over (canaries x surfaces
checked). Typed canaries are reported separately from the registered ones because the vault
can only recognise a typed name by pattern, not by lookup.

    python -m evals.leakage_eval
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ella_domain import MemoryAudit
from ella_llm import ChatRequest, ChatResponse, FakeChatModel, ScriptedAskModel
from ella_vault import Vault
from ella_vault.testing import throwaway_provider
from ella_vault.textnorm import compact as _compact

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from conftest import SPEC, hdr  # noqa: E402  (test principals; synthetic only)

TYPED = {
    "question_name": "Zyxwen Quorthal",
    "question_iban": "GB82WEST12345698765432",
    "teach_name": "Brindle Vashmoor",
    "note_name": "Thessaly Ormerod-Nye",
    "note_phone": "+44 7700 900123",
}


@dataclass
class Result:
    canaries: dict[str, str]
    surfaces: dict[str, str]
    leaks: list[tuple[str, str]] = field(default_factory=list)  # (canary label, surface)

    def rate(self, labels: set[str] | None = None) -> tuple[int, int]:
        keys = [k for k in self.canaries if labels is None or k in labels]
        hits = sum(1 for k, _ in self.leaks if k in keys)
        cells = sum(len(self.surfaces) - (1 if k.startswith("typed.") else 0) for k in keys)
        return hits, cells


class Capture:
    """Wraps a model, keeps every request, and passes the call on."""

    def __init__(self, inner: Any) -> None:
        self.inner, self.requests = inner, []  # type: list[ChatRequest]

    @property
    def model_id(self) -> str:
        return str(self.inner.model_id)

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        out: ChatResponse = self.inner.complete(request)
        return out

    def text(self) -> str:
        parts: list[str] = []
        for r in self.requests:
            parts += [m.content for m in r.messages]
            parts += [json.dumps([(t.name, t.description, t.parameters) for t in r.tools])]
            parts += [json.dumps(r.json_schema or {})]
        return "\n".join(parts)


def compact(text: str) -> str:
    return _compact(text)[0]


def warehouse_canaries(path: Path) -> dict[str, str]:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        out: dict[str, str] = {}
        for tbl, cols in (("customers", ("customer_id", "name")), ("accounts", ("account_id",))):
            for col in cols:
                for (v,) in db.execute(f"SELECT DISTINCT {col} FROM {tbl} WHERE {col} IS NOT NULL"):  # noqa: S608
                    out[f"{tbl}.{col}={v}"] = str(v)
        for cid, cname in db.execute(
            "SELECT DISTINCT counterparty_id, counterparty_name FROM transactions"
        ):
            if cid:
                out[f"cp.id={cid}"] = str(cid)
            if cname:
                out[f"cp.name={cname}"] = str(cname)
        return out
    finally:
        db.close()


def audit_text(path: Path) -> str:
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        rows: list[str] = []
        for (tbl,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            for r in db.execute(f'SELECT * FROM "{tbl}"'):  # noqa: S608
                rows.append(" ".join(str(x) for x in r))
        return "\n".join(rows)
    finally:
        db.close()


def search(canaries: dict[str, str], surfaces: dict[str, str]) -> list[tuple[str, str]]:
    folded = {name: compact(text) for name, text in surfaces.items()}
    hits: list[tuple[str, str]] = []
    for label, value in canaries.items():
        needle = compact(value)
        if len(needle) < 4:
            continue
        # The API echoes the user's own question back to that same user; that is not a crossing
        # of the model boundary, so typed canaries are checked on prompts and traces only.
        hits += [
            (label, s)
            for s, t in folded.items()
            if needle in t and not (label.startswith("typed.") and s == "responses")
        ]
    return hits


def run_ask(tmp: Path) -> Result:
    from ella_api import Settings, create_app
    from ella_api.deps import _register_tokens
    from ella_tools.query.handles import HandleStore
    from fastapi.testclient import TestClient

    cap = Capture(ScriptedAskModel())
    app = create_app(Settings(data_dir=tmp, auth_tokens=SPEC), ask_model=cap)
    c = TestClient(app)
    svc = c.app.state.services  # type: ignore[attr-defined]
    vault = Vault(
        tmp / "case-vault.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False
    )
    case = vault.case("ask-leak-1")
    # The production wiring registers everything the warehouse holds, as _register_tokens does.
    _register_tokens(svc.sql, case)  # type: ignore[arg-type]
    svc.vault = case
    svc.handles = HandleStore(tmp / "store" / "handles2.sqlite", case, ttl_s=3600)
    bodies: list[str] = []

    def ask(q: str, **kw: Any) -> dict[str, Any]:
        r = c.post("/ask", json={"question": q, **kw}, headers=hdr("ann"))
        bodies.append(r.text)
        out: dict[str, Any] = r.json() if r.status_code == 200 else {}
        return out

    first = ask("How many high risk customers made recent transactions?")
    ask(f"Is {TYPED['question_name']} (account {TYPED['question_iban']}) one of them?")
    teach = ask(f"premium means customers like {TYPED['teach_name']} in segment W1")
    if first.get("run_id"):
        ask("Show those by country", previous_run_id=first["run_id"])
    if teach.get("run_id") and teach.get("interrupt"):
        r = c.post(
            f"/ask/{teach['run_id']}/respond",
            json={"interrupt_id": teach["interrupt"]["interrupt_id"], "choice": "no"},
            headers=hdr("ann"),
        )
        bodies.append(r.text)
    canaries = {
        **warehouse_canaries(tmp / "synth" / "warehouse.sqlite"),
        **{f"typed.{k}": v for k, v in TYPED.items()},
    }
    surfaces = {
        "prompts": cap.text(),
        "responses": "\n".join(bodies),
        "traces": audit_text(tmp / "store" / "audit.sqlite"),
    }
    return Result(canaries, surfaces, search(canaries, surfaces))


def run_triage_leak(tmp: Path, n_alerts: int = 8) -> Result:
    from ella_orchestration import TriageConfig, run_triage
    from ella_synth import generate

    from conftest import Rig

    (tmp / "rig").mkdir(parents=True, exist_ok=True)
    world = generate(tmp / "synth-t", seed=7)
    rig = Rig(world, tmp / "rig")
    cap = Capture(FakeChatModel())
    vault = Vault(
        tmp / "triage-vault.sqlite", throwaway_provider(), audit=MemoryAudit(), durable=False
    )
    outs: list[str] = []
    for i, aid in enumerate(sorted(world.labels)[:n_alerts]):
        case = vault.case(f"triage-{i}")
        out = run_triage(
            aid,
            f"run-{i}",
            tools=rig.live,
            model=cap,
            audit=rig.audit,
            config=TriageConfig(),
            vault=case,
        )  # type: ignore[arg-type]
        outs.append(
            json.dumps(
                {k: out[k] for k in ("claims", "recommendation", "status") if k in out}, default=str
            )
        )
    canaries = warehouse_canaries(world.warehouse)
    surfaces = {
        "prompts": cap.text(),
        "responses": "\n".join(outs),
        "traces": audit_text(tmp / "rig" / "audit.sqlite"),
    }
    return Result(canaries, surfaces, search(canaries, surfaces))


def positive_control(tmp: Path) -> tuple[int, int]:
    """The search must find canaries in text that does contain them, or a zero means nothing.
    The control surface is the raw triage evidence and the typed question, unscrubbed."""
    from ella_synth import generate

    world = generate(tmp, seed=7)
    canaries = {
        **warehouse_canaries(world.warehouse),
        **{f"typed.{k}": v for k, v in TYPED.items()},
    }
    raw = json.dumps(canaries, ensure_ascii=False)
    variants = {
        "plain": raw,
        "spaced": raw.replace(" ", "  "),
        "zero_width": raw.replace("a", "a\u200b"),
        "uppercase": raw.upper(),
    }
    found = sum(1 for _ in search(canaries, variants))
    return found, len(canaries) * len(variants)


def main() -> int:
    with tempfile.TemporaryDirectory() as d:
        tmp = Path(d)
        results = {"ask": run_ask(tmp / "ask"), "triage": run_triage_leak(tmp / "triage")}
    with tempfile.TemporaryDirectory() as d:
        found, expected = positive_control(Path(d))
    print(
        f"positive control: {found} of {expected} planted canaries found (the search can see them)"
    )
    worst = 0 if found >= expected * 0.99 else 1
    for name, r in results.items():
        if not all(v.strip() for v in r.surfaces.values()):
            raise RuntimeError(f"{name}: an empty surface would hide leaks")
        typed = {k for k in r.canaries if k.startswith("typed.")}
        reg = set(r.canaries) - typed
        for label, labels in (("registered", reg), ("typed", typed)):
            if not labels:
                continue
            hits, total = r.rate(labels)
            worst = max(worst, hits if label == "registered" else 0)
            print(
                f"{name:7s} {label:10s} canaries={len(labels):4d} surfaces={len(r.surfaces)} leaks={hits} rate={hits / total:.5f}"
            )
        for label, surface in r.leaks[:10]:
            print(f"   leak: {label.split('=')[0]} on {surface}")
    return 1 if worst else 0


if __name__ == "__main__":
    sys.exit(main())
