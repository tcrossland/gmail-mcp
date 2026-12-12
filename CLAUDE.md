# gmail-mcp

Multi-account Gmail access for Claude through an MCP server, on the owner's own Cloud Run for
claude.ai first, or local for Claude Code: read and draft in several Gmail and Google
Workspace mailboxes, each under an alias, with no hosted third party holding the Google
tokens. It sends mail only from a mailbox that opts in.

## Invariants

- A tool that sends mail is exposed only in a mailbox signed in with `--send`. Tools that
  label, trash or delete mail, labels or drafts are exposed only in a mailbox signed in with
  `--manage`. Tools that create or delete a filter are exposed only in a mailbox signed in
  with `--filters`, and no filter a tool makes forwards, trashes or marks spam. The only
  things one deletes permanently are a draft, a label and a filter, never a received or sent
  message.
- OAuth scopes are `gmail.readonly` and `gmail.compose`, plus `gmail.modify` only for a
  mailbox signed in with `--manage`, `gmail.send` only for one signed in with `--send` and
  `gmail.settings.basic` only for one signed in with `--filters`.
- Tokens and client secrets never go in the repo or in a synced folder.
- Third-party code and dependencies are pinned to a reviewed version or commit.
- Claude never performs a Google sign-in, consent screen, Cloud console or `gcloud` step: it
  writes the steps and stops.
- Every tool result names the mailbox alias it came from.

Design decisions and their rationale: see `docs/design/`.
Reference them on demand — do not paste them here, and do not `@`-import them (that pulls
each whole document into every turn).

## Commands

- Build: `uv sync --locked`
- Test: `uv run pytest`
- Lint / format: `uv run ruff check . && uv run ruff format --check .`
- Type check: `uv run ty check src`
- Run: `uv run gmail-mcp serve --alias <alias> --email <address>` (needs a linked mailbox;
  see `docs/setup.md`)
- Run over HTTP: `GMAIL_MCP_TOKEN_SHA256=<sha256> uv run gmail-mcp serve-http --alias <alias>
  --email <address> --public-host 127.0.0.1:8080` (deployment: `docs/remote.md`)
- Deploy to Cloud Run: `uv run gmail-mcp remote link|deploy|rotate|refresh-token|remove ...`, run by
  the owner only (it drives their `gcloud`); tests use a fake runner, `tests/test_cloudrun.py`

## Conventions

- British English, direct and terse, in docs, user-facing strings and comments. Dates as ISO
  `YYYY-MM-DD`.
- Code style: `ruff format` and the rules in `pyproject.toml`. Python 3.15.
- Commit style: Conventional Commits, imperative mood, one concern per commit.
- Changelog: Keep a Changelog with SemVer and ISO dates, `CHANGELOG.md` at the root.

## Active plan

The active plan is named under "Now (this plan)" in `docs/backlog.md`.

## Working agreement

These rules govern *how* we work, not what the code does. Global working rules
(worktree hygiene, verify-before-asserting) live in `~/.claude/CLAUDE.md` or
`~/.claude/rules/` and apply alongside these; neither scope automatically overrides the
other, so keep them consistent.

- **Plan before you leap.** If the approach isn't obvious — a structural refactor, or
  anything touching an invariant in `CLAUDE.md` — drop into plan mode and agree the
  approach before editing. This is cheap; use it freely, even for a one-file change.
- **Persist a plan only when it must outlive the session.** Write `docs/plans/<name>.md`
  when the work is multi-stage or won't finish before the context compacts or you stop —
  that is what the file is for. Otherwise do the thinking and skip the file.
- **One plan file, status folded in.** Each plan is a sequence of Stages worked through
  in order; status (current stage, ticked steps, deviations, decisions) lives in the
  same file. After a compaction or restart, resume from the active plan.
- **Review before merge.** Run the `minnel:code-reviewer` subagent (`code-reviewer` if you
  copied Appendix A instead of installing the plugin) once on the final branch diff before
  any merge to the main branch, not after every change. Re-run it only where its
  description says; check any other fix against its finding yourself, and new work after
  the last re-run against the Definition of Done. The subagent runs before the human
  review. Commit the reviewer's memory notes (`.claude/agent-memory/`) on the branch: in a
  worktree, uncommitted notes are lost when the worktree is removed.
  Typo-only prose fixes count as trivial and skip review.
- **Verify, don't assume.** Run the commands in `CLAUDE.md` to confirm a change works,
  and check it against the Definition of Done, before reporting it done.

## Where to find more

- Design decisions (ADRs): `docs/design/`
- Plans (with folded status): `docs/plans/`
- Backlog: `docs/backlog.md`
- Changelog (user-facing, curated): `CHANGELOG.md` (repo root)
- Conditional rules + Definition of Done: `.claude/rules/`
- Subagents: `.claude/agents/` (`code-reviewer`, `test-writer`), or the plugin's
  `minnel:code-reviewer` and `minnel:test-writer`
- Skills (procedures and rituals): `.claude/skills/`, or the plugin's `/minnel:<name>`;
  older-format commands in `.claude/commands/`

<!--
  Maintenance: treat this file as a living spec. When a rule goes stale, delete it —
  a contradicted instruction is worse than a missing one.
-->
