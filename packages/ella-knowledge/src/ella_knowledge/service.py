"""The bootstrap run and the review operations.

`KnowledgeService.create_run` reads an upload and produces reviewed-ready candidates in this
order, each step deterministic unless marked:

  1. inventory (limits, safe paths, no execution)           ingest.py
  2. secret scan and redaction, before anything else reads   redaction.py
  3. static reading: SQL, dbt artefacts, documents           sqlfacts.py dbt.py docs.py
  4. candidate generation by rule                            extract.py
  5. validation against the connected data, read-only        validate.py
  6. model step: text and document links (model, optional)   drafting.py
  7. document and code comparison, conflicts                 conflicts.py
  8. confidence, tier, batches, diff against the last run    tiers.py diffing.py

Review operations create concepts only through the registry's public methods, as the person who
started the run (the pipeline acts for them), so the registry's own rule applies: that person
cannot approve what the run produced. Nothing becomes active on its own.
"""

from __future__ import annotations

import re
import secrets
import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from typing import Any

import yaml
from ella_concepts import (
    Actor,
    ConceptDef,
    ConceptError,
    ConceptRegistry,
    ConceptVersion,
    GovernanceError,
)
from ella_concepts.model import API_VERSION, Citation
from ella_connector_sdk import ConnectorError, ReadOnlyConnector
from ella_domain import AuditSink, sha256_hex
from ella_llm import ChatModelPort
from ella_tools.query import SemanticModel

from . import coverage as coverage_mod
from . import tiers
from .canonical import Mapper, MappingError
from .conflicts import detect, duplicate_definitions, link_terms
from .dbt import read_manifest, read_schema_yaml
from .diffing import diff_runs
from .docs import parse_document
from .drafting import Drafter
from .extract import Extractor
from .ingest import IngestError, Inventory, Limits, ingest
from .model import Batch, Conflict, Item, Run
from .redaction import scan_and_redact
from .safety import injection_lines
from .sqlfacts import FileFacts, analyse_sql
from .store import KnowledgeStore
from .validate import Budget, Validator

SOURCE_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _.\-]{0,63}$")
MAPPING_FILES = ("ella-mapping.yaml", "ella-mapping.yml")
RETENTION = {
    "class": "R9 knowledge artefacts (proposed)",
    "original_bytes_stored": False,
    "stored": "redacted copies of the files that were read",
    "unreferenced_files_deleted_after_days": 30,
    "secret_values_stored": False,
}


class KnowledgeInvalid(ValueError):
    """The request cannot be used as sent."""


class KnowledgeForbidden(PermissionError):
    """The caller may not do this."""


class KnowledgeNotFound(LookupError):
    """No such run, item, batch or conflict."""


class KnowledgeConflict(RuntimeError):
    """The request is valid but not allowed in the current state."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Config:
    limits: Limits = field(default_factory=Limits)
    as_of: date = date(2026, 6, 30)
    max_queries: int = 300
    use_gitleaks: bool = True
    bulk_machine_text: bool = True
    max_secret_findings: int = 25
    min_rows_warn: int = 3


def concept_to_yaml(cv: ConceptVersion) -> str:
    """The YAML envelope of one concept version, the form `concept_from_yaml` reads back."""
    d = cv.definition
    doc: dict[str, Any] = {
        "apiVersion": API_VERSION, "kind": "Concept", "id": d.id, "type": d.type, "entity": d.entity,
        "names": {"preferred": d.label, "synonyms": d.synonyms, "near_misses": d.near_misses},
        "description": d.description,
        "definition": {"expr": d.expr},
        "governance": {"owner": d.owner},
        "provenance": {"citations": [c.model_dump() for c in d.citations]},
        "tests": [t.model_dump() for t in d.tests],
        "examples": d.examples,
    }  # fmt: skip
    if d.effective_from:
        doc["effective"] = {"from": d.effective_from.isoformat()}
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True)


class KnowledgeService:
    def __init__(
        self,
        store: KnowledgeStore,
        registry: ConceptRegistry,
        conn: ReadOnlyConnector | None,
        schema: SemanticModel,
        audit: AuditSink,
        *,
        model: ChatModelPort | None = None,
        config: Config | None = None,
        vault: Any | None = None,
    ) -> None:
        self.store, self.registry, self.conn, self.schema = store, registry, conn, schema
        self.audit, self.model, self.cfg, self.vault = audit, model, config or Config(), vault

    # ================================================================================ runs ===
    def create_run(
        self,
        actor: Actor,
        *,
        files: Iterable[tuple[str, bytes]] = (),
        archive: bytes | None = None,
        source: str = "default",
        commit: str | None = None,
        owner: str = "group:unassigned-owners",
        dialect: str | None = None,
        confirm_secrets: bool = False,
        vendor_restricted: bool = False,
    ) -> Run:
        if not actor.can_author_shared:
            raise KnowledgeForbidden(
                "starting a bootstrap run needs the investigator role or above"
            )
        if not SOURCE_SHAPE.match(source):
            raise KnowledgeInvalid(
                "the source name is 1 to 64 letters, digits, spaces, dots, dashes"
            )
        if commit is not None and not re.fullmatch(r"[0-9a-fA-F]{7,64}", commit):
            raise KnowledgeInvalid("the commit is a hex hash")
        if not owner.strip() or len(owner) > 120:
            raise KnowledgeInvalid("the owner is a group name")
        try:
            inv = ingest(files, archive, self.cfg.limits)
        except IngestError as e:
            self.audit.record("knowledge.run.refused", {"by": actor.subject, "reason": str(e)})
            raise KnowledgeInvalid(str(e)) from e
        if not inv.artefacts:
            raise KnowledgeInvalid("no file in the upload can be read by this slice")
        run = Run(
            id="kb_" + uuid.uuid4().hex[:12],
            created_by=actor.subject,
            creator_roles=sorted(actor.roles),
            created_at=_now(),
            source=source,
            upload_sha256=inv.upload_sha256,
            retention={**RETENTION, "commit": commit, "supplier_statement": "uploaded archive or files"},
            as_of=self.cfg.as_of.isoformat(),
            options={
                "owner": owner, "dialect": dialect, "commit": commit,
                "model_policy": "none" if vendor_restricted or self.model is None else "snippets",
                "vendor_restricted": vendor_restricted,
            },
        )  # fmt: skip
        self.store.put_run(run)
        self.audit.record(
            "knowledge.run.created",
            {"run": run.id, "by": actor.subject, "source": source, "files": len(inv.artefacts),
             "skipped": len(inv.skipped), "bytes": inv.bytes_read},
        )  # fmt: skip
        try:
            self._process(run, inv, confirm_secrets)
        except Exception as e:
            run.status, run.error = "failed", type(e).__name__
            self.store.put_run(run)
            self.audit.record("knowledge.run.failed", {"run": run.id, "error": type(e).__name__})
            raise
        self.audit.record(
            "knowledge.run.finished", {"run": run.id, "status": run.status, "counts": run.counts}
        )
        return run

    # ------------------------------------------------------------------------ the pipeline ---
    def _process(self, run: Run, inv: Inventory, confirm_secrets: bool) -> None:
        salt = secrets.token_hex(8)
        texts = {a.path: a.text for a in inv.artefacts}
        red, findings, scanners = scan_and_redact(texts, salt, use_gitleaks=self.cfg.use_gitleaks)
        run.scanners, run.secret_findings = scanners, len(findings)
        run.inventory = {
            "files": [{"path": a.path, "kind": a.kind, "size": a.size, "sha256": a.sha256} for a in inv.artefacts],
            "skipped": [{"path": s.path, "reason": s.reason} for s in inv.skipped],
            "bytes_read": inv.bytes_read,
        }  # fmt: skip
        self.store.put_findings(
            run.id, [(f.path, f.line, f.rule, f.digest, f.source) for f in findings]
        )
        for a in inv.artefacts:
            a.text = red[a.path]
            a.drop_original()
        if findings:
            self.audit.record(
                "knowledge.secrets.redacted",
                {
                    "run": run.id,
                    "count": len(findings),
                    "files": len({f.path for f in findings}),
                    "scanners": scanners,
                },
            )
        if len(findings) > self.cfg.max_secret_findings and not confirm_secrets:
            run.status = "paused_secrets"
            self.store.put_run(run)
            return
        for a in inv.artefacts:
            self.store.put_artefact(run.id, a.path, a.sha256, a.kind, a.size, a.text, a.page_starts)

        arts = {a.path: a for a in inv.artefacts}
        inj = {a.path: injection_lines(a.text) for a in inv.artefacts}
        mapping_text = next(
            (a.text for a in inv.artefacts if a.path.rsplit("/", 1)[-1] in MAPPING_FILES), None
        )
        try:
            mapper = Mapper.from_yaml(self.schema, mapping_text)
        except MappingError as e:
            raise KnowledgeInvalid(str(e)) from e
        ext = Extractor(run.id, arts, mapper, commit=run.options.get("commit"), injection=inj)

        facts: list[FileFacts] = []
        docs: list[tuple[str, str, Any]] = []
        for a in inv.artefacts:
            base = a.path.rsplit("/", 1)[-1]
            if base in MAPPING_FILES:
                continue
            if a.kind == "sql":
                is_model = "/models/" in "/" + a.path or "{{" in a.text or "{%" in a.text
                facts.append(
                    analyse_sql(a.path, a.text, dialect=run.options.get("dialect"),
                                model_name=base.rsplit(".", 1)[0] if is_model else None)
                )  # fmt: skip
            elif a.kind == "dbt_manifest":
                dm = read_manifest(a.text)
                for m in dm.models:
                    if m.sql:
                        vpath = f"{a.path}#{m.name}"
                        ext.virtual[vpath] = (
                            a,
                            m.pointer + ("/compiled_code" if m.compiled else "/raw_code"),
                            m.sql,
                        )
                        facts.append(
                            analyse_sql(
                                vpath, m.sql, dialect=run.options.get("dialect"), model_name=m.name
                            )
                        )
                docs.append(("dbt", a.path, dm))
            elif a.kind == "yaml":
                sy = read_schema_yaml(a.text)
                if sy is not None:
                    docs.append(("dbt", a.path, sy))
            else:
                docs.append(("doc", a.path, parse_document(a.text)))
        ext.read_sql(facts)
        term_items: list[Item] = []
        for kind, path, payload in docs:
            if kind == "dbt":
                ext.read_dbt(path, payload)
            else:
                term_items.extend(i for i, _ in ext.read_doc(path, payload) if i.type == "term")
        extraction = ext.finish()
        items = extraction.items
        self._resolve_doc_targets(items)

        validator = self._validator()
        self._validate(items, validator, mapper)

        # ---- links, drafts, conflicts
        concepts = [i for i in items if i.type == "concept"]
        terms = [i for i in items if i.type == "term"]
        unlinked = link_terms(concepts, terms)
        policy = run.options["model_policy"]
        drafter = Drafter(
            self.model if policy == "snippets" else None, run.id, salt,
            taken_labels=self._taken_labels(concepts),
        )  # fmt: skip
        if unlinked:
            drafter.propose_links(unlinked, concepts)
        for c in concepts:
            linked = next((t for t in terms if any(ln["with"] == c.id for ln in t.links)), None)
            drafter.draft_concept(
                c,
                extraction.comments_of.get(c.id, []),
                linked.payload["definition"] if linked else None,
            )
        run.model_use = (
            {"policy": policy, **drafter.stats.as_dict()}
            if policy == "snippets"
            else {"policy": policy}
        )

        by_id = {i.id: i for i in items}
        pairs = [
            (t, by_id[ln["with"]])
            for t in terms
            for ln in t.links
            if ln["relation"] == "same_as" and ln["with"] in by_id
        ]
        conflicts: list[Conflict] = detect(run.id, pairs, self.schema, validator, self.cfg.as_of)
        conflicts += duplicate_definitions(run.id, items, validator, self.schema, self.cfg.as_of)
        for cf in conflicts:
            for iid in cf.item_ids:
                by_id[iid].conflict_ids.append(cf.id)
            self.store.put_conflict(cf)

        for c in concepts:
            v = c.validation or {}
            if v.get("status") == "ok" and v.get("tests"):
                c.payload["tests"] = v["tests"]
        dependants = {c.payload["id"]: 0 for c in concepts}
        for i in items:
            if i.type == "code_list" and i.payload.get("selected_by") in dependants:
                dependants[i.payload["selected_by"]] += 1
        for i in items:
            tiers.score(i, bulk_machine_text=self.cfg.bulk_machine_text,
                        open_conflict=bool(i.conflict_ids))  # fmt: skip
            i.impact = tiers.impact_of(
                i, dependants.get(i.payload.get("id", ""), 0) if i.type == "concept" else 0
            )

        self._gaps(run, inv, extraction.gaps, extraction.unmapped, items, facts, mapper, inj)
        self._carry_over(run, items, arts)
        for i in items:
            self.store.put_item(i)
        batches = tiers.form_batches(run.id, items)
        for b in batches:
            self.store.put_batch(b)
            for iid in b.item_ids:
                by_id[iid].batch_id = b.id
                self.store.put_item(by_id[iid])

        by_type: dict[str, int] = {}
        by_tier: dict[str, int] = {}
        for i in items:
            by_type[i.type] = by_type.get(i.type, 0) + 1
            by_tier[i.tier] = by_tier.get(i.tier, 0) + 1
        run.counts = {
            "items": len(items), "by_type": by_type, "by_tier": by_tier, "conflicts": len(conflicts),
            "batches": len(batches), "machine_drafted": sum(1 for i in items if i.machine_drafted),
            "validated": sum(1 for i in items if (i.validation or {}).get("status") in ("ok", "flagged")),
            "flagged": sum(1 for i in items if (i.validation or {}).get("status") == "flagged"),
            "injection_lines": sum(len(v) for v in inj.values()),
            "queries": validator.budget.used if validator else 0,
            "statements": sum(f.statements for f in facts),
        }  # fmt: skip
        run.status = "done"
        self.store.put_run(run)

    def _validator(self) -> Validator | None:
        if self.conn is None:
            return None
        return Validator(
            self.conn,
            self.schema,
            self.cfg.as_of,
            Budget(self.cfg.max_queries),
            min_rows=self.cfg.min_rows_warn,
        )

    def _taken_labels(self, concepts: list[Item]) -> set[str]:
        out: set[str] = set()
        for cv in self.registry.store.all():
            out.add(cv.definition.label)
            out.update(cv.definition.synonyms)
        return out

    def _resolve_doc_targets(self, items: list[Item]) -> None:
        """A document table does not say which entity it describes: find it from the schema."""
        for i in items:
            if i.origin != "static_doc" or i.payload.get("entity", "x"):
                continue
            if i.type == "field_def":
                name = i.payload["field"]
                hits = [e for e in self.schema.datasets if name in (self.schema.fields(e) or set())]
                if len(hits) == 1:
                    i.payload["entity"] = hits[0]
                    i.key = f"field_def|{hits[0]}.{name}"
                elif len(hits) > 1:
                    i.notes.append("the field name exists in several entities; not resolved")
            elif i.type == "code_list":
                words = [
                    w for w in re.findall(r"[a-z]+", i.payload.get("field_hint", "")) if len(w) > 2
                ]
                hits2 = sorted(
                    {(e, f) for e, ds in self.schema.datasets.items() for f in ds.columns
                     if ds.columns[f].role == "dimension" and any(w in f for w in words)}
                )  # fmt: skip
                if len(hits2) == 1:
                    i.payload["entity"], i.payload["field"] = hits2[0]
                    i.key = f"code_list|{hits2[0][0]}.{hits2[0][1]}|documented"
                else:
                    i.notes.append(
                        "which field this table describes could not be told from its heading"
                    )

    def _validate(self, items: list[Item], validator: Validator | None, mapper: Mapper) -> None:
        for i in items:
            try:
                if i.type == "lineage":
                    unknown = [
                        s
                        for s in i.payload["sources"]
                        if mapper.field_of(*s.rsplit(".", 1)) is None
                    ]
                    i.validation = (
                        {"status": "ok", "flags": []}
                        if not unknown and not i.payload.get("through_computed")
                        else {
                            "status": "skipped",
                            "flags": [],
                            "reason": "a source column is not in the connected schema",
                        }
                    )
                elif validator is None:
                    i.validation = {
                        "status": "skipped",
                        "flags": [],
                        "reason": "no data source is connected",
                    }
                elif i.type == "concept":
                    i.validation = validator.concept(i.payload)
                elif i.type == "code_list":
                    i.validation = validator.code_list(i.payload)
                elif i.type == "field_def" and i.payload.get("entity"):
                    i.validation = validator.field(i.payload["entity"], i.payload["field"])
            except ConnectorError as e:
                i.validation = {
                    "status": "skipped",
                    "flags": [],
                    "reason": f"source refused: {str(e)[:80]}",
                }

    def _gaps(
        self, run: Run, inv: Inventory, code_gaps: list[dict[str, Any]], unmapped: list[dict[str, str]],
        items: list[Item], facts: list[FileFacts], mapper: Mapper, inj: dict[str, dict[int, list[str]]],
    ) -> None:  # fmt: skip
        gaps: list[dict[str, Any]] = [
            {"kind": "skipped", "path": s.path, "reason": s.reason} for s in inv.skipped
        ]
        gaps.extend(code_gaps)
        gaps.extend({"kind": "unmapped", **u} for u in unmapped)
        tables = {
            s.rsplit(".", 1)[0] for i in items if i.type == "lineage" for s in i.payload["sources"]
        }
        supplied = {r.name for f in facts for r in f.rels}
        for t in sorted(tables):
            if mapper.entity_of(t) is None and t not in supplied:
                gaps.append({"kind": "table_not_supplied", "table": t})
        for path, lines in sorted(inj.items()):
            if lines:
                gaps.append({"kind": "injection", "path": path, "lines": sorted(lines)})
        run.gaps = gaps

    def _carry_over(self, run: Run, items: list[Item], arts: dict[str, Any]) -> None:
        base = next(
            (
                r
                for r in self.store.runs(source=run.source)
                if r.id != run.id and r.status == "done" and r.created_at <= run.created_at
            ),
            None,
        )
        if base is None:
            return
        old_items = self.store.items(base.id)
        run.baseline_run = base.id
        old_arts = {a["path"]: a["sha256"] for a in self.store.artefacts(base.id)}
        new_arts = {p: a.sha256 for p, a in arts.items()}
        run.diff = diff_runs(old_items, items, old_arts, new_arts, base.id)
        old = {(i.key, i.fingerprint): i for i in old_items}
        by_key: dict[str, list[Item]] = {}
        for prior in old_items:
            by_key.setdefault(prior.key, []).append(prior)
        flagged_keys = {r["key"]: r for r in run.diff["revalidate"]}
        for i in items:
            o = old.get((i.key, i.fingerprint))
            if o is not None and o.state in ("accepted", "unchanged"):
                i.state, i.carried_from, i.accepted_ref = "unchanged", o.id, o.accepted_ref
                i.decided_by, i.decided_at = o.decided_by, o.decided_at
                if (i.validation or {}).get("status") == "flagged":
                    i.needs_revalidation = True
                    i.notes.append("accepted earlier; the check against data now flags it")
            elif i.key in by_key and o is None:
                prev = by_key[i.key][0]
                i.changes = {"previous_item": prev.id, "accepted_before": prev.accepted_ref,
                             "reason": flagged_keys.get(i.key, {}).get("reason", "definition changed")}  # fmt: skip
                i.needs_revalidation = True
            if i.key in flagged_keys and not i.needs_revalidation and i.state != "unchanged":
                i.needs_revalidation = True
                i.changes = {
                    "reason": flagged_keys[i.key]["reason"],
                    "accepted_before": flagged_keys[i.key]["accepted_before"],
                }
            elif i.state == "unchanged" and i.key in flagged_keys:
                i.needs_revalidation = True
                i.notes.append("re-validate: " + flagged_keys[i.key]["reason"])

    # ============================================================================= reading ===
    def get_run(self, run_id: str) -> Run:
        r = self.store.run(run_id)
        if r is None:
            raise KnowledgeNotFound("run not found")
        return r

    def get_item(self, item_id: str) -> Item:
        i = self.store.item(item_id)
        if i is None:
            raise KnowledgeNotFound("item not found")
        return i

    def queue(
        self, run_id: str, *, type: str | None = None, tier: str | None = None,
        state: str | None = "pending", conflicts_only: bool = False,
    ) -> list[Item]:  # fmt: skip
        self.get_run(run_id)
        items = self.store.items(run_id, type=type, tier=tier, state=state)
        if conflicts_only:
            items = [i for i in items if i.conflict_ids]
        return sorted(items, key=tiers.queue_key)

    def sample_rows(self, item: Item, limit: int = 5) -> list[dict[str, Any]]:
        if item.type != "concept" or not item.payload.get("expr") or self.conn is None:
            return []
        v = self._validator()
        assert v is not None  # noqa: S101
        try:
            return v.sample(item.payload, limit=limit, vault=self.vault)
        except (ConnectorError, ConceptError, ValueError):
            return []

    def coverage(self, run_id: str) -> dict[str, Any]:
        return coverage_mod.build(self.store, self.get_run(run_id), self.schema, self._validator())

    def source_text(self, run_id: str, path: str) -> str | None:
        return self.store.artefact_text(run_id, path)

    # ========================================================================== decisions ===
    def _concept_def(self, item: Item, owner: str) -> ConceptDef:
        p = item.payload
        desc = p.get("description", "")
        if desc and item.drafted.get("description") == "machine":
            desc = "[machine-drafted] " + desc
        cites = []
        for c in item.citations[:10]:
            where = f"lines {c.start_line}-{c.end_line}" if c.start_line else c.pointer
            src = c.path + (f"@{c.commit}" if c.commit else "")
            cites.append(Citation(source=src[:300], locator=where[:200]))
        return ConceptDef.model_validate(
            {
                "id": p["id"], "entity": p["entity"], "label": p["label"],
                "synonyms": [s for s in p.get("synonyms", []) if s][:20], "description": desc[:1000],
                "expr": p["expr"], "owner": p.get("owner") or owner,
                "citations": [c.model_dump() for c in cites], "tests": p.get("tests", []),
            }
        )  # fmt: skip

    def _run_actor(self, run: Run) -> Actor:
        return Actor(run.created_by, frozenset(run.creator_roles))

    def _open_conflicts(self, item: Item) -> list[Conflict]:
        out = []
        for cid in item.conflict_ids:
            c = self.store.conflict(cid)
            if c is not None and c.status == "open":
                out.append(c)
        return out

    def accept(
        self, actor: Actor, item_id: str, *, edits: dict[str, Any] | None = None,
        approve: bool = False, bulk_batch: str | None = None,
    ) -> Item:  # fmt: skip
        if not actor.can_author_shared:
            raise KnowledgeForbidden("accepting needs the investigator role or above")
        item = self.get_item(item_id)
        if item.state != "pending":
            raise KnowledgeConflict(f"this item is {item.state}")
        if edits:
            item = self._apply_edits(actor, item, edits)
        run = self.get_run(item.run_id)
        if item.type == "concept":
            if not item.payload.get("expr"):
                raise KnowledgeConflict(
                    "this candidate has no executable predicate; edit it or reject it"
                )
            if (
                item.payload.get("expr")
                and (item.validation or {}).get("status") == "flagged"
                and not edits
            ):
                item.notes.append("accepted although the check against data flagged it")
            opens = self._open_conflicts(item)
            if opens and approve:
                raise KnowledgeConflict(
                    "a conflict is open: triage use is blocked until the owner resolves it"
                )
            owner = str(run.options.get("owner") or "group:unassigned-owners")
            try:
                d = self._concept_def(item, owner)
                cv = self.registry.create_draft(self._run_actor(run), d, "shared")
                note = "draft"
                tests_ok = bool(d.tests)
                if tests_ok and not opens:
                    cv = self.registry.submit(self._run_actor(run), d.id, cv.version)
                    note = "in_review"
                elif opens:
                    note = "draft (held: open conflict)"
                else:
                    note = "draft (held: no test proposed)"
                if approve:
                    if not tests_ok:
                        raise KnowledgeConflict("a concept cannot be approved without a test")
                    cv = self.registry.approve(actor, d.id, cv.version)
                    note = "approved"
            except GovernanceError as e:
                self.audit.record(
                    "knowledge.item.refused",
                    {"item": item.id, "by": actor.subject, "why": str(e)[:120]},
                )
                raise KnowledgeForbidden(str(e)) from e
            except ConceptError as e:
                raise KnowledgeInvalid(str(e)) from e
            item.accepted_ref = cv.ref
            item.notes.append(f"registry: {note}")
        else:
            item.accepted_ref = f"kb:{item.id}"
        item.state, item.decided_by, item.decided_at = "accepted", actor.subject, _now()
        if bulk_batch:
            item.notes.append(f"bulk-accepted in batch {bulk_batch} after a passed QA sample")
        self.store.put_item(item)
        self.store.log(
            item.run_id,
            item.id,
            "accept" + ("+approve" if approve else ""),
            actor.subject,
            item.accepted_ref or "",
            _now(),
        )
        self.audit.record(
            "knowledge.item.accepted",
            {
                "item": item.id,
                "type": item.type,
                "key": item.key,
                "by": actor.subject,
                "ref": item.accepted_ref,
                "bulk": bool(bulk_batch),
            },
        )
        return item

    def reject(self, actor: Actor, item_id: str, reason: str) -> Item:
        if not actor.can_author_shared:
            raise KnowledgeForbidden("rejecting needs the investigator role or above")
        item = self.get_item(item_id)
        if item.state != "pending":
            raise KnowledgeConflict(f"this item is {item.state}")
        if not reason.strip():
            raise KnowledgeInvalid("a reason is required")
        item.state, item.reject_reason = "rejected", reason.strip()[:300]
        item.decided_by, item.decided_at = actor.subject, _now()
        self.store.put_item(item)
        self.store.log(item.run_id, item.id, "reject", actor.subject, item.reject_reason, _now())
        self.audit.record("knowledge.item.rejected", {"item": item.id, "by": actor.subject})
        return item

    def edit(self, actor: Actor, item_id: str, edits: dict[str, Any]) -> Item:
        if not actor.can_author_shared:
            raise KnowledgeForbidden("editing needs the investigator role or above")
        item = self.get_item(item_id)
        if item.state != "pending":
            raise KnowledgeConflict(f"this item is {item.state}")
        item = self._apply_edits(actor, item, edits)
        self.store.put_item(item)
        return item

    def _apply_edits(self, actor: Actor, item: Item, edits: dict[str, Any]) -> Item:
        allowed = {"label", "synonyms", "description", "owner", "expr", "tests", "values", "text"}
        bad = set(edits) - allowed
        if bad:
            raise KnowledgeInvalid(f"cannot edit {sorted(bad)}")
        p = item.payload
        for k in ("label", "description", "owner"):
            if k in edits:
                if not isinstance(edits[k], str) or len(edits[k]) > (80 if k == "label" else 1000):
                    raise KnowledgeInvalid(f"{k} is a short string")
                p[k] = edits[k].strip()
                item.drafted[k] = "person"
        if "synonyms" in edits:
            if not isinstance(edits["synonyms"], list) or not all(
                isinstance(s, str) and 0 < len(s) <= 120 for s in edits["synonyms"]
            ):
                raise KnowledgeInvalid("synonyms are a list of short strings")
            p["synonyms"] = [s.strip() for s in edits["synonyms"]][:20]
            item.drafted["synonyms"] = "person"
        if "values" in edits and item.type == "code_list":
            if not isinstance(edits["values"], dict):
                raise KnowledgeInvalid("values map a code to a label")
            p["values"] = {str(k): v for k, v in edits["values"].items()}
            item.drafted["values"] = "person"
        if "text" in edits and item.type in ("field_def",):
            p["description"] = str(edits["text"])[:1000]
            item.drafted["description"] = "person"
        if "tests" in edits:
            p["tests"] = [
                {"kind": "count_range", "min": int(t["min"]), "max": int(t["max"])}
                for t in edits["tests"]
            ]
        if "expr" in edits and item.type == "concept":
            p["expr"] = edits["expr"]
            item.drafted["expr"] = "person"
            item.flags = [f for f in item.flags if f not in ("unsupported", "unmapped")]
            item.notes.append(f"predicate written by {actor.subject}; checked against data again")
            v = self._validator()
            item.validation = (
                v.concept(p)
                if v
                else {"status": "skipped", "flags": [], "reason": "no data source is connected"}
            )
            if (item.validation or {}).get("status") == "ok":
                p["tests"] = item.validation["tests"]
            item.fingerprint = sha256_hex(
                f"{item.fingerprint}|edited"
            )  # no longer the extracted fact
        tiers.score(
            item,
            bulk_machine_text=self.cfg.bulk_machine_text,
            open_conflict=bool(self._open_conflicts(item)),
        )
        if "expr" in edits:
            item.tier = (
                "B" if item.tier == "A" else item.tier
            )  # a person's predicate is looked at once more
        self.store.log(item.run_id, item.id, "edit", actor.subject, ",".join(sorted(edits)), _now())
        self.audit.record(
            "knowledge.item.edited", {"item": item.id, "by": actor.subject, "fields": sorted(edits)}
        )
        return item

    # ----------------------------------------------------------------------------- conflicts ---
    def resolve_conflict(
        self, actor: Actor, conflict_id: str, decision: str, note: str
    ) -> Conflict:
        if not actor.is_approver:
            self.audit.record(
                "knowledge.conflict.denied", {"conflict": conflict_id, "by": actor.subject}
            )
            raise KnowledgeForbidden(
                "recording a decision on a conflict needs the approver or admin role"
            )
        cf = self.store.conflict(conflict_id)
        if cf is None:
            raise KnowledgeNotFound("conflict not found")
        if cf.status != "open":
            raise KnowledgeConflict("already resolved")
        if decision not in ("code", "document", "other"):
            raise KnowledgeInvalid("the decision is 'code', 'document' or 'other'")
        if not note.strip():
            raise KnowledgeInvalid("a note is required")
        cf.status = "resolved"
        cf.resolution = {
            "decision": decision,
            "note": note.strip()[:500],
            "by": actor.subject,
            "at": _now(),
        }
        if decision != "code":
            cf.triage_blocked = True  # the stored definition no longer matches the decision
            cf.resolution["follow_up"] = "edit the concept to match the decision, then re-run"
        else:
            cf.triage_blocked = False
        self.store.put_conflict(cf)
        self.store.log(
            cf.run_id, None, "conflict.resolve", actor.subject, f"{cf.id}:{decision}", _now()
        )
        self.audit.record(
            "knowledge.conflict.resolved",
            {"conflict": cf.id, "by": actor.subject, "decision": decision},
        )
        if decision == "code":
            self._release_held(cf)
        return cf

    def _release_held(self, cf: Conflict) -> None:
        """Concepts held as drafts because of this conflict go to review once it is resolved."""
        run = self.get_run(cf.run_id)
        for iid in cf.item_ids:
            item = self.store.item(iid)
            if (
                item is None
                or item.type != "concept"
                or item.state != "accepted"
                or not item.accepted_ref
            ):
                continue
            if self._open_conflicts(item) or not item.payload.get("tests"):
                continue
            scope_id, _, ver = item.accepted_ref.partition("@")
            cid = scope_id.split(":", 1)[1]
            try:
                self.registry.submit(self._run_actor(run), cid, int(ver))
                item.notes.append("released to review after the conflict was resolved")
                self.store.put_item(item)
            except GovernanceError:
                continue

    def conflict_blocks_triage(self, item: Item) -> bool:
        return bool(self._open_conflicts(item))

    # ------------------------------------------------------------------------------- bulk ---
    def batches(self, run_id: str) -> list[Batch]:
        self.get_run(run_id)
        return self.store.batches(run_id)

    def get_batch(self, batch_id: str) -> Batch:
        b = self.store.batch(batch_id)
        if b is None:
            raise KnowledgeNotFound("batch not found")
        return b

    def draw_sample(self, actor: Actor, batch_id: str, *, seed: int | None = None) -> Batch:
        if not actor.can_author_shared:
            raise KnowledgeForbidden("QA review needs the investigator role or above")
        b = self.get_batch(batch_id)
        if b.status != "open":
            return b  # frozen once drawn
        members = [
            i
            for i in (self.store.item(x) for x in b.item_ids)
            if i and i.state == "pending" and i.tier == "A"
        ]
        b.item_ids = sorted(i.id for i in members)
        b.allowed_errors = tiers.allowed_errors(len(b.item_ids))
        b.seed = seed if seed is not None else secrets.randbits(31)
        b.sample_ids = tiers.draw_sample(b.item_ids, b.seed)
        b.status = "sampled"
        self.store.put_batch(b)
        self.audit.record(
            "knowledge.batch.sampled",
            {
                "batch": b.id,
                "by": actor.subject,
                "size": len(b.item_ids),
                "sample": len(b.sample_ids),
                "seed": b.seed,
            },
        )
        return b

    def record_qa(self, actor: Actor, batch_id: str, reviews: list[dict[str, str]]) -> Batch:
        if not actor.can_author_shared:
            raise KnowledgeForbidden("QA review needs the investigator role or above")
        b = self.get_batch(batch_id)
        if b.status != "sampled":
            raise KnowledgeConflict(
                f"the batch is {b.status}; draw the sample first"
                if b.status == "open"
                else f"the batch is {b.status}"
            )
        for r in reviews:
            if r.get("item_id") not in b.sample_ids:
                raise KnowledgeInvalid("a reviewed item is not in the QA sample")
            if r.get("verdict") not in ("ok", "error"):
                raise KnowledgeInvalid("the verdict is 'ok' or 'error'")
            b.reviews[r["item_id"]] = {
                "verdict": r["verdict"],
                "note": str(r.get("note", ""))[:300],
                "by": actor.subject,
            }
        if all(x in b.reviews for x in b.sample_ids):
            errors = sum(1 for v in b.reviews.values() if v["verdict"] == "error")
            ok = errors <= b.allowed_errors
            b.status = "passed" if ok else "failed"
            b.qa = {
                "sample_size": len(b.sample_ids), "reviewed": len(b.reviews), "errors": errors,
                "allowed_errors": b.allowed_errors, "seed": b.seed, "passed": ok, "at": _now(),
                "reviewers": sorted({v["by"] for v in b.reviews.values()}),
            }  # fmt: skip
            if not ok:
                for iid in b.item_ids:
                    it = self.store.item(iid)
                    if it and it.state == "pending":
                        it.tier = "B"
                        it.notes.append(
                            "bulk acceptance disabled: the QA sample found more errors than allowed"
                        )
                        self.store.put_item(it)
            self.audit.record("knowledge.batch.qa", {"batch": b.id, "by": actor.subject, **b.qa})
        self.store.put_batch(b)
        return b

    def accept_batch(self, actor: Actor, batch_id: str) -> Batch:
        if not actor.can_author_shared:
            raise KnowledgeForbidden("accepting needs the investigator role or above")
        b = self.get_batch(batch_id)
        if b.status != "passed":
            raise KnowledgeConflict(
                "the QA sample has not passed; review it first"
                if b.status in ("open", "sampled")
                else f"the batch is {b.status}"
            )
        done = 0
        for iid in b.item_ids:
            if b.reviews.get(iid, {}).get("verdict") == "error":
                continue
            it = self.store.item(iid)
            if it is None or it.state != "pending":
                continue
            try:
                self.accept(actor, iid, bulk_batch=b.id)
                done += 1
            except (KnowledgeConflict, KnowledgeInvalid, KnowledgeForbidden) as e:
                it.notes.append(f"not accepted in bulk: {str(e)[:100]}")
                self.store.put_item(it)
        b.status = "accepted"
        b.qa = {**(b.qa or {}), "accepted_items": done}
        self.store.put_batch(b)
        self.audit.record(
            "knowledge.batch.accepted", {"batch": b.id, "by": actor.subject, "items": done}
        )
        return b

    # ---------------------------------------------------------------------------- export ---
    def export_yaml(self, run_id: str) -> dict[str, str]:
        """YAML of each concept version accepted from this run, by registry reference."""
        out: dict[str, str] = {}
        for i in self.store.items(run_id, type="concept"):
            if (
                i.state in ("accepted", "unchanged")
                and i.accepted_ref
                and ":" in i.accepted_ref
                and "@" in i.accepted_ref
            ):
                scope_id, _, ver = i.accepted_ref.partition("@")
                scope, cid = scope_id.split(":", 1)
                cv = self.registry.store.get(scope, "", cid, int(ver))  # type: ignore[arg-type]
                if cv is not None:
                    out[i.accepted_ref] = concept_to_yaml(cv)
        return out
