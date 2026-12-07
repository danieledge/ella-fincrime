# 0181. Use cases start as a prompt and tool allow-list file

Status: proposed, 2026-12-07

## Context

ADR 0151 describes a use-case definition format. It has no loader. The proof of concept needs two use
cases on the exploration loop: exploring a source, and reviewing alerts people have already decided.

## Decision

A use case is a small YAML file under `ella_explore/usecases` with an opening question, a tool
allow-list, budgets and extra prompt rules. The loader refuses unknown keys, tools and budgets. A file
can only narrow what the caller may do. The review of decided alerts is such a file, not a graph of its
own.

## Consequences

The review's judgement is the model's. Nothing in code says what a right decision is, so its findings
are exploratory like any other and correct nothing. Point-in-time limits on evidence (use-case-platform
section 12) are not enforced: the model is told to use the alert window and is not made to.
