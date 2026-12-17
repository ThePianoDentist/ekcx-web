# PRD: Admin control of name normalisation

## Problem

Cross-season rider/club merge rules live in `rider_name_rules` / `club_name_rules`. Operators need to add rules, enable or disable them, and apply changes to **selected ingested rounds** when the same name refers to different people in different races (joiners, leavers, mistaken merges).

## Outcome

- `/admin/name-rules/` hub; `/admin/name-rules/riders` and `/admin/name-rules/teams` list rules separately (newest first, active/inactive filter).
- **Add rule** form on each list page; **toggle** opens a preview instead of saving immediately.
- **Preview → modal → apply:** ingested exports for the selected year where the rule’s raw and/or canonical spelling appears in **v1** CSV text are listed with **team** per race (all checked by default). Admin unchecks rounds to exclude, confirms overwrite when updating at least one race, then selected files rebuild from **v1** with **all active** rules; **full season** standings refresh runs after CSV updates.
- Inactive rules are not applied to ingest, review, or rebuild maps.
- Each rule shows ingested rounds/files for the selected season with links to per-export row editing.
- `/admin/results/exports/{id}/names` and placements edits unchanged; export save still runs full-season refresh on confirm.

## Flow

1. Admin adds a rider merge → preview lists matching rounds → confirms → rule saved, selected exports rewritten from v1, standings refreshed.
2. Admin turns a rule off → preview → selects only rounds where the identity should revert → v1 + remaining active rules applied on those files → standings refreshed.
3. No matching ingested races → rule saved only (“Save rule only”), no CSV version bumps.

## Tradeoffs

- Rebuilding from **v1** on selected exports **drops manual per-row name edits** made after upload on those files.
- Non-selected exports keep current `csv_text`; full-season standings re-parse reflects mixed identity across rounds (intentional).

## Not in scope

Hard delete, `name_normalisations` participant table, event-scoped rule editing on this page.