# AGENTS.md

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

## Workflow

- After each task: fix docs if they drifted.
- `git pull` main before branching; tests green before `git push`.
- Before every `git push`: run [pre-push](.cursor/skills/pre-push/SKILL.md) (security sweep; secrets scan only when `secrets_check_enabled: true` in that skill).
- Prefer `uv` / `make` (see README).
- SQLite-compatible SQL only.

## Deploy

- Merges to `staging` / `main` **auto-deploy** the VPS (GitHub Actions: pull, migrate, restart). Details: [docs/deploy.md](docs/deploy.md).
- Do **not** tell the user to SSH and `git pull` on staging/prod to pick up merged work; wait for the workflow or check Actions / the site.
- Manual VPS steps are only for one-off ops (backfill, DB sync, first-time setup)—not routine “deploy this PR”.

## Layout

Vertical slices under `app/` (not `src/`): **data** / **domain** / **interfaces**.

```
app/<slice>/{data,domain,interfaces/{web,admin,scripts}}/
docs/  tests/  results/   # raw race files at repo root, not in data/
```

- **data**: read/write only. **domain**: business logic (no HTTP/CLI). **interfaces**: validate → domain → respond.
- Slices: `results`, `standings`, `events`, `riders`. Details: [docs/architecture.md](docs/architecture.md).
