# 0130. Revoking an acknowledgement, and showing the grants

Status: accepted, 2026-12-06

## Context

ADR 0006 lets an administrator acknowledge write access, with a reason and an expiry, and binds the acknowledgement to the exact privilege set. Two things were missing for a usable screen. An acknowledgement could only lapse or be voided by a change, never withdrawn on purpose. And the API gave the screen a count but not the grants themselves, so the person acknowledging could not see what they were accepting.

## Decision

- `POST /connectors/{id}/privilege-acknowledgement/revoke`, administrator only, with a reason. It deletes the stored acknowledgement and rechecks the connector, so the source is blocked again in the same response. It returns 409 when there is nothing to revoke. The gate audits `connector.privilege_ack_revoked`, and a refused attempt as `connector.privilege_revoke_denied`.
- The connector view carries `fingerprint` and `grant_count` for everyone. For administrators it also carries `privileges` (the exact list the acknowledgement must repeat), `grants` (privilege plus object, with the object name masked) and the acknowledgement reason. Everyone else gets the count and nothing that names an object.
- Masking keeps two characters of a name segment longer than five characters and one character of a shorter one, and replaces the rest with asterisks. The unmasked list is available to administrators because the acknowledge call needs it verbatim.
- `GET /whoami` returns the caller's subject and roles, whether they are an administrator or an approver, and the default and maximum expiry. Screens use it to show an action as unavailable and say why. The server still checks the role on every call.

## Consequences

Revocation is a state change with its own audit record, so the log shows who withdrew an acknowledgement and why. The connector conformance kit has a scenario for it. A client that does not know the new fields keeps working, since they are additive.
