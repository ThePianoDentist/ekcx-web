---
status: accepted
---

# Admin name rules: selective round apply with v1 CSV rebuild

Cross-season rider and club merge rules live in `rider_name_rules` / `club_name_rules`. The admin name-rules pages must let operators **add** rules and **enable or disable** them without re-uploading results, including when **people who share a name are not the same rider across the whole season** (joiners, leavers, or mistaken merges). We will add manual rule create/upsert on the riders and teams list pages, and replace “toggle only / edit exports yourself” with a **preview → modal → apply** flow: the admin picks **which ingested races** to rewrite, sees **team** per race, confirms overwrite, then we rebuild standings.

**Decisions**

- **Scope:** Riders and teams share the same UX (both list pages).
- **Rule persistence:** Global rules only (`event_id` null, empty rider `category`; club uniqueness on `raw_name`). Duplicate raw → **upsert** (update canonical, reactivate, `source` e.g. `admin-name-rules`). No relevant races this season → **still save** the rule.
- **Round picker:** Native `<dialog>` after server **preview**; list only **ingested** exports for the selected year where the rule’s **raw and/or canonical** spelling appears in that file’s CSV (match against **version 1** text when present, same baseline as rebuild). **All listed races checked by default**; admin unchecks rounds to exclude. Each row shows `export_link_label` and **team** from matching CSV rows (comma-separated if multiple).
- **CSV rewrite:** For **checked export IDs only**, set body from **v1 original upload** (fallback: current `csv_text`), then `apply_maps_to_csv` with **all currently active** rules, then `record_csv_version` if text changed. Toggle preview/simulation uses the rule set **as it will be after** apply (e.g. turning a rule off excludes it from maps when listing impact).
- **Standings:** **Full season** `refresh_season_from_exports` after apply—not a partial standings engine. Non-selected exports keep their existing `csv_text`; only selected files snap to v1 + active rules.
- **Safety:** When the season has ingested exports and the admin selected at least one race to rewrite, require the same **`confirm_overwrite`** contract as export name save / ingest confirm.
- **HTTP shape:** Two-step **preview POST** then **apply POST** (testable, no SPA). Deprecate immediate toggle POST that only flips `is_active`.
- **Out of scope for this ADR:** Ingest review **Confirm** keeps its existing forward rewrite on current CSV (optional later: unify on v1 for all paths). Hard delete, event-scoped rules, inline rule editing.

**Considered options**

- **Season-wide rewrite on every rule change:** Rejected; does not support “same name, different person in some rounds.”
- **Forward-only rewrite on current CSV (no v1):** Rejected; disabling a rule cannot restore raw spellings once merges were applied.
- **Partial standings recompute only:** Rejected; larger change; full re-parse is acceptable at current season size.
- **List every ingested race in the modal:** Rejected; noise; relevant-only list with all checked is enough control.
- **Leave toggle without refresh (status quo):** Rejected; operators should not maintain merges via per-export edits alone.

**Consequences**

- Rebuilding selected exports from **v1** **drops manual per-row name edits** made after upload on those files; UI and PRD should say so.
- Full standings after partial CSV updates can merge/split participants across the season based on **mixed** CSV states (intentional for selective identity).
- Preview and apply must re-validate `export_ids` (ingested, same year) to avoid drift.
- Related prior choice: ingest review **canonical spelling** radios and season-wide rewrite on confirm remain documented in [`docs/plans/0001-name-normalisation-canonical-choice.md`](../plans/0001-name-normalisation-canonical-choice.md); this ADR governs **admin name-rules** apply only.