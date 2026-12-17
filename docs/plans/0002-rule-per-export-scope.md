# Handoff: per-export scope for name rules (“David fix”)

**Status:** Implemented (see [ADR 0002](../adr/0002-rule-export-scope.md)). **Supersedes part of** [ADR 0001](../adr/0001-admin-name-rules-selective-round-apply.md) (CSV rewrite applying **all** active rules on selected exports).

## Problem (operator story)

1. Add rule **David → Dave**, uncheck **round 1** (real David in round 1).
2. Later add **Billy → Bill**, check **round 1** to update that file.
3. **Today:** round 1 rebuilds from v1 with **every active rule**, so David in round 1 becomes Dave — the round-1 exclusion from step 1 is lost.
4. **Wanted:** each normalisation stores **which races it applies to**; rebuilding round 1 for Billy only applies rules **in scope for round 1**.

## Product decisions (from product owner)

| Topic | Decision |
|-------|----------|
| Persistence | Store scope in DB: rule X applies to export IDs (races) `{a,b,c}` for a season. |
| Ingest review | When a merge is confirmed and saved as a rule, **default scope = all ingested exports for that season** (not only the file under review). |
| Admin name-rules | Same modal pattern as today, but checked races **persist as scope** and are the place to fix edge cases (drop round 1 from David→Dave permanently). |
| Rebuild | When rewriting exports from v1, for each export apply only rules whose scope **includes that export_id**. Still **full-season** standings refresh after any CSV updates ([ADR 0001](mdc:../adr/0001-admin-name-rules-selective-round-apply.md)). |
| Riders | `NormalisationReason` required on manual add (enum checkboxes) — **already shipped** locally; may need commit. |

## Current code (what to change)

- **Bug lever:** [`rebuild_selected_exports_from_v1`](../app/participants/domain/rule_apply.py) calls `build_stored_maps(load_rules(session))` once and applies the same maps to every selected export.
- **Global maps:** [`build_stored_maps`](../app/participants/domain/name_normalisation.py) — all active rules, no per-export filter.
- **CSV apply:** [`apply_maps_to_csv`](../app/results/domain/ingest_review.py).
- **Ingest rule upsert:** [`upsert_accepted_suggestions`](../app/participants/domain/name_normalisation.py) — no scope rows.
- **Admin apply:** [`app/participants/interfaces/admin/routes.py`](../app/participants/interfaces/admin/routes.py) preview/apply; modal in [`templates/admin/name_rules_apply_dialog.html`](../templates/admin/name_rules_apply_dialog.html).
- **Models:** [`RiderNameRule` / `ClubNameRule`](../app/participants/data/models.py) — global identity only; no scope table yet.
- **Tests:** [`tests/test_admin_name_rules.py`](../tests/test_admin_name_rules.py) — add **David + Billy** regression; extend ingest tests for default scope.

## Proposed data model

New join tables (Alembic migration, SQLite-safe):

```text
rider_name_rule_exports (rule_id FK, export_id FK, PK(rule_id, export_id))
club_name_rule_exports   (rule_id FK, export_id FK, PK(rule_id, export_id))
```

- `export_id` → `result_exports.id` (ingested race file; year implied via `events`).
- **No row** for a rule + export ⇒ rule **does not** apply on that export (after migration/backfill strategy below).
- Optional index on `export_id` for “rules for this export” lookups.

**Backfill (existing rules):** for each active rule, insert scope = all **ingested** exports in each season where raw **or** canonical appears in that export’s **v1** CSV (same matching as `list_exports_for_rider_rule_apply`). Preserves today’s effective behavior before operators narrow scope.

## Domain API (suggested)

Add to `app/participants/domain/` (new module or extend `rule_apply.py` / `name_normalisation.py`):

1. `set_rider_rule_export_scope(session, rule_id, export_ids: set[int])` — replace rows for rule; validate ingested + year consistency if needed.
2. `export_ids_in_scope_for_rider_rule(session, rule_id) -> set[int]`
3. `build_stored_maps_for_export(session, export_id) -> (rider_map, team_map)` — active rules only, filtered by join table.
4. Change `rebuild_selected_exports_from_v1` to call **per-export** maps:
   ```python
   for export in selected:
       rider_map, team_map = build_stored_maps_for_export(session, export.id)
       after = apply_maps_to_csv(baseline, rider_map, team_map)
   ```

**Standings re-parse:** confirm whether [`refresh_season_from_exports`](../app/standings/domain/refresh_from_exports.py) / [`persist_season_results`](../app/standings/domain/standings/domain/persist_season.py) re-applies global maps after CSV read. If yes, either (a) pass per-export maps into parse path, or (b) ensure CSV post-rewrite is the sole source and disable double-apply — **investigate first**; mismatch here causes subtle bugs.

## Ingest review

On **Confirm** after `upsert_accepted_suggestions` / accepted merges:

1. Determine `year` for confirm.
2. For each new/updated rule, `set_*_rule_export_scope` = **all ingested** `export_id`s for that `year` (from `repository.list_exports_for_year` + `INGEST_STATUS_INGESTED`).
3. Keep existing season-wide `rewrite_season_export_csvs` **or** switch to v1 + per-export maps (optional; separate from scope persistence but should be consistent long-term).

UI: no change required if default is automatic; document in ingest PRD.

## Admin name-rules UI/HTTP

Refactor modal semantics:

| Today (misleading) | Target |
|--------------------|--------|
| Checkboxes = “rewrite these files **this time**” only | Checkboxes = **persisted scope** for this rule (which races this merge applies to) |
| Rebuild uses all active rules | Rebuild selected exports using **per-export** maps |

Suggested flow:

1. **Preview** — list relevant exports (unchanged matching logic); pre-check boxes from **stored scope** (or all relevant if new rule).
2. **Apply** — upsert rule + **save scope** from `export_ids` + rebuild **union of (selected for rebuild)** OR rebuild **all exports whose scope changed** — product choice:
   - **Recommended:** rebuild exactly the exports in the POST `export_ids` (operator explicitly chosen races to refresh now), but maps filtered by **new** scope when rewriting each file.
3. **Rule list** — “Races” column should show **scope**, not only “raw name still in CSV” (may diverge after narrowing scope).

Update dialog copy: remove “all active merge rules”; say each file is rebuilt from v1 with **only merges that apply to that race**.

## ADR / docs

- Add **`docs/adr/0002-rule-export-scope.md`** (accepted when implemented); note ADR 0001 CSV bullet is narrowed.
- Update [`docs/PRDs/admin-name-rules.md`](../PRDs/admin-name-rules.md), [`docs/PRDs/ingest-name-review.md`](../PRDs/ingest-name-review.md), [`docs/architecture.md`](../architecture.md).

## Test plan (must-have)

1. **David regression** — Two rounds, v1 has “David” in both. Scope David→Dave to **export round 2 only**. Scope Billy→Bill to round 1. Rebuild round 1 only → round 1 CSV: David unchanged, Billy→Bill applied; round 2 unchanged on disk until rebuilt.
2. **Ingest default scope** — Confirm new rule → join rows for **all** ingested exports that season.
3. **Narrow scope on admin** — Uncheck round 1 in modal → scope rows removed → rebuild round 2 still merges; round 1 never gets David→Dave on later rebuilds.
4. **Backfill migration** — seeded rules get expected export_id set.

Use `# Setup` / `# Run` / `# Check` in pytest ([AGENTS.md](../../AGENTS.md)).

## Out of scope (unless asked)

- Per-round rule identity via `event_id` on `rider_name_rules` (old model) — prefer join table.
- Partial standings engine.
- “Apply only the rule being edited” without scope table (insufficient for persistent David case).

## Repo hygiene

- [AGENTS.md](../../AGENTS.md): imports at module top only (no mid-function imports).
- Run `tests/test_admin_name_rules.py` + ingest tests + migration on fresh DB.
- `staging` may be ahead of `main` for name-rules work; new PR from `staging` or fresh branch after pull.

## Acceptance

Operator can persist **David→Dave on rounds 2–3 only**, then update **round 1** for another merge without David in round 1 being rewritten to Dave, with standings refreshed for the season after CSV changes.