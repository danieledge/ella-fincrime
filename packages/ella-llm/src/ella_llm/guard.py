"""The gate in front of a model: routing, the outbound scan, the budget, the record.

`GuardedChatModel` wraps any `ChatModelPort` and runs, for every call and in this order:

  1. route: label and task against the deployment's tier, retention, region and admission
     report. A denial raises `PolicyDenied` with the recorded reason; nothing is sent.
  2. scan (tiers T1 and T2): every string in the request goes through the outbound scanner.
     A hit raises `LeakBlocked`. A T1 or T2 deployment with no scanner configured is refused,
     so a missing scanner cannot mean "no check".
  3. budget: reserve the worst-case cost; refuse if it does not fit.
  4. call the model.
  5. check the answer: the provider's reported model must be one the report admitted (else
     the deployment is suspended), and the scanner runs over the output too, because a known
     value or an identifier in a model's output means it invented or recovered one.
  6. settle the budget and write the call to the run record.

Streaming goes through the same checks around the stream: the answer is assembled, scanned
and recorded when the stream ends, and the caller sees text as it arrives but must not
treat it as validated until the final event.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any, Protocol

from ella_domain import AuditSink, MemoryAudit
from ella_vault import LeakBlocked, OutboundScanner

from .budget import Budget, Pricing
from .errors import BudgetExceeded, ModelDrift, PolicyDenied
from .port import ChatModelPort, ChatRequest, ChatResponse, StreamEvent
from .record import RunRecorder
from .routing import Deployment, RouteDecision, Router


class Suspendable(Protocol):
    def suspend(self, deployment_id: str, reason: str) -> None: ...
    def admitted_provider_models(self, deployment: Deployment) -> list[str]: ...


def task_of(req: ChatRequest) -> str:
    """The task a request is for. Graphs name it in the payload (`"task": ...`) and in the
    prompt version; an explicit `task` on the request wins."""
    if req.task:
        return req.task
    for m in reversed(req.messages):
        if m.role == "user":
            try:
                body = json.loads(m.content)
            except ValueError:
                break
            if isinstance(body, dict) and isinstance(body.get("task"), str):
                prefix = (
                    req.prompt_version.split("/")[0].split("-")[0] if req.prompt_version else ""
                )
                return f"{prefix}.{body['task']}" if prefix else str(body["task"])
            break
    return req.prompt_version or "default"


def scan_items(req: ChatRequest) -> list[tuple[str, str]]:
    items = [(f"messages[{i}]", m.content) for i, m in enumerate(req.messages)]
    for i, m in enumerate(req.messages):
        for j, c in enumerate(m.tool_calls):
            items.append((f"messages[{i}].tool_calls[{j}]", json.dumps(c.arguments)))
    for i, t in enumerate(req.tools):
        items.append((f"tools[{i}]", t.name + " " + t.description + " " + json.dumps(t.parameters)))
    if req.json_schema is not None:
        items.append(("json_schema", json.dumps(req.json_schema)))
    return items


class GuardedChatModel:
    def __init__(
        self,
        inner: ChatModelPort,
        deployment: Deployment,
        router: Router,
        *,
        scanner: OutboundScanner | None = None,
        budget: Budget | None = None,
        pricing: Pricing | None = None,
        recorder: RunRecorder | None = None,
        audit: AuditSink | None = None,
        registry: Suspendable | None = None,
        output_scan: bool = True,
    ) -> None:
        self._inner, self._d, self._router = inner, deployment, router
        self._scanner, self._budget, self._pricing = scanner, budget, pricing
        self._rec, self._registry, self._out_scan = recorder, registry, output_scan
        self.audit: AuditSink = audit or MemoryAudit()
        self.decisions: list[RouteDecision] = []

    @property
    def model_id(self) -> str:
        return self._inner.model_id

    @property
    def deployment(self) -> Deployment:
        return self._d

    # ---- shared pre-flight ----------------------------------------------------------------------------
    def _preflight(self, req: ChatRequest) -> tuple[RouteDecision, int | None]:
        task = task_of(req)
        dec = self._router.decide(self._d, req.label, task)
        self.decisions.append(dec)
        self.audit.record("llm.route", {"deployment": dec.deployment_id, "task": task, "label": dec.label,
                                        "allowed": dec.allowed, "reason": dec.reason, "run_id": req.run_id})  # fmt: skip
        if not dec.allowed:
            raise PolicyDenied(dec.reason)
        if self._d.effective_tier != "T0":
            if self._scanner is None:
                raise PolicyDenied(
                    "no outbound scanner is configured for a cloud tier; the call was not made"
                )
            self._scanner.check(scan_items(req))
        token = None
        if self._budget is not None:
            token = self._budget.reserve(req.run_id or "no-run", self._d.alias, self._pricing, req)
        elif self._d.effective_tier != "T0":
            raise BudgetExceeded("no budget is configured for a cloud tier; the call was not made")
        return dec, token

    def _postflight(
        self, req: ChatRequest, resp: ChatResponse, dec: RouteDecision, token: int | None
    ) -> ChatResponse:
        flags: list[str] = []
        if self._pricing is not None and resp.cost_usd is None:
            resp = _with_cost(resp, self._pricing)
        if token is not None and self._budget is not None:
            self._budget.settle(token, resp.usage, resp.cost_usd or 0.0)
        admitted = self._registry.admitted_provider_models(self._d) if self._registry else []
        if admitted and resp.provider_model and resp.provider_model not in admitted:
            flags.append("model_drift")
            self._registry.suspend(self._d.id, "provider reported an unadmitted model")  # type: ignore[union-attr]
            self._write(req, resp, dec, flags)
            raise ModelDrift(
                "the provider reported a model that was not admitted; the deployment is suspended"
            )
        if self._out_scan and self._scanner is not None:
            text = resp.content + " " + " ".join(json.dumps(c.arguments) for c in resp.tool_calls)
            try:
                self._scanner.check([("output", text)])
            except LeakBlocked:
                flags.append("output_leak")
                self._write(req, resp, dec, flags)
                raise
        self._write(req, resp, dec, flags)
        return resp

    def _write(
        self, req: ChatRequest, resp: ChatResponse, dec: RouteDecision, flags: list[str]
    ) -> None:
        if self._rec is not None:
            self._rec.add_call(req, resp, deployment_id=self._d.id, route=dec, flags=flags)

    def _release(self, token: int | None) -> None:
        if token is not None and self._budget is not None:
            self._budget.release(token)

    # ---- calls ------------------------------------------------------------------------------------------
    def complete(self, request: ChatRequest) -> ChatResponse:
        dec, token = self._preflight(request)
        try:
            resp = self._inner.complete(request)
        except BaseException:
            self._release(token)
            raise
        return self._postflight(request, resp, dec, token)

    def stream(self, request: ChatRequest) -> Iterator[StreamEvent]:
        dec, token = self._preflight(request)
        stream = getattr(self._inner, "stream", None)
        if stream is None:
            self._release(token)
            raise PolicyDenied("this model does not support streaming")
        try:
            for ev in stream(request):
                if ev.kind == "done" and ev.response is not None:
                    final = self._postflight(request, ev.response, dec, token)
                    token = None
                    yield StreamEvent("done", response=final)
                else:
                    yield ev
        except BaseException:
            self._release(token)
            raise


def _with_cost(resp: ChatResponse, pricing: Pricing) -> ChatResponse:
    from dataclasses import replace

    return replace(resp, cost_usd=pricing.cost(resp.usage))


_: Any = None
