<!--
  CLAUDE.md — starter template.
  Drop in at the project root as `CLAUDE.md`, then fill the < > placeholders.

  KEEP THIS LEAN. This file loads on EVERY turn. If something applies to only part
  of the codebase, or only sometimes, it does NOT belong here:
    - conditional / path-specific rules  -> .claude/rules/
    - explanatory architecture           -> docs/architecture.md (linked below)
    - detailed specs and plans           -> docs/plans/
  A good ceiling is roughly one screen. If it grows past that, move things out.
-->

# gmail-mcp

Multi-account Gmail access for Claude through an MCP server, local for Claude Code or on the
owner's own Cloud Run for claude.ai: read and draft in several
Gmail and Google Workspace mailboxes, each under an alias, with no hosted third party holding
access to the mail. It never sends mail.

## Invariants

- No tool that sends, deletes or labels mail is exposed, in any mailbox.
- OAuth scopes are `gmail.readonly` and `gmail.compose` only.
- Tokens and client secrets never go in the repo or in a synced folder.
- Third-party code and dependencies are pinned to a reviewed version or commit.
- Claude never performs a Google sign-in, consent screen, Cloud console or `gcloud` step: it
  writes the steps and stops.
- Every tool result names the mailbox alias it came from.

Architecture (components, diagrams, rationale): see `docs/architecture.md`.
Reference it on demand — do not paste it here, and do not `@`-import it (that pulls
the whole document into every turn).

## Commands

- Build: `uv sync --locked`
- Test: `uv run pytest`
- Lint / format: `uv run ruff check . && uv run ruff format --check .`
- Run: `uv run gmail-mcp serve --alias <alias> --email <address>` (needs a linked mailbox;
  see `docs/setup.md`)
- Run over HTTP: `GMAIL_MCP_TOKEN_SHA256=<sha256> uv run gmail-mcp serve-http --alias <alias>
  --email <address> --public-host 127.0.0.1:8080` (deployment: `docs/remote.md`)
- Deploy to Cloud Run: `uv run gmail-mcp remote deploy|rotate|refresh-token|remove ...`, run by
  the owner only (it drives their `gcloud`); tests use a fake runner, `tests/test_cloudrun.py`

## Conventions

- British English, direct and terse, in docs, user-facing strings and comments. Dates as ISO
  `YYYY-MM-DD`.
- Code style: `ruff format` and the rules in `pyproject.toml`. Python 3.15.
- Commit style: Conventional Commits, imperative mood, one concern per commit.
- Changelog: Keep a Changelog with SemVer and ISO dates, `CHANGELOG.md` at the root.
- <Anything non-obvious about how the project is laid out.>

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

- Architecture: `docs/architecture.md`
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
