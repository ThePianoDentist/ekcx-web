# AGENTS.md

**Agents:** read this file at session start and before push, merge, or deploy guidance ([`.cursor/rules/agents-md.mdc`](.cursor/rules/agents-md.mdc) `alwaysApply`).

When editing AGENTS.md: stay very concise. No fluff, examples, or restating other docs.

## Style

- Docs: super concise.
- Files <1000 lines (ideally <500); suggest splits.
- Favour simplicity; avoid complex language features.
- Comments explain *why*, never *what*.
- **Imports:** module top only (after `from __future__` / stdlib / third-party / local groups). No imports inside functions, methods, or class bodies unless avoiding a documented circular-import cycle—and then fix the cycle or comment why at the import site.

## Testing

- Pytest fixtures for most setup; **polyfactory** for data.
- Each test: `# Setup:` / `# Run:` / `# Check:`.
- Minimal mocking; prefer intermediate/e2e-ish tests of whole chunks.
- **Flaky tests:** fix the assertion or test data (stable behaviour/invariants), not reruns, skips, or looser tolerances unless the product truly is non-deterministic.

## Workflow

- After each task: fix docs if they drifted.
- UI or admin flows: smoke-test in the **local browser** before merging to `main` (not only pytest).
- **Alembic:** before adding a revision, run `alembic heads`; chain `down_revision` to the single head or add a merge migration—never leave multiple heads (watch for parallel agents/branches).
- `git pull` main before branching; tests green before `git push`.
- Before every `git push`: run [pre-push](.cursor/skills/pre-push/SKILL.md) (security sweep; secrets scan only when `secrets_check_enabled: true` in that skill).
- Prefer `uv` / `make` (see README).
- SQLite-compatible SQL only.

## Deploy

- Merges to `staging` / `main` **auto-deploy** the VPS: GitHub Actions → `git pull` → [`scripts/vps-deploy.sh`](scripts/vps-deploy.sh) (`uv sync`, **`alembic upgrade head`**, `systemctl restart`). Details: [docs/deploy.md](docs/deploy.md).
- After you merge (or push) to `staging` / `main`: **watch or check** the **Deploy** workflow (`gh run list --workflow=deploy.yml`, `gh run watch`) and confirm it succeeded before telling the user anything is live or that manual deploy steps are needed.
- Do **not** tell the user to SSH, `git pull`, or `make db-upgrade` on staging/prod to pick up routine merged work—including Alembic migrations (those run in `vps-deploy.sh`).
- Manual VPS / `make db-upgrade` is only when deploy failed, you shipped outside Actions, or for one-off ops (backfill, DB sync, first-time setup)—say which case applies.

## Layout

Vertical slices under `app/` (not `src/`): **data** / **domain** / **interfaces**.

```
app/<slice>/{data,domain,interfaces/{web,admin,scripts}}/
docs/  tests/  results/   # raw race files at repo root, not in data/
```

- **data**: read/write only. **domain**: business logic (no HTTP/CLI). **interfaces**: validate → domain → respond.
- Slices: `results`, `standings`, `events`, `riders`. Details: [docs/architecture.md](docs/architecture.md).
