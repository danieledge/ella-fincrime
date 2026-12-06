# 0141. Activate step and the shadow report screen

Status: accepted, 2026-12-06

## Context

ADR 0131 adds releases. The wizard's last step needed to start shadow, and someone needed a place to read the report and decide.

## Decision

Step 6 Activate lists approved versions with their release state. An administrator sets the share of questions to compare (default from the policy) and starts shadow for a version; the step then links to the report. Going live is not on this step. The direct "activate without shadow" button shows only when the deployment does not require shadow, and says what it skips.

`/sources/shadow` is a new tab, Releases and shadow. Without a query it lists all releases. With `?release=ID` it shows one: the record (author, reviewers, approver, who activated and promoted, the reference used, the privilege snapshot), the shadow report, masked disagreement examples, and the history. The report shows agreement with its interval, queries compared, disagreements, source cost ratio, latency per path and each criterion as met or not met with its figure.

Promote to live needs the approver role and a person who did not write or review the mapping. The button is disabled with the reason beside it, in the same order the server checks. Retiring and the sample rate are administrator controls. While a release is in shadow against the real API the report is refreshed every five seconds; the mock adds a batch of simulated comparisons per read, since it has no traffic. Its first mapping version agrees and later ones show amount disagreements, so both outcomes can be seen offline.

## Consequences

Four people can be involved in one mapping: author, reviewer, approver and, if different, the promoter. The real-mode end-to-end test follows that path with the three tokens. Shadow output appears only as counts and masked shapes on this screen.
