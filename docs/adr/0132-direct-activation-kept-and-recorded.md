# 0132. Direct activation stays, and is recorded

Status: accepted, 2026-12-06

## Context

`POST /discovery/connectors/{id}/activate` predates releases. Removing it would break a deployment that has no traffic to sample, such as a first install.

## Decision

Direct activation still works. It now records a live release with `shadow_skipped` set and a history line that says it was activated without a shadow period, so the record of what served asks is complete. Deactivation retires that release. `ELLA_SHADOW_REQUIRED=1` makes the direct route return 409 and tells the caller to start shadow. The web Activate step hides the direct button when the policy requires shadow, and labels it "without shadow" when it does not.

## Consequences

A deployment under model-risk governance should set `ELLA_SHADOW_REQUIRED`. The default stays permissive so existing installs and the older tests keep their behaviour.
