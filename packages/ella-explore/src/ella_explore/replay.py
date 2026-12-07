"""Replay: re-run every query of a recorded run and show what the model saw.

A reviewer does two things with a record. `what_the_model_saw` returns each tool result exactly
as it was sent, in order; it is masked, because it is what the model received. `replay_queries`
runs the recorded statements again through the same validators against the sources and compares
a hash of the raw rows with the recorded one, so a reviewer can tell whether the source still
answers the same way. It does not call a model. Exact replay of the model's choices needs the
recorded model responses (ella-llm's run record); that is a separate record.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .config import Budgets
from .masking import result_hash
from .record import RunRecord
from .sources import ExploreSource, Scope


@dataclass
class QueryReplay:
    query_id: str
    ok: bool
    same_content: bool
    row_count_then: int
    row_count_now: int
    reason: str = ""


def what_the_model_saw(rec: RunRecord) -> list[dict[str, Any]]:
    return [
        {"seq": s.seq, "tool": s.tool, "status": s.status, "args": s.args, "model_saw": s.model_saw}
        for s in rec.steps
    ]


def replay_queries(
    rec: RunRecord,
    sources: dict[str, ExploreSource],
    *,
    budgets: Budgets | None = None,
) -> list[QueryReplay]:
    b = budgets or Budgets()
    out: list[QueryReplay] = []
    for q in rec.queries:
        src = sources.get(q.source)
        if src is None:
            out.append(QueryReplay(q.id, False, False, q.row_count, 0, "source not available"))
            continue
        scope = Scope(frozenset(o.name for o in src.objects()))
        try:
            prep = src.prepare(
                q.executed,
                scope,
                limit=q.row_count if q.truncated else b.per_query_rows,
                resolve=lambda _t: None,
                replay=True,
            )
            raw = src.execute(prep, timeout_s=b.query_timeout_s)
        except Exception as e:
            out.append(QueryReplay(q.id, False, False, q.row_count, 0, type(e).__name__))
            continue
        rows = [list(x) for x in raw.rows]
        same = result_hash(rows) == q.content_hash
        out.append(QueryReplay(q.id, True, same, q.row_count, len(rows)))
    return out
