# Plan: mail filters   (approved 2026-12-12)

**Status:** done (2026-12-12) — list_filters for every mailbox, and create_filter and
delete_filter behind --filters, merged in PR 20 and checked live; no stage cut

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

## Stage 3 — the opt-in and the writing tools   [done]
- [x] `oauth`: the filters scope, and every combination of the three flags — files:
      `src/gmail_mcp/oauth.py`
- [x] `--filters` on `login` and `remote link`, plumbed as `--manage` and `--send` are —
      files: `src/gmail_mcp/cli.py`, `src/gmail_mcp/remote.py`
- [x] `create_filter` and `delete_filter`, offered only with the grant; `list_accounts`
      reports it — files: `src/gmail_mcp/gmail.py`, `src/gmail_mcp/server.py`
- Acceptance: each of the eight flag combinations asks for and accepts exactly its scopes;
  refused actions make no request; tests pass.

## Stage 4 — docs, review and the owner's check   [done]
- [x] `docs/tools.md`, `docs/setup.md`, `docs/remote.md`, README, SECURITY.md, CHANGELOG,
      backlog
- [x] `minnel:code-reviewer` at high, on the branch diff
- [x] Owner: sign a mailbox in again with `--filters`; create, list and delete a harmless
      filter
- Acceptance: the Definition of Done holds; the owner's check passes.

---

## Deviations
- 2026-12-12, Stage 2 — checks on the Stage 2 tree (a7bed72): `uv sync --locked` clean;
  `uv run pytest` 881 passed; ruff check and format clean; `uv run ty check src` clean.

- 2026-12-12, Stage 3 — `cloudrun.py` needed no change: `remote link` passes its sign-in in.
  Checks on the Stage 3 tree (6a366ec): `uv sync --locked` clean; `uv run pytest` 918
  passed; ruff check and format clean; `uv run ty check src` clean.

- 2026-12-12, Stage 4 — the high review (on a05e805) found no Critical and five Warnings,
  all fixed: the `--manage` invariant now names mail, labels and drafts; the docs say what a
  stolen `gmail.settings.basic` token can do with filters; `never_spam` and deleting an
  owner's filter are named as risks; `create_filter` answers from Gmail's reply when the
  label read fails; `delete_filter` gives the whole filter. `never_spam` stays: the
  approved plan allowed it. Checks on the fixed tree (5e75cae):
  `uv sync --locked` clean; `uv run pytest` 925 passed; ruff check and format clean;
  `uv run ty check src` clean. The re-run on 5e75cae found no Critical or Warning; its two
  wording suggestions are applied, with the same checks clean (925 passed).
- 2026-12-12, Stage 4 — owner's live check on the deployed branch (revision 00025, token
  with all five scopes): `create_filter` made a mark-read filter for nobody@example.invalid,
  `list_filters` showed it, `delete_filter` removed it and gave it back whole, and
  `add_label_id` TRASH was refused before Gmail was asked. It found a bug: with no filters,
  Gmail answers `filters.list` with an empty body, which `list_filters` took for an error.
  Fixed, with a test that fails without the fix; 926 passed, other checks clean.
- 2026-12-12, Stage 4 — main redeployed as revision 00027: `list_filters` gave an empty list
  for the mailbox with no filters, confirming the fix.

## Decisions
- 2026-12-12 — `create_filter` takes one named argument per allowed action, not label ids, so a
  call has no way to ask for `TRASH`, `SPAM` or forwarding; `add_label_id` must be a user
  label, checked with Gmail before the filter is made.
- 2026-12-12 — `create_filter` refuses `forward`, adding `TRASH` and adding `SPAM` — because a
  steered chat could otherwise set up silent forwarding or deletion of future mail (owner).
- 2026-12-12 — `never_spam` stays, as the approved plan allowed; the docs name it as a risk.
- 2026-12-12 — an empty body from `filters.list` reads as no filters, on that path alone
  (`EMPTY_WHEN_NONE`), so an empty reply elsewhere is still an error.

## Corrections
