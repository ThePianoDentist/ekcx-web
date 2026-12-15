# PRD: Admin control of name normalisation

## Problem

Cross-season rider/club merge rules live in `rider_name_rules` / `club_name_rules`. There was no way to deactivate a bad rule or fix a single export without re-uploading. Ingest review only covered new uploads.

## Outcome

- `/admin/name-rules/` hub; `/admin/name-rules/riders` and `/admin/name-rules/teams` list rules separately (newest first, active/inactive filter).
- Deactivate/reactivate toggles `is_active` (no season refresh on this page); inactive rules are not applied to ingest or review.
- Each rule shows ingested rounds/files for the selected season with links to per-export row editing.
- `/admin/results/exports/{id}/names` edits CSV names; `/admin/results/exports/{id}/placements` insert/remove finishers with `Pos` renumbering and season refresh on save.
- Saving name edits on an export runs a full-season refresh when ingested, after overwrite confirmation.

## Flow

1. Admin opens name rules → deactivates a merge → confirms standings refresh → season reparsed from latest CSV text on all ingested exports.
2. Admin opens export edit from a rule link → changes a rider name → confirms refresh → new CSV version recorded → season rebuilt.

## Not in scope

Hard delete, `name_normalisations` participant table, event-scoped rule editing.