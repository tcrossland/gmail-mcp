# Plan: mail filters   (approved 2026-12-12)

**Status:** in progress — Stage 3 of 4

## Goal

Every mailbox can list its Gmail filters; a mailbox signed in with `--filters` can also create
and delete them, within the actions ADR 0009 allows. Decision: ADR 0009
(`docs/design/0009-mail-filters-opt-in-per-mailbox.md`).

## Out of scope

- Filters that forward, add `TRASH` or add `SPAM` (refused by the owner, 2026-12-12).
- Updating a filter in place: Gmail has no update method.
- Forwarding addresses, auto-forwarding, the vacation responder and other settings.

---

## Stage 1 — decision and plan   [done]
- [x] ADR 0009, and a note on ADR 0005 pointing to it.
- [x] This file, and the backlog's "Now" pointing at it.
- [x] The invariants in `CLAUDE.md` reworded.
- Acceptance: the ADR states the decision, what it amends, the risks and the alternatives.

## Stage 2 — `list_filters`   [done]
- [x] A read-only tool for every mailbox: each filter's id, criteria and actions, label ids
      named — files: `src/gmail_mcp/gmail.py`, `src/gmail_mcp/server.py`
- Acceptance: the tool is in every mailbox's set; labels are named; tests pass.

## Stage 3 — the opt-in and the writing tools   [current]
- [ ] `oauth`: the filters scope, and every combination of the three flags — files:
      `src/gmail_mcp/oauth.py`
- [ ] `--filters` on `login` and `remote link`, plumbed as `--manage` and `--send` are —
      files: `src/gmail_mcp/cli.py`, `src/gmail_mcp/cloudrun.py`, `src/gmail_mcp/remote.py`
- [ ] `create_filter` and `delete_filter`, offered only with the grant; `list_accounts`
      reports it — files: `src/gmail_mcp/gmail.py`, `src/gmail_mcp/server.py`
- Acceptance: each of the eight flag combinations asks for and accepts exactly its scopes;
  refused actions make no request; tests pass.

## Stage 4 — docs, review and the owner's check   [not started]
- [ ] `docs/tools.md`, `docs/setup.md`, `docs/remote.md`, README, SECURITY.md, CHANGELOG,
      backlog
- [ ] `minnel:code-reviewer` at high, on the branch diff
- [ ] Owner: sign a mailbox in again with `--filters`; create, list and delete a harmless
      filter
- Acceptance: the Definition of Done holds; the owner's check passes.

---

## Deviations
- 2026-12-12, Stage 2 — checks on the Stage 2 tree: `uv sync --locked` clean; `uv run pytest`
  881 passed; ruff check and format clean; `uv run ty check src` clean.

## Decisions
- 2026-12-12 — `create_filter` refuses `forward`, adding `TRASH` and adding `SPAM` — because a
  steered chat could otherwise set up silent forwarding or deletion of future mail (owner).

## Corrections
