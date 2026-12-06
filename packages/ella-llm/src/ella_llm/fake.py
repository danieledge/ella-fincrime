"""Deterministic fake model for tests and offline runs. Needs no network and no key.

The default responder reads the JSON payload in the last user message and writes claims
from the indicator hits in it, one per hit, plus one inference claim. Payload keys it uses:
  alert.account_token, indicator_hits[] (dicts as produced by IndicatorHit.to_dict).
It records every request, so tests can inspect exactly what a real model would have seen.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from ella_domain import IndicatorHit
from ella_domain.indicators import hit_text

from .port import ChatRequest, ChatResponse

Responder = Callable[[ChatRequest], str]

_PRIMARY = {
    "IND-STRUCT-01": "count",
    "IND-PASS-01": "total_in",
    "IND-GEO-01": "total",
    "IND-WATCH-01": "total",
    "IND-TURNOVER-01": "scaled_monthly",
    "IND-KYC-01": "scaled_monthly",
    "IND-BASE-01": "routine_patterns",
}


def default_responder(request: ChatRequest) -> str:
    payload: dict[str, Any] = json.loads(request.messages[-1].content)
    acct = payload["alert"]["account_token"]
    hits = [IndicatorHit.from_dict(h) for h in payload["indicator_hits"]]
    claims: list[dict[str, Any]] = []
    for n, h in enumerate(hits, start=1):
        claims.append(
            {
                "id": f"C{n}",
                "text": f"{acct}: {hit_text(h)}",
                "kind": "quantitative",
                "evidence_ids": list(h.evidence_ids),
                "polarity": h.polarity,
                "material": True,
                "derivation": {
                    "indicator_id": h.indicator_id,
                    "metric": _PRIMARY[h.indicator_id],
                    "value": h.metrics[_PRIMARY[h.indicator_id]],
                },
            }
        )
    supporting = [h for h in hits if h.polarity == "supports_suspicion"]
    ids = {h.indicator_id for h in hits}
    if any(h.hard for h in supporting):
        proposed = "ESCALATE"
    elif supporting and {"IND-BASE-01", "IND-KYC-01"} <= ids:
        proposed = "CLOSE_FALSE_POSITIVE"
    elif supporting:
        proposed = "ESCALATE"
    else:
        proposed = "CLOSE_FALSE_POSITIVE"
    if claims:
        all_ev = sorted({e for c in claims for e in c["evidence_ids"]})
        claims.append(
            {
                "id": f"C{len(claims) + 1}",
                "text": f"{acct}: taken together, the indicators support the proposed disposition.",
                "kind": "inference",
                "evidence_ids": all_ev,
                "premise_claim_ids": [c["id"] for c in claims],
                "polarity": "neutral",
                "material": True,
            }
        )
    return json.dumps({"claims": claims, "proposed_disposition": proposed}, sort_keys=True)


class FakeChatModel:
    def __init__(
        self, responder: Responder = default_responder, model_id: str = "fake-chat/1"
    ) -> None:
        self._responder = responder
        self._model_id = model_id
        self.requests: list[ChatRequest] = []

    @property
    def model_id(self) -> str:
        return self._model_id

    def complete(self, request: ChatRequest) -> ChatResponse:
        self.requests.append(request)
        return ChatResponse(content=self._responder(request), model_id=self._model_id)

    def all_prompt_text(self) -> str:
        """Everything sent to the model so far, as one string. For leak assertions."""
        return "\n".join(m.content for r in self.requests for m in r.messages)
