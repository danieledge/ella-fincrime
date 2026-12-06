# 0112. Defining a term in the chat

Status: accepted, 2026-12-06

## Context

The define_concept prompt only offered Cancel.

## Decision

A small form (name, synonyms, entity, one condition, sentence) with a Preview that calls the preview endpoint and shows the count. Submitting answers the paused run with choice define and the definition; the server creates a personal draft, usable at once and labelled as an assumption. A confirm_concept prompt offers keep, discard and an edit form that saves a new personal draft version. Sharing is a separate details block that promotes then submits for review; the text says an approver other than the author must approve. A viewer role sees the server refusal.

## Consequences

Only one-condition definitions can be edited in the form. Other shapes are kept as they are.
