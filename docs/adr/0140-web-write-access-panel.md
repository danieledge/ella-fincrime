# 0140. Write-access acknowledgement panel

Status: accepted, 2026-12-06

## Context

The API blocked a source whose account can write until an administrator acknowledged it (ADR 0006), but the only screen for that was a line in the status strip. Nobody could act on it from the web app.

## Decision

A panel, shown on Sources for every source with write access and again on the Connect step of the mapping wizard when that source is chosen. `/sources?connector=ID` puts one first.

- A warning states whether ELLA reads the source now. The grants are a table with the object names masked; administrators can show the full names.
- Two lists say what ELLA does (checks every request as read-only in the request layer, blocks and logs anything else, rechecks the account) and does not do (use a write privilege, change the account, hide the warning, carry an acknowledgement over a change).
- Administrators get a form: a reason, an expiry in days (default and maximum come from `/whoami`), and a checkbox that binds the acknowledgement to the count and fingerprint shown. The button stays off until all three are set. After an acknowledgement an administrator can revoke it with a reason.
- Everyone else sees the state, the record (who, when, expiry) and a notice that only an administrator can act. They get the grant count and no names. The reason is shown to administrators only.
- The status strip keeps its warning and adds the expiry date and a Review button that opens the panel.
- The result of each action is announced in a status region and focus moves to it. The whole flow works by keyboard.

The offline mock follows the server's rules and starts as an administrator. `?mockRole=viewer|investigator|approver|admin` or the sign-in box changes the role, so each state can be tried without the API.

## Consequences

The screen hides actions a person cannot take, but the server refuses them regardless, and its message is shown. `useWho` is a hint and is never used to grant anything.
