# Plan: tools that change mail, opt-in per mailbox   (approved 2026-12-10)

**Status:** done (2026-12-10)

## Goal

A mailbox signed in with `--manage` gets tools that label, archive, trash, mark spam, manage
labels and edit drafts, matching Claude's built-in Gmail connector. Every other mailbox keeps
the eight read and draft tools and its two scopes. Decision: ADR 0005
(`docs/design/0005-mail-changing-tools-opt-in-per-mailbox.md`).

## Out of scope

- Send, reply and forward.
- Filters, settings and attachments.
- Deleting a received or sent message permanently.
- Google Workspace classification labels.

---

## Stage 1 — decision and plan   [done]
- [x] ADR 0005, and a note on ADR 0001 pointing to it.
- [x] This file, and the backlog's "Now" pointing at it.
- [x] The two invariants in `CLAUDE.md` reworded.
- [x] Check that Google's refresh response reports the grant's scopes.
- Acceptance: the ADR states the decision, what it amends in ADR 0001, the risks and the
  alternatives.

## Stage 2 — the opt-in and the gate   [done]
- [x] `oauth`: the manage scope; the scopes a sign-in asks for and accepts, by mode;
      `refresh_access_token` also returns the scopes Google reports — files:
      `src/gmail_mcp/oauth.py`
- [x] `--manage` on `login` and `remote link` — files: `src/gmail_mcp/cli.py`,
      `src/gmail_mcp/cloudrun.py`
- [x] The server reads the grant at start-up and `build_server` takes the answer; the
      server's instructions and `list_accounts` say which mode it is in — files:
      `src/gmail_mcp/gmail.py`, `src/gmail_mcp/server.py`, `src/gmail_mcp/remote.py`
- Acceptance: a sign-in without `--manage` asks for two scopes and refuses a grant holding
  `gmail.modify`; with it, asks for three and refuses a grant missing one; a two-scope grant,
  a failed refresh, missing scopes or an unknown scope all register exactly the eight tools.

## Stage 3 — the tools   [done]
- [x] `label_thread`, `unlabel_thread`, `label_message`, `unlabel_message`: refuse TRASH and
      SPAM, which have their own tools.
- [x] `trash_thread`, `untrash_thread`, `trash_message`, `untrash_message`.
- [x] `mark_thread_spam`, `unmark_thread_spam`, `mark_message_spam`, `unmark_message_spam`.
- [x] `create_label`, `update_label`, `delete_label`: user labels only.
- [x] `update_draft` (keeps the draft's thread and reply headers), `delete_draft`.
- Acceptance: three scopes register exactly the eight plus these seventeen; each makes the
  expected call, names the mailbox in results and errors, and rejects a bad id before any
  request; no tool in either mode sends, or deletes a received or sent message.

## Stage 4 — docs   [done]
- [x] `README.md`: both tool lists, what opting in risks, approval advice for the new tools.
- [x] `docs/setup.md`, `docs/remote.md`: `--manage`, and turning it off.
- [x] `CHANGELOG.md`, Unreleased.
- [x] Check whether the sandboxed mail folder's settings (ADR 0002) list tools by name.
- Acceptance: a reader can opt a mailbox in and out from the docs alone; links resolve.

## Stage 5 — review   [done]
- [x] `minnel:code-reviewer` on the branch diff; findings fixed.

## Stage 6 — first real run (owner)   [done]
- [x] `remote deploy`, then `remote link --relink --manage`, on one mailbox. `list_accounts`
      then reports `can_change_mail: true`, which shows Google sends the grant's scopes on a
      refresh.
- [x] From claude.ai: label, archive, trash and untrash a test message; edit and delete a
      test draft.
- [x] The other mailbox still lists eight tools (redeployed; to confirm in claude.ai).
- [x] Update a reply draft (changing its subject) and a draft that isn't a reply.
- [x] Try `label_message` with `trash` in lower case: the server refuses it.
- [x] Whether claude.ai shows the new tools without removing and re-adding the connector.
- [x] Mark a test message as spam and back: it behaves as Gmail's own button does.
- [x] `update_draft` on a draft written in Gmail with formatting, and on one with an
      attachment: the first loses only formatting, the second is refused.
- [x] Opt out: `remote link --relink` without `--manage`. The service drops back to the eight
      tools and `list_accounts` reports `can_change_mail: false`.
- [ ] Skipped, since no mailbox is linked locally: opt in a mailbox linked with
      `gmail-mcp login`: `login --relink --manage`, then
      `remote refresh-token` if it is deployed. Needs a mailbox linked locally; skip it, and
      say so here, if none is.
- Acceptance: every item holds. Met for all but the skipped one.

---

## Deviations
- 2026-12-10, Stage 2 — `cloudrun.py` needed no change: `remote link` takes its sign-in as a
  function, so `--manage` is passed where `cli.py` builds it.

- 2026-12-10, Stage 3 — seventeen tools, not fifteen: the plan's table listed seventeen and
  miscounted. `update_label` and `delete_label` ask Gmail for the label's type first and refuse
  a system label, at the cost of one extra request.
- 2026-12-10, Stage 4 — the mail folder's settings do list tools by name, so `docs/setup.md`
  gained the `ask` rules for the new tools.
- 2026-12-10, Stage 5 — checks run on 398f13e before the review: `uv sync --locked` ok;
  `uv run pytest` 262 passed; `uv run ruff check .` all checks passed;
  `uv run ruff format --check .` 41 files already formatted; a link and anchor check of the
  README, guides, ADRs, plan, backlog and changelog found 0 problems.
- 2026-12-10, Stage 5 — the review found no Critical issue and six Warnings, all fixed: tests
  for the gate's wiring in `serve` and `serve-http`; an empty answer is accepted only from a
  delete; `update_draft` refuses a draft with an attachment or another From address;
  `unlabel_*` are marked destructive; the guides cover a token shared with the deployed server
  and re-adding the connector. Also taken: TRASH and SPAM refused in any case, and any failure
  reading the grant means the eight tools. Not taken: a retry in `grant_manages`, a fallback
  id in results, printing the mode in `status`, renaming `server.addresses`.
- 2026-12-10, Stage 5 — checks on the fixed tree (this commit): `uv sync --locked` ok;
  `uv run pytest` 274 passed; `uv run ruff check .` all checks passed;
  `uv run ruff format --check .` 42 files already formatted; links and anchors 0 problems.
- 2026-12-10, Stage 5 — the reviewer's re-run on the fixes found no Critical issue and two
  Warnings, both fixed and checked by hand against the findings: `update_draft` also refuses
  an inline or non-text part, a Reply-To and a From it can't read as this address alone; the
  guides no longer suggest separate tokens for one mailbox. Checks on that tree (this
  commit): `uv sync --locked` ok; `uv run pytest` 280 passed; ruff check and format clean;
  links and anchors 0 problems.
- 2026-12-10 — after the review, the invariant on deletion was reworded at the owner's
  request: a draft and a label are the only things a tool deletes permanently, never a
  received or sent message. The earlier wording, "a message or thread", read as covering a
  draft's message, which `delete_draft` does delete.
- 2026-12-10, Stage 6 — the owner ran `remote deploy` and `remote link --relink --manage` on
  one mailbox, 2 min 40 s in all, exit 0. The consent URL asked for the three scopes, the new
  token was stored and the service rolled to it, and the endpoint check passed (401 without a
  token, 200 on `/health`). `list_accounts` through the connector then reported
  `can_change_mail: true`, so Google does send the grant's scopes on a refresh. The other
  mailbox, not yet redeployed, answered with the old code.
- 2026-12-10, Stage 6 — alongside the plan, at the owner's request: `gmail-mcp remote` now
  passes `gcloud`'s progress through a pipe, so it prints plain lines and no spinner. The
  owner's redeploy of the second mailbox showed it: each stage on one line of dots, exit 0,
  and that mailbox now runs the new code with eight tools. The reviewer found no Critical
  issue and two Warnings, both fixed: an interrupt kills the command again, and a program
  that can't start leaves no descriptor open. Progress is also relayed as it arrives, not a
  line at a time. Checks on that tree (this commit): `uv sync --locked` ok; `uv run pytest`
  285 passed; ruff check and format clean.
- 2026-12-10, Stage 6 — in claude.ai the opted-in mailbox reported `can_change_mail: true`
  and offered the eight tools plus the seventeen; the other reported `false` and the eight.
  The new tools appeared on the connector's page without re-adding it. That page also showed
  an **Always ask** setting that asks even in auto mode, so the docs now recommend it over
  **Needs approval** for every tool that writes.
- 2026-12-10, Stage 6 — the owner ran the tools from claude.ai against the opted-in mailbox,
  each call approved by hand. All behaved as designed:
  - `create_label`, then `label_thread` and `unlabel_thread` (archive) on a test thread; each
    result listed the message's labels.
  - `trash_thread` and `untrash_thread`. Untrashing a thread that was archived when trashed
    doesn't restore INBOX.
  - `mark_thread_spam` moved it out of the inbox and `unmark_thread_spam` back. A user label
    stayed on the message in Spam, where Gmail's own button would have removed it. Whether
    the thread showed in Gmail's Spam folder wasn't checked by eye.
  - `label_message` with `trash` in lower case was refused before any request.
  - `update_draft` kept a reply draft in its thread with a new subject, and updated a
    standalone draft; Gmail gives the draft a new message id each time and keeps its draft id.
  - A draft written in Gmail with formatting was updated; one with an attachment was refused.
  - `delete_draft`, `update_label` and `delete_label` worked, and deleting INBOX was refused.
  - The other mailbox had no tool to add a label.
  The message-level tools other than `label_message` weren't run; they differ from the
  thread ones only in the URL. Still to do: opting out. No mailbox is linked with
  `gmail-mcp login`, so that route stays untried.
- 2026-12-10, Stage 6 — the owner opted the mailbox out again with `remote link --relink`, in
  32 s, exit 0. The consent URL asked for the two scopes only, the service rolled to the new
  token, and `list_accounts` through the connector reported `can_change_mail: false`. The
  run also showed the live relay of `gcloud`'s progress: one line of dots per stage, no
  spinner.

## Decisions
- 2026-12-10 — Match the built-in connector's tools, label rename and delete included — the
  owner's choice over a recoverable-only set.
- 2026-12-10 — Draft update and delete sit behind the same opt-in — one switch per mailbox.
- 2026-12-10 — Google's OAuth guide for installed apps shows `scope` in the refresh response
  but doesn't say it is always present, so the gate treats its absence as not opted in.

## Corrections
