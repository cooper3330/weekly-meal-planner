# CLAUDE.md

Weekly meal planner: local, Claude-based app for one user that recommends weekly lunch/dinner options matching their preferences and dietary restrictions, showing each option's calories and macros, then generates a grocery list and recipes for the user's picks. It does not plan the user's whole day or enforce calorie/macro targets.

## Ground rules
- Spec-driven, with GitHub issues as the source of truth: no code without an approved `type:feature` issue (the spec) that has a `## Technical plan` comment. Specs say *what/why*; plans say *how*.
- Read `docs/constitution.md` before any design or code decision. It wins over convenience.
- Test-driven: write the tests first (including edge cases), watch them fail, then implement until they pass. Never weaken, skip, or delete a test to get green.
- Work from the GitHub issue you were assigned. Do not expand scope into unrelated work; file a new issue for that.
- Finish small fixes in the PR they belong to. A small fix or gap that comes up in a PR's own work (a missed edge case, a stale doc line, a test the change needs) is fixed in that PR: never defer it, never push it off to a follow-up PR or issue. The work is fully complete within the PR before it is called ready to merge. Stay focused: a problem unrelated to the PR's work does not join it; file a new issue for that.
- Architecture decisions are recorded as ADRs in `docs/adr/`. There are no spec files in the repo.
- Everything runs locally. No hosted backends; the only network calls are to the Claude API and, for dish photos, Wikimedia Commons (ADR 0033).
- Nutrition numbers (calories, protein, carbohydrates, fat) are computed and validated in code, never trusted from model prose alone.
- Build for one user first; keep user-owned data separable so adding users later is an extension, not a rewrite. Do not build accounts or tenancy now.
- Never commit secrets. API keys come from environment variables; `.env` is gitignored.
- Branches: `issue-<number>-<slug>`. Always create a new branch for each PR; never reuse a branch name. GitHub deletes the remote branch when its PR merges; delete the local branch too. PRs reference the issue (`Closes #N`). Never push to `main`; it is protected and every change goes through a PR.
- Merge gate: risk-based, not "a human merges everything". CI's `check` and the reviewer agent's approval gate every PR; low-risk PRs auto-merge, and PRs that touch protected paths (`.github/risk-paths`) or carry `risk:high` wait for the owner. Only PRs into `main` are gated. See `docs/workflow.md`.

## Workflow
See `docs/workflow.md`. Project statuses (the built-in `Status` field): Backlog -> Spec Review -> Ready -> Architecture -> Plan Review -> Implementation -> In Review -> Done. Epics are milestones.
