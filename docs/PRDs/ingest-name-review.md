# PRD: Ingest name review gate

## Problem

Uploading a result file immediately rebuilt standings with silent rider/team merges.

## Outcome

- Upload → `pending_review` → review screen → Confirm (Apply checkboxes default on) or re-upload and confirm.
- Cross-season `rider_name_rules` / `club_name_rules` (seeded predefined merges). Unchecked **Known** rows skip that rule for this confirm’s season rebuild only (rule stays in DB).
- Re-upload of ingested file: CSV diff + overwrite checkbox on review.
- Admin list links original CSV (v1) and latest CSV (vN). Confirm appends a version when accepted name changes alter the file.
- Confirm rewrites **every ingested export** for that season (same rule maps as the standings rebuild), not only the file under review.
- Canonical direction (including reverse): [plans/0001-name-normalisation-canonical-choice.md](../plans/0001-name-normalisation-canonical-choice.md).
- Rule delete UI: later.

## Flow

Only `ingest_status=ingested` exports feed standings; the file under review is included for similarity context via `extra_export_ids`.