---
status: accepted
---

# Admin: remove a result export (soft delete) and refresh standings

Operators sometimes upload the wrong CrossMgr file for a race category, or need to clear a round slot and upload again under a **different filename**. Today the admin list has no remove action; the only way to free a category slot is manual database surgery, and re-upload is blocked while any export row exists for that race.

## Decisions

- **Scope:** One **result export** row (one category race in one round). No bulk “delete whole round” in this ADR.
- **Soft delete (DB):** Set `removed_at` on `result_exports`; hide removed rows from listings, ingest, duplicate-race checks, and standings collection. Partial unique index on `(event_id, filename)` where `removed_at IS NULL` so the same filename can be uploaded again after remove.
- **Soft delete (disk):** When an on-disk file exists under `results/{year}/{round}/`, **move** it to `results/{year}/{round}/.removed/{export_id}_{utc}_{filename}` instead of unlinking. Recovery is manual (move file back); DB rows stay in SQLite for audit unless we add restore later.
- **Standings:** After removing an export that was **`ingested`**, run full-season `refresh_season_from_exports` from remaining **active ingested** exports. If **no** active ingested exports remain for that year, call `clear_computed_league` so public standings are empty until the next confirm.
- **Pending / never ingested:** Remove does **not** refresh standings. Require a light **“Remove this export”** checkbox only.
- **Ingested remove:** Require the same **`confirm_overwrite=yes`** contract as other admin actions that rewrite season standings.
- **HTTP:** `POST /admin/results/exports/{export_id}/remove` with `year` (+ confirm fields). Redirect to list with `msg=removed`.
- **Admin list:** `/admin/results/` lists **active DB exports only** — no rows for files that exist on disk without a `result_exports` row.
- **Name rules:** Remove does **not** delete or change `rider_name_rule_exports` / `club_name_rule_exports` scope rows (soft-deleted export keeps its `id`).
- **Confirm UX:** Checkbox only for pending vs ingested remove — no type-to-confirm.
- **Out of scope:** Restore UI, trash browser, bulk round delete, hard delete / GDPR purge, auto-prune of `.removed/`.

## Considered options

- **Hard delete DB row:** Rejected; loses version history and rule scope audit; user asked for recoverable disk copies.
- **Delete disk only, keep DB row:** Rejected; race slot and standings would stay wrong.
- **Leave standings stale when last export removed:** Rejected; operator chose clear computed tables.

## Consequences

- Removed exports still occupy disk under `.removed/` until manually cleaned up (no automated prune).
- Re-upload after remove creates a **new** export row (new `id`); new ingest review scopes attach to that id. Scopes tied to the removed export id remain in the DB but that export is excluded from rebuilds.