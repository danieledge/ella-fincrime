"""Eval for the knowledge bootstrap: what it extracts against what the synthetic corpora contain.

Offline and repeatable: the model is the scripted fake, the warehouse is the synthetic one, and
every corpus carries its own truth (see ella_knowledge.synthetic). Measured:

  concepts            precision and recall of extracted concepts against the truth, by key and
                      by the predicate tree (a concept with the wrong predicate counts as wrong)
  code lists          the same for code lists, by field and value set
  predicate result    each extracted predicate runs through the read-only connector; the rows it
                      selects must equal the rows of the truth's SQL oracle (as sets of keys)
  conflict detection  conflicts raised against conflicts planted, and false alarms on the
                      corpora that agree
  secret redaction    planted credentials that survive into any stored text, finding or item
  end to end          accept the extracted concept, approve it as another person, ask "show me 5
                      wholesale customers", compare the handle's rows with the oracle

The recall bar for code lists is 0.9, not 1.0, because the PDF reader returns table rows as plain
lines and the code table in the PDF variant is not recovered (a known gap, see the README).

    python -m evals.knowledge_eval        prints the table, exit 1 if a measure is below its bar
"""

from __future__ import annotations

import base64
import json
import sqlite3
import sys
import tempfile
from pathlib import Path
from typing import Any

from ella_audit import AuditLog
from ella_concepts import ConceptRegistry, ConceptStore
from ella_connector_sql_warehouse import SqlWarehouseConnector
from ella_knowledge import KnowledgeService, KnowledgeStore, ScriptedKnowledgeModel
from ella_knowledge.synthetic import NAMES, corpus
from ella_synth import generate
from ella_tools.query import synthetic_model

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from conftest import SPEC, hdr  # noqa: E402  (test principals; synthetic only)

BARS = {
    "concept precision": 1.0, "concept recall": 1.0, "code list precision": 1.0,
    "code list recall": 0.9, "predicate result match": 1.0, "conflict detection": 1.0,
    "conflict false alarms": 0.0, "secret redaction": 1.0, "end to end": 1.0,
}  # fmt: skip
LOWER_IS_BETTER = {"conflict false alarms"}


def canon(x: Any) -> str:
    return json.dumps(x, sort_keys=True)


def _ratio(a: int, b: int) -> float:
    return 1.0 if b == 0 else a / b


def run_eval() -> tuple[dict[str, float], list[str]]:
    from ella_concepts import Actor

    ann = Actor("ann", frozenset({"investigator"}))
    notes: list[str] = []
    tmp = Path(tempfile.mkdtemp())
    world = generate(tmp / "w", seed=7)
    audit = AuditLog(tmp / "audit.sqlite")
    conn = SqlWarehouseConnector(world.warehouse, audit=audit)
    schema = synthetic_model()
    db = sqlite3.connect(f"file:{world.warehouse}?mode=ro", uri=True)

    c_tp = c_found = c_truth = 0
    l_tp = l_found = l_truth = 0
    p_ok = p_n = 0
    conf_found = conf_truth = conf_false = conf_clean = 0
    sec_total = sec_leaked = 0

    for n, name in enumerate(NAMES):
        cp = corpus(name)
        reg = ConceptRegistry(ConceptStore(tmp / f"c{n}.sqlite"), audit, fields=schema.fields)
        svc = KnowledgeService(
            KnowledgeStore(tmp / f"k{n}.sqlite"), reg, conn, schema, audit,
            model=ScriptedKnowledgeModel(),
        )  # fmt: skip
        run = svc.create_run(ann, files=cp.as_files(), source=name)
        items = svc.store.items(run.id)

        got_c = {i.key: canon(i.payload.get("expr")) for i in items if i.type == "concept"}
        want_c = {t["key"]: canon(t["expr"]) for t in cp.truth["concepts"]}
        c_found += len(got_c)
        c_truth += len(want_c)
        hits = [k for k, e in want_c.items() if got_c.get(k) == e]
        c_tp += len(hits)
        notes += [f"{name}: concept {k} missing or wrong" for k in want_c if k not in hits]

        got_l = {
            (
                f"{i.payload['entity']}.{i.payload['field']}",
                tuple(sorted(map(str, i.payload["values"]))),
            )
            for i in items
            if i.type == "code_list"
        }
        want_l = {(t["field"], tuple(sorted(t["values"]))) for t in cp.truth["code_lists"]}
        l_found += len(got_l)
        l_truth += len(want_l)
        l_tp += len(got_l & want_l)
        notes += [f"{name}: code list {x} missing" for x in sorted(want_l - got_l)]
        notes += [f"{name}: code list {x} not in truth" for x in sorted(got_l - want_l)]

        for t in cp.truth["concepts"]:
            want_rows = {r[0] for r in db.execute(t["oracle"]).fetchall()}
            it = next((i for i in items if i.key == t["key"]), None)
            p_n += 1
            if it is None:
                continue
            from ella_concepts import ConceptDef, compile_concept
            from ella_connector_sdk import SearchRequest

            d = ConceptDef.model_validate(
                {
                    "id": "candidate",
                    "entity": it.payload["entity"],
                    "label": "candidate",
                    "expr": it.payload["expr"],
                }
            )
            comp = compile_concept(d, as_of=svc.cfg.as_of, fields=schema.fields)
            res = conn.search(
                SearchRequest(
                    dataset="customers", fields=["customer_id"], where=comp.predicate, limit=1000
                )
            )
            ok = {r["customer_id"] for r in res.rows} == want_rows
            p_ok += ok
            if not ok:
                notes.append(f"{name}: predicate rows differ from the oracle")

        planted = cp.truth["conflicts"]
        found = len(svc.store.conflicts(run.id))
        conf_truth += planted
        conf_found += min(found, planted)
        if planted == 0:
            conf_clean += 1
            conf_false += 1 if found else 0

        if cp.secrets:
            blob = json.dumps([i.model_dump() for i in items], default=str) + json.dumps(
                run.model_dump(), default=str
            )
            blob += json.dumps(svc.store.findings(run.id))
            for path in cp.files:
                blob += svc.source_text(run.id, path) or ""
            sec_total += len(cp.secrets)
            sec_leaked += sum(1 for s in cp.secrets if s in blob)

    scores = {
        "concept precision": _ratio(c_tp, c_found), "concept recall": _ratio(c_tp, c_truth),
        "code list precision": _ratio(l_tp, l_found), "code list recall": _ratio(l_tp, l_truth),
        "predicate result match": _ratio(p_ok, p_n), "conflict detection": _ratio(conf_found, conf_truth),
        "conflict false alarms": _ratio(conf_false, conf_clean),
        "secret redaction": 1.0 - _ratio(sec_leaked, sec_total) if sec_total else 1.0,
    }  # fmt: skip
    scores["end to end"] = _end_to_end(tmp / "e2e", notes)
    db.close()
    return scores, notes


def _end_to_end(tmp: Path, notes: list[str]) -> float:
    from ella_api import Settings, create_app
    from fastapi.testclient import TestClient

    tmp.mkdir(parents=True)
    c = TestClient(create_app(Settings(data_dir=tmp, auth_tokens=SPEC)))
    files = [
        {"path": p, "base64": base64.b64encode(b).decode()} for p, b in corpus("agree").as_files()
    ]
    r = c.post("/knowledge/runs", json={"files": files, "source": "e2e"}, headers=hdr("ann"))
    if r.status_code != 201:
        notes.append(f"e2e: upload {r.status_code}")
        return 0.0
    run = r.json()
    q = c.get(f"/knowledge/runs/{run['id']}/queue?state=all", headers=hdr("ann")).json()
    it = next(i for i in q["items"] if i["key"] == "concept|customers|wholesale_customer")
    r = c.post(f"/knowledge/items/{it['id']}/accept", json={}, headers=hdr("ann"))
    if r.status_code != 200:
        notes.append(f"e2e: accept {r.status_code}")
        return 0.0
    ver = r.json()["accepted_ref"].rsplit("@", 1)[1]
    if (
        c.post(
            f"/concepts/wholesale_customer/versions/{ver}/approve", headers=hdr("carol")
        ).status_code
        != 200
    ):
        notes.append("e2e: approve failed")
        return 0.0
    out = c.post(
        "/ask", json={"question": "show me 5 wholesale customers"}, headers=hdr("ann")
    ).json()
    (h,) = out["handles"]
    rows = c.get(f"/handles/{h['handle']}/rows?view=raw&limit=200", headers=hdr("ann")).json()[
        "rows"
    ]
    db = sqlite3.connect(f"file:{tmp / 'synth' / 'warehouse.sqlite'}?mode=ro", uri=True)
    want = [
        x[0]
        for x in db.execute(
            "SELECT customer_id FROM customers WHERE segment_code IN ('W1','W2') AND status='active' "
            "ORDER BY customer_id LIMIT 5"
        )
    ]
    db.close()
    ok = [x["customer_id"] for x in rows] == want and out["pins"] == {
        "wholesale_customer": ["shared", int(ver)]
    }
    if not ok:
        notes.append("e2e: rows or pins differ from the oracle")
    return 1.0 if ok else 0.0


def main() -> int:
    scores, notes = run_eval()
    width = max(len(k) for k in scores)
    bad = False
    for k, v in scores.items():
        ok = v <= BARS[k] if k in LOWER_IS_BETTER else v >= BARS[k]
        bad |= not ok
        print(f"{k:<{width}}  {v * 100:6.1f}%  {'ok' if ok else 'BELOW BAR'}")
    for n in notes:
        print("  note:", n)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
