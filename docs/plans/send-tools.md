# Plan: send, reply, forward and attachment download   (approved 2026-12-10)

**Status:** in progress — Stage 7 of 7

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

## Stage 2 — the opt-in and the gate   [done]
- [x] `oauth`: the send scope; the scopes a sign-in asks for and accepts, by flags; one
      function from the granted scopes to what the mailbox may do — files:
      `src/gmail_mcp/oauth.py`
- [x] `--send` on `login` and `remote link` — files: `src/gmail_mcp/cli.py`
- [x] `build_server` takes the capabilities; the instructions and `list_accounts` report
      `can_send` — files: `src/gmail_mcp/server.py`, `src/gmail_mcp/remote.py`
- Acceptance: each of the four flag combinations asks for and accepts exactly its scopes;
  the four scope sets register four tool sets, and anything else the eight.

## Stage 3 — the sending tools   [done]
- [x] The message builder takes an HTML body and attachment parts — files:
      `src/gmail_mcp/mime.py`
- [x] `send_message`, `reply`, `forward`; `html_body` on `create_draft` and `update_draft`
      — files: `src/gmail_mcp/gmail.py`, `src/gmail_mcp/server.py`
- Acceptance: the tests listed under "Tests" pass, and no tool of a mailbox without
  `--send` can reach a send endpoint.

## Stage 4 — attachment download   [done]
- [x] `get_message` and `get_thread` list each attachment's id, type and size.
- [x] `download_attachment`, in every mailbox, with a size cap.
- Acceptance: the tool returns the attachment's bytes, refuses one over the cap, and makes
  only GET requests.

## Stage 5 — docs   [done]
- [x] `README.md`, `docs/setup.md`, `docs/remote.md`, `CHANGELOG.md` (Unreleased), and two
      backlog items for what is out of scope.
- Acceptance: a reader can opt a mailbox in and out from the docs alone, and the docs say
  what an opted-in mailbox risks.

## Stage 6 — review   [done]
- [x] Record the checks run; `minnel:code-reviewer` on the branch diff; fixes.
- Acceptance: no Critical finding outstanding.

## Stage 7 — first real run (owner)   [current]
- [x] `remote link --relink --manage --send` on one mailbox: `list_accounts` reports
      `can_send: true`, which shows Google lists `gmail.send` beside `gmail.compose`.
- [x] Send, reply, reply to all and forward a message with an attachment, to the owner's
      other address. Send a draft that already exists.
- [x] Download an attachment in claude.ai, of a text type, an image and a PDF.
- [x] The other mailbox has no tool that sends.
- [x] A forward stays in its thread though its subject changes and it has no References.
- [x] Reply to a message with a Reply-To: refused until `to` is given.
- [x] Forward a message from Apple Mail with an attachment.
- [x] Forward a message whose attachment has a non-ASCII name: it isn't wrongly refused.
- [x] **Always ask** on the sending tools in Research mode and in a scheduled task.
- [x] Opt out: a relink without `--send` removes the tools.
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
- 2026-12-10, Stage 3 — `forward` refuses an original over 10 MB as Gmail stores it. The
  whole message is held in memory and sent as one JSON request, and Google's reference gives
  no size limit for that request, so the cap is a guess to revisit after the owner's run.
- 2026-12-10, Stage 3 — replies and forwards use bare addresses, without display names.
  `forward` sends in the original's thread, as Gmail does. The HTML version of a forward
  shows the original as plain text; the original's own HTML isn't passed on.
- 2026-12-10, Stage 3 — `send_message` with `draft_id` refuses any other field, so a call
  can't look as if it changed the draft it sends.
- 2026-12-10, Stage 3 — with the gate in `cli.py` replaced by a constant, four wiring tests
  failed; the file was restored.
- 2026-12-10, Stage 4 — `download_attachment` takes the message id and a part id, not
  Gmail's attachment id: those run to hundreds of characters and change between reads. The
  server looks the attachment up, so it knows the size before fetching and the type without
  being told. Limits: 5 MB for a file, 100,000 characters for a text one. Both are guesses
  until Stage 7 shows what claude.ai does with a file.
- 2026-12-10, Stage 5 — three backlog items, not two: an allowed-recipient list joins new
  attachments and signatures.
- 2026-12-10, Stage 6 — checks run before the review, on the commit after c848b5c that
  holds this note: `uv sync --locked` ok; `uv run pytest` 371 passed; `uv run ruff check .`
  all checks passed; `uv run ruff format --check .` 46 files already formatted; a link and
  anchor check of the changed docs, 32 links, 0 problems.
- 2026-12-10, Stage 6 — the review of 2212363 found no Critical and six Warnings, all
  fixed: `forward` dropped files from messages laid out as Apple Mail lays them out, and all
  but the first of a nested group, so it now walks every part and refuses when Gmail lists a
  file it didn't find; `reply` followed a Reply-To the owner never saw, so a reply that
  wouldn't go to the From address is refused until `to` is given, and reads show `reply_to`;
  sending a draft now checks its From and reports its recipients; three stale statements in
  the docs; tests for the HTML escaping, attachment names and forward headers; and a
  forwarded text file keeps its charset. Suggestions taken: an unknown charset no longer
  fails a forward, a forward's note reaches the plain part, and Cc never repeats To.
- 2026-12-10, Stage 6 — not changed: reply to all still copies the owner at a `+tag` or
  send-as address, since the server knows one address per mailbox.
- 2026-12-10, Stage 6 — the re-review of 6763d89 and 880f4e6 closed the six Warnings and
  raised two, both fixed and checked by hand against the findings: a file with no name and
  no attachment marking was left out of a forward unseen, so every part that isn't the body
  or a picture the HTML shows is now carried; and sending a draft asked `drafts.get` for a
  list of headers, a parameter Gmail documents only for messages. New tests fail without
  each fix. Checks on the commit holding this note: `uv run pytest` 390 passed; `ruff check`
  and `ruff format --check` clean.
- 2026-12-10, Stage 6 — left as they are: a draft edited in Gmail between the check and the
  send goes as edited, with the earlier recipients reported; a file whose name Python and
  Gmail decode differently makes a forward refuse, naming the file.
- 2026-12-10, Stage 7 — the owner deployed the branch to both services and signed one
  mailbox in with `--manage --send`; `list_accounts` reported `can_send: true`, so Google
  does list `gmail.send` beside `gmail.compose`. From claude.ai, each call approved by hand:
  - `send_message` delivered a new message, and the other mailbox received it.
  - `reply` went to the From address only, and `reply` to all added the Cc'd address and
    left this mailbox out. Both arrived in the recipient's copy of the thread.
  - `forward` carried a 180,679-byte picture named with an accent, which arrived at the same
    size. It stayed in the sender's thread; the recipient sees a new conversation.
  - `send_message` with a draft's id sent it and reported its recipients, so `drafts.send`
    takes a body of the id alone and `drafts.get` reads with `format=metadata`.
  - A reply to a newsletter with a Reply-To was refused, naming the address.
  - The other mailbox, on the same code, had nine tools and none that sends.
  - `download_attachment` returned the picture and claude.ai saved it as a file, but the
    chat said it couldn't view it. A text file and a PDF weren't tried.
  - Each send stopped for approval (under **Needs approval**, as it turned out: see the
    correction below). The prompt lists the call's arguments,
    `Reply all: true` included, and offers an **Always allow** button beside **Allow once**.
  - Mail the server sends shows the bare address as its sender, with no display name.
  Still to do: a text file and a PDF download, a forward of Apple Mail's layout, Research
  mode and a scheduled task, and opting out.
- 2026-12-10, Stage 7 — `download_attachment` returned an 11-byte text file as its text,
  accents intact, and a 15,664-byte PDF as a file that claude.ai saved and the chat then
  opened and read. The chat saw accented file names written two ways. The likely cause, not
  confirmed, is that the download's description escaped them where the listing didn't; the
  description now writes them plainly.
  The deployed services get that with their next deploy.
- 2026-12-10, Stage 7 — Research mode. With the toggle on, a send asked in an ordinary
  turn stopped at the approval prompt, also after a web search in the same turn. A full
  research run (270 sources, 5 minutes) listed both of these connectors as "left out, not
  set to Always allow", ended without trying the send, and no mail arrived. So a research
  run can't reach a connector whose tools aren't on **Always allow**. A scheduled task is still
  untried.
- 2026-12-10, Stage 7 — a scheduled task in Auto mode sent mail unasked through
  `send_message`, and the other mailbox received it. The connector's Permissions page then
  showed why: the four new tools were on **Needs approval**, the setting claude.ai gives a
  new tool, not **Always ask**, while the older tools were on **Always ask**. So every
  approval seen above was **Needs approval** in a Manual chat, and **Always ask** on a
  sending tool is untested everywhere. The run shows what the guide already warns of: a
  tool on **Needs approval** is called unasked in a scheduled task.
- 2026-12-10, Stage 7 — with all 29 tools on **Always ask**, the same scheduled task in
  Auto mode stopped at "Needs your input" before `send_message`, showing To, Subject and
  Body, and no mail arrived. The prompt offers **Allow for all scheduled runs**, which would
  let that task send unasked from then on. The connector's Permissions page had shown a
  stale list without the four new tools until it was reloaded.
- 2026-12-10, Stage 7 — a forward of a message sent from Apple Mail carried its PDF and
  text file, which arrived at their original sizes; the bold in its body arrived as plain
  text, as documented. The opt-out relink with `--manage` alone asked for three scopes and
  `list_accounts` then reported `can_change_mail: true` and `can_send: false`.

## Decisions

- 2026-12-10 — `--send` is separate from `--manage` (owner).
- 2026-12-10 — scope is send, reply, forward and download; new outgoing attachments and
  signatures wait (owner).
- 2026-12-10 — `reply` doesn't quote the original, as `create_draft` doesn't.
