# 0113. Free-text notices in the web app

Status: accepted, 2026-12-06

## Context

When the gate withholds text, the assistant works from structured evidence only and may miss what the text said. A reader has to be told, where they read the answer.

## Decision

`FreeTextNotice` renders under the answer in chat and under the recommendation in triage. It says which source was left out, why (no redactor approved, redacted, or the redactor failed), what that means for the answer, and what to do. Administrators see the steps to qualify a redactor (measure with freetext_eval --qualify, set ELLA_FREE_TEXT_PIPELINE and ELLA_FREE_TEXT_QUALIFICATION, restart). Everyone else is told to ask an administrator. It renders nothing when no free text was involved. The status strip shows a short "Free text" cell with the same state. The stream reducer keeps the report from run_finished. The mock returns a withheld notice for the network question and for a finished triage run, so every path is visible offline.

## Consequences

The wording is short and fixed per state. The notice does not repeat the withheld text, so there is nothing to leak in it.
