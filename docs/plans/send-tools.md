# Plan: send, reply, forward and attachment download   (approved 2026-12-10)

**Status:** in progress — Stage 2 of 7

## Goal

A mailbox signed in with `--send` gets tools that send, reply and forward, matching Claude's
built-in Gmail connector. Every mailbox gets attachment download. A mailbox that hasn't
opted in still has no tool that sends. Decision: ADR 0006
(`docs/design/0006-sending-mail-opt-in-per-mailbox.md`).

## Out of scope

- Attaching a new file to outgoing mail, and inline images.
- Gmail signatures and send-as addresses.
- Scheduled sending.
- Google Workspace classification labels.

---

## Stage 1 — decision and plan   [done]
- [x] ADR 0006, and notes on ADRs 0001 and 0005 pointing to it.
- [x] This file, and the backlog's "Now" pointing at it.
- [x] The invariants and opening of `CLAUDE.md` reworded.
- [x] Check how the pinned MCP library returns binary content from a tool.
- Acceptance: the ADR states the decision, what it amends, the risks and the alternatives.

## Stage 2 — the opt-in and the gate   [current]
- [ ] `oauth`: the send scope; the scopes a sign-in asks for and accepts, by flags; one
      function from the granted scopes to what the mailbox may do — files:
      `src/gmail_mcp/oauth.py`
- [ ] `--send` on `login` and `remote link` — files: `src/gmail_mcp/cli.py`
- [ ] `build_server` takes the capabilities; the instructions and `list_accounts` report
      `can_send` — files: `src/gmail_mcp/server.py`, `src/gmail_mcp/remote.py`
- Acceptance: each of the four flag combinations asks for and accepts exactly its scopes;
  the four scope sets register four tool sets, and anything else the eight.

## Stage 3 — the sending tools   [not started]
- [ ] The message builder takes an HTML body and attachment parts — files:
      `src/gmail_mcp/mime.py`
- [ ] `send_message`, `reply`, `forward`; `html_body` on `create_draft` and `update_draft`
      — files: `src/gmail_mcp/gmail.py`, `src/gmail_mcp/server.py`
- Acceptance: the tests listed under "Tests" pass, and no tool of a mailbox without
  `--send` can reach a send endpoint.

## Stage 4 — attachment download   [not started]
- [ ] `get_message` and `get_thread` list each attachment's id, type and size.
- [ ] `download_attachment`, in every mailbox, with a size cap.
- Acceptance: the tool returns the attachment's bytes, refuses one over the cap, and makes
  only GET requests.

## Stage 5 — docs   [not started]
- [ ] `README.md`, `docs/setup.md`, `docs/remote.md`, `CHANGELOG.md` (Unreleased), and two
      backlog items for what is out of scope.
- Acceptance: a reader can opt a mailbox in and out from the docs alone, and the docs say
  what an opted-in mailbox risks.

## Stage 6 — review   [not started]
- [ ] Record the checks run; `minnel:code-reviewer` on the branch diff; fixes.
- Acceptance: no Critical finding outstanding.

## Stage 7 — first real run (owner)   [not started]
- [ ] `remote link --relink --manage --send` on one mailbox: `list_accounts` reports
      `can_send: true`, which shows Google lists `gmail.send` beside `gmail.compose`.
- [ ] Send, reply, reply to all and forward a message with an attachment, to the owner's
      other address. Send a draft that already exists.
- [ ] Download an attachment in claude.ai, of a text type, an image and a PDF.
- [ ] The other mailbox has no tool that sends.
- [ ] **Always ask** on the sending tools in Research mode and in a scheduled task.
- [ ] Opt out: a relink without `--send` removes the tools.
- Acceptance: every item holds.

---

## Tests

Written before the code they cover, and seen failing.

- A sign-in asks for and checks the right scopes for each flag combination.
- No sending tool is registered unless the grant holds `gmail.send`; replacing the gate
  with a constant fails a test.
- Each sending tool makes the expected call, sets From to the mailbox, names the alias in
  results and errors, and refuses a header with a line break and a bad id before any request.
- `reply` to all: the right recipients, including when replying to one's own message.
- `forward` carries each attachment byte for byte and refuses an original over the cap.
- `download_attachment` returns the bytes, refuses over the cap, and only reads.

## Deviations

- 2026-12-10, Stage 1 — `mcp` 2.3.0 lets a tool return content blocks: text, an image, or
  an embedded resource holding base64 bytes. What claude.ai does with the last two from a
  custom connector is checked in Stage 7, not by a throwaway tool now, so the owner signs
  in once.

## Decisions

- 2026-12-10 — `--send` is separate from `--manage` (owner).
- 2026-12-10 — scope is send, reply, forward and download; new outgoing attachments and
  signatures wait (owner).
- 2026-12-10 — `reply` doesn't quote the original, as `create_draft` doesn't.
