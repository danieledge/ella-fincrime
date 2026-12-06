"""The scripted side of "Challenge this".

A challenge is a second run of the triage graph, on the same stored evidence, with a prompt
that asks the model to argue against the first disposition. With a scripted model (the demo
and the tests) this module supplies the script: it keeps the claims the default script derives
from the indicator hits, which are facts, and changes only the proposed disposition and the
wording of the closing inference. With a hosted model the prompt does the work and this module
is not used.

The pass never writes to a source, to the run store or to the evidence ledger. The route that
calls it runs the graph with replay tools and an in-memory audit sink.
"""

from __future__ import annotations

import json
from typing import Any

from ella_llm import ChatModelPort, ChatRequest, FakeChatModel
from ella_llm.fake import default_responder

OPPOSITE = {
    "ESCALATE": "CLOSE_FALSE_POSITIVE",
    "SAR_CONSIDERATION": "CLOSE_FALSE_POSITIVE",
    "CLOSE_FALSE_POSITIVE": "ESCALATE",
    "REQUEST_INFORMATION": "ESCALATE",
    "INSUFFICIENT_EVIDENCE": "ESCALATE",
}


def _responder(request: ChatRequest) -> str:
    payload: dict[str, Any] = json.loads(request.messages[-1].content)
    base = default_responder(request)
    if payload.get("task") != "challenge_recommendation":
        return base
    against = str(payload["argue_against"])
    data = json.loads(base)
    data["proposed_disposition"] = OPPOSITE.get(against, "INSUFFICIENT_EVIDENCE")
    hits = payload["indicator_hits"]
    mit = sum(h["polarity"] == "mitigates" for h in hits)
    sup = sum(h["polarity"] == "supports_suspicion" for h in hits)
    acct = payload["alert"]["account_token"]
    if against in ("CLOSE_FALSE_POSITIVE", "REQUEST_INFORMATION", "INSUFFICIENT_EVIDENCE"):
        text = (
            f"{acct}: the supporting indicators weigh against closing or waiting "
            f"({_count(sup)} met)."
            if sup
            else f"{acct}: no indicator supports suspicion, so there is no case for escalating."
        )
    else:
        text = (
            f"{acct}: the mitigating indicators weigh against escalation ({_count(mit)} met)."
            if mit
            else f"{acct}: no mitigating indicator was found, so the case against escalating "
            "rests on what the evidence does not show."
        )
    for c in data["claims"]:
        if c["kind"] == "inference":
            c["text"] = text
    return json.dumps(data, sort_keys=True)


def _count(n: int) -> str:
    words = {1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six", 7: "seven"}
    return words.get(n, "several")


def challenge_model(base: ChatModelPort, scripted: bool) -> ChatModelPort:
    """The model for a challenge: the scripted responder for a scripted tier, else the real one."""
    if scripted:
        return FakeChatModel(responder=_responder, model_id=base.model_id)
    return base
