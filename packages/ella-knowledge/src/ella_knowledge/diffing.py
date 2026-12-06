"""Re-ingest: what changed against the stored knowledge base, at the level of facts.

Reformatting a view changes its hash and none of its facts, so the diff compares item
fingerprints (predicate, code list, lineage, definition), not text. A changed fact is traced to
the concepts that rest on it: the concept itself, and any concept built from the same file whose
lineage edges changed. Those are flagged for re-validation. Nothing updates itself: an accepted
concept keeps its approved version until a person accepts the new one, and the diff says which
accepted version is affected.
"""

from __future__ import annotations

from typing import Any

from .model import Item


def _summary(i: Item) -> dict[str, Any]:
    p = i.payload
    if i.type == "concept":
        return {"entity": p.get("entity"), "expr": p.get("expr"), "unmapped": p.get("unmapped")}
    if i.type == "code_list":
        return {"field": f"{p.get('entity')}.{p.get('field')}", "values": p.get("values")}
    if i.type == "lineage":
        return {"sources": p.get("sources"), "expression": p.get("expression")}
    if i.type == "field_def":
        return {"description": p.get("description")}
    return {"definition": p.get("definition")}


def diff_runs(
    old_items: list[Item],
    new_items: list[Item],
    old_arts: dict[str, str],
    new_arts: dict[str, str],
    baseline_run: str,
) -> dict[str, Any]:
    old = {(i.key, i.fingerprint): i for i in old_items}
    old_by_key: dict[str, list[Item]] = {}
    for i in old_items:
        old_by_key.setdefault(i.key, []).append(i)
    new_by_key: dict[str, list[Item]] = {}
    for i in new_items:
        new_by_key.setdefault(i.key, []).append(i)

    added: list[dict[str, Any]] = []
    removed: list[dict[str, Any]] = []
    changed: list[dict[str, Any]] = []
    for key, news in new_by_key.items():
        olds = old_by_key.get(key)
        if not olds:
            added.extend({"key": key, "type": n.type, "title": n.title} for n in news)
            continue
        for n in news:
            if (key, n.fingerprint) in old:
                continue
            o = olds[0]
            changed.append(
                {
                    "key": key, "type": n.type, "title": n.title,
                    "before": _summary(o), "after": _summary(n),
                    "accepted_before": o.accepted_ref if o.state in ("accepted", "unchanged") else None,
                }
            )  # fmt: skip
    for key, olds in old_by_key.items():
        if key not in new_by_key:
            removed.extend(
                {"key": key, "type": o.type, "title": o.title,
                 "accepted_before": o.accepted_ref if o.state in ("accepted", "unchanged") else None}
                for o in olds
            )  # fmt: skip

    arts_changed = sorted(p for p in new_arts if p in old_arts and old_arts[p] != new_arts[p])
    touched_paths = {
        c.path
        for key in [x["key"] for x in (*added, *removed, *changed)]
        for i in [*new_by_key.get(key, []), *old_by_key.get(key, [])]
        for c in i.citations
    }
    artefacts = {
        "added": sorted(set(new_arts) - set(old_arts)),
        "removed": sorted(set(old_arts) - set(new_arts)),
        "changed": [
            {
                "path": p,
                "effect": "facts changed" if p in touched_paths else "no effect on any fact",
            }
            for p in arts_changed
        ],
    }
    # concepts to re-validate: changed or added concepts, and concepts in a file whose lineage changed
    lineage_paths = {
        c.path
        for x in (*added, *removed, *changed)
        if x["type"] == "lineage"
        for i in [*new_by_key.get(x["key"], []), *old_by_key.get(x["key"], [])]
        for c in i.citations
    }
    revalidate: list[dict[str, Any]] = []
    seen: set[str] = set()
    for x in changed:
        if x["type"] == "concept":
            revalidate.append(
                {
                    "key": x["key"],
                    "reason": "its definition changed",
                    "accepted_before": x["accepted_before"],
                }
            )
            seen.add(x["key"])
    for x in added:
        if x["type"] == "concept" and x["key"] not in seen:
            revalidate.append(
                {"key": x["key"], "reason": "new in this run", "accepted_before": None}
            )
            seen.add(x["key"])
    for x in removed:
        if x["type"] == "concept":
            revalidate.append(
                {
                    "key": x["key"],
                    "reason": "no longer found in the supplied files",
                    "accepted_before": x["accepted_before"],
                }
            )
            seen.add(x["key"])
    for i in new_items:
        if (
            i.type == "concept"
            and i.key not in seen
            and any(c.path in lineage_paths for c in i.citations)
        ):
            revalidate.append(
                {
                    "key": i.key,
                    "reason": "lineage in its source file changed",
                    "accepted_before": None,
                }
            )
            seen.add(i.key)
    return {
        "baseline_run": baseline_run,
        "artefacts": artefacts,
        "items": {"added": added, "removed": removed, "changed": changed},
        "revalidate": revalidate,
    }
