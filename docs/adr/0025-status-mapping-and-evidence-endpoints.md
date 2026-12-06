# 0025. Status, mapping and evidence endpoints

Status: accepted, 2026-12-06

## Context

The status strip and the sources panel had fixed text, the mapping screen showed invented
proposals, and evidence chips opened nothing.

## Decision

- `GET /status`: read-only and advisory flags, the data as-of date, the model and its tier
  (`scripted` for the fake models, `hosted` otherwise), masking state, and each source with its
  health, datasets and write-access state. An acknowledged write-access warning is reported with
  who acknowledged it and when. A list of attention notes drives the strip.
- `GET /mapping` (investigators): the declared semantic model set against the column list each
  source reports. Rows are matched, missing in source, or an unmapped source field. It infers
  nothing and saves nothing. The discovery product does not exist yet, so there is no
  proposal, confidence or approval to show.
- `GET /evidence/{id}`: a masked page of the snapshot, with the content hash, a check that the
  stored snapshot still matches it, and a truncation flag. Only the owner of the run, or an
  administrator, can read it; anyone else gets 404.

## Consequences

- The mapping review is honest but plain. Review, approval and save come with discovery.
