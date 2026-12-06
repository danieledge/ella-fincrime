"""Deployments, tiers and the routing decision for each call.

A deployment is a model, an endpoint and a contract: the tier belongs to it, not to the model
family, and is set by a named risk owner in configuration (docs/privacy-llm-boundary.md 4.4).

Each call gets a decision, and the decision's reason is stored in the run record:

  * kill switch or suspension on the deployment                       -> deny
  * the payload label is more sensitive than the tier allows          -> deny
      raw                -> T0 only (never leaves the perimeter)
      freetext_scrubbed  -> T0, T1
      tokenised          -> T0, T1
      generalised        -> T0, T1, T2
      an unknown label is treated as raw, an unknown tier as T2
  * label freetext_scrubbed to T1 or T2 and the free-text gate is not
    open (no pipeline, a pipeline that changed since it was measured,
    or a measured recall below the deployment's release gate)          -> deny
  * T1 with retention that is not zero or bounded                      -> deny
  * region not in the permitted list                                   -> deny
  * no stored, signed, approved, passing admission report for this
    deployment and task                                                -> deny

Failover (`Router.pick`) goes to a deployment of the same tier or a stricter one, never to a
weaker one, and only among admitted deployments.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal, Protocol

from ella_vault import FreeTextGate
from ella_vault.freetext import PLACEHOLDER_REASON

POLICY_VERSION = "route/v2"
Tier = Literal["T0", "T1", "T2"]
_RANK = {"T0": 0, "T1": 1, "T2": 2}
_ALLOWED_TIERS = {
    "raw": {"T0"},
    "freetext_scrubbed": {"T0", "T1"},
    "tokenised": {"T0", "T1"},
    "generalised": {"T0", "T1", "T2"},
}


@dataclass(frozen=True)
class Deployment:
    id: str
    alias: str  # the logical model name ELLA uses
    tier: str
    provider: str  # openai | anthropic | gateway | local
    endpoint_host: str
    region: str = ""
    retention: Literal["zero", "bounded", "unbounded", "none"] = (
        "unbounded"  # none: local, no third party
    )
    prompt_pack: str = ""  # prompt versions this deployment is admitted for

    def fingerprint(self) -> dict[str, str]:
        return {
            "id": self.id, "alias": self.alias, "tier": self.tier, "provider": self.provider,
            "endpoint_host": self.endpoint_host, "prompt_pack": self.prompt_pack,
        }  # fmt: skip

    @property
    def effective_tier(self) -> str:
        return self.tier if self.tier in _RANK else "T2"


@dataclass(frozen=True)
class RouteDecision:
    allowed: bool
    reason: str
    policy_version: str
    deployment_id: str
    tier: str
    label: str
    task: str


class AdmissionView(Protocol):
    def is_admitted(self, deployment: Deployment, task: str) -> tuple[bool, str]: ...


@dataclass(frozen=True)
class RoutePolicy:
    permitted_regions: frozenset[str] = frozenset()  # empty: any region
    perimeter_hosts: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
    # The free-text gate of this deployment. None means closed: free text goes nowhere outside.
    free_text: FreeTextGate | None = None


class Router:
    def __init__(self, admission: AdmissionView, policy: RoutePolicy | None = None) -> None:
        self._adm = admission
        self._policy = policy or RoutePolicy()

    def decide(self, d: Deployment, label: str, task: str) -> RouteDecision:
        def verdict(ok: bool, why: str) -> RouteDecision:
            return RouteDecision(ok, why, POLICY_VERSION, d.id, d.effective_tier, label, task)

        tier = d.effective_tier
        note = f"tier {d.tier!r} is not recognised, treated as T2; " if tier != d.tier else ""
        allowed = _ALLOWED_TIERS.get(label, {"T0"})
        if tier not in allowed:
            return verdict(False, f"{note}payload label {label!r} may not go to {tier}")
        if label == "freetext_scrubbed" and tier != "T0":
            gate = self._policy.free_text or FreeTextGate.closed()
            open_, why = gate.decision(tier)
            if not open_:
                return verdict(False, f"{PLACEHOLDER_REASON} ({why})")
        if tier == "T0" and d.endpoint_host not in self._policy.perimeter_hosts:
            return verdict(False, "T0 deployment endpoint is not inside the perimeter")
        if tier == "T1" and d.retention not in ("zero", "bounded"):
            return verdict(False, "T1 needs zero or bounded provider retention")
        if self._policy.permitted_regions and d.region not in self._policy.permitted_regions:
            return verdict(False, f"region {d.region!r} is not permitted")
        ok, why = self._adm.is_admitted(d, task)
        if not ok:
            return verdict(False, f"not admitted: {why}")
        return verdict(True, f"{note}label {label} to {tier}, admitted, retention {d.retention}")

    def pick(
        self, candidates: Sequence[Deployment], label: str, task: str, *, max_tier: str
    ) -> tuple[Deployment | None, list[RouteDecision]]:
        """First admitted candidate that is no weaker than `max_tier`. Never fails down."""
        log: list[RouteDecision] = []
        limit = _RANK.get(max_tier, 2)
        for d in candidates:
            if _RANK[d.effective_tier] > limit:
                log.append(RouteDecision(False, f"would fail down from {max_tier} to {d.effective_tier}",
                                         POLICY_VERSION, d.id, d.effective_tier, label, task))  # fmt: skip
                continue
            dec = self.decide(d, label, task)
            log.append(dec)
            if dec.allowed:
                return d, log
        return None, log
