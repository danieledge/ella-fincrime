# 0094. Discovery evaluation on real servers: results and gaps

Status: accepted, 2026-12-06. The false auto-accept it records is fixed in docs/adr/0120; the numbers below are the ones before that change.

## Context

`evals/discovery_eval.py --real` renders the generator's variants on OpenSearch 2.19 and SQL Server 2022 in docker and scores them with the same code as the in-process run. The data is synthetic and the name pools were written alongside the synonym lists, so these numbers say the real servers do not break discovery. They do not predict accuracy on an unknown estate.

## Results (12 held-out variants per backend, 150 mappable fields)

| | top-1 | top-3 | false auto-accept | flagged for review | ECE |
|---|---|---|---|---|---|
| OpenSearch | 82.0% | 98.0% | 10.8% (4 of 37) | 43% | 0.112 |
| SQL Server | 92.0% | 98.0% | 0 of 39 | 31% | 0.025 |
| in-process control, same seeds | 91.3 / 92.0% | 98.0% | 0 of 39 | 31% | 0.022 / 0.025 |

SQL Server matches its control. OpenSearch is worse for two reasons, both from the denormalised customer copy placed in every transaction document: fields such as `cust_ref.ctry_cd` are mapped to `transactions.counterparty_country` with confidence 0.99 and sometimes without a review flag. That is the false auto-accept, and it makes the top confidence band overconfident (observed 0.895 against 0.986 stated).

## Decision

Not fixed in this change. The denormalised copy is detected on the entity ("denormalised", needs you) but not carried down to the fields under it. The follow-up is to flag every proposal under a nested group whose siblings look like another entity. Until then bulk accept on a search source should be read with the QA sample.

## Not run

Elasticsearch (no image here). SQL Server on a non-default collation, Windows authentication, and TLS (tests use the plaintext allowance on loopback). Index-pattern rollover beyond six monthly generations.
