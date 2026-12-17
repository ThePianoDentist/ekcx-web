# ADR 0002: Per-export scope for name rules

**Status:** Accepted

## Context

Cross-season merge rules were applied globally when rebuilding CSVs from v1.

## Decision

- Scope join tables; per-export maps on rebuild; admin checkboxes persist scope; ingest defaults to season exports; standings read CSV only after rewrite; migration backfills all ingested exports per rule.

## Consequences

- Narrows ADR 0001 selective apply; operators manage scope per round.
