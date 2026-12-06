# 0071. Recommendation panel: confidence bands, indicators, trace

Status: accepted, 2026-12-06

## Context

ui-ux 7.12 asks for a confidence band with the reason it would be higher, indicator status, a reasoning trace and a citation result per claim.

## Decision

GET /triage/{id}/panel is refused with 409 until the analyst has recorded a view. Confidence is a rule, not a probability: no reasons for doubt gives high, one gives moderate, two or more give low, and each reason is returned as what would make it higher. The panel says it is not calibrated. Indicators are met, not met or could not evaluate. Claims the citation checker did not pass are returned struck. The run line gives version, model id and tier, prompt, indicator pack and rubric versions.

## Consequences

The rubric is simple on purpose and can be explained to an analyst. Calibration needs outcome data that does not exist yet.
