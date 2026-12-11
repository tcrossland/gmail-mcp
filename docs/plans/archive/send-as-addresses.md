# Plan: send from a mailbox's other addresses   (approved 2026-12-11)

**Status:** done (2026-12-11)
<!-- The backlog's "Now (this plan)" item names this file. -->

## Goal

A mailbox whose owner can send from more than one address, such as a Workspace user with
alias addresses in the same domain, can draft and send from any of them. The tools that
write mail take a `from_address` argument, accepted only for an address the mailbox may send
as, and a reply defaults to the address the original went to.

Stage 1 found out what Gmail does, and ADR 0007 records the decision. Stages 3 to 6 follow
it.

## Out of scope

- Adding, changing or verifying a **Send mail as** address. Creating one through the API
  needs `gmail.settings.sharing` and a service account with domain-wide delegation; the
  owner does it in Gmail's settings.
- A new OAuth scope. `gmail.readonly` already reads the send-as settings.
- Sending as an address at another provider through its own SMTP server. Gmail's help says
  it drops **Send mail as** for third-party addresses in January 2027, Workspace aliases and
  other Gmail addresses excepted.
- Mail delegation (sending as another user's mailbox).
- A check on who mail goes to. That item stays parked.

## Facts checked (2026-12-11)

From Google's API reference and help pages:

- A send-as entry has `sendAsEmail`, `displayName`, `replyToAddress`, `signature`,
  `isPrimary`, `isDefault`, `treatAsAlias`, `smtpMsa` and `verificationStatus` (`accepted`
  or `pending`). "Accepted" is described as ready to use.
- `settings.sendAs.list` and `.get` accept `gmail.readonly`. The server already calls `list`
  for signatures.
- A Workspace alias made in the Admin console can't be sent from until the user adds it
  under **Send mail as** in Gmail. The admin can't see or do that step.
- A group address can be added the same way; its verification mail goes to the group.
- The default address is the one marked **Make default**. Gmail's help says a changed
  default leaves replies going to the original address unless the reply-to is changed too.

From Claude's built-in Gmail connector, read the same day:

- Its `send_message`, `create_draft`, `reply` and `forward` take no From argument, so it
  sends only as the account's default address. Asked to send from another address in the
  domain, it declined. This feature has no counterpart there to match.

Not stated anywhere read, so Stage 1 has to find out:

- What `messages.send`, `drafts.create` and `drafts.send` do with a From header that names
  a listed address, an unlisted one, or a pending one.
- What Gmail writes when the message has no From and the default is not the primary. ADR
  0006 records this as not tried.
- Whether Gmail adds the entry's name, `Reply-To` or a `Sender` header on mail sent through
  the API, and whether a name given in From survives.
- Whether a same-domain alias needs a verification mail.

---

## Stage 1 — Exploration on `fortu`   [done]

Two rounds on the `fortu` mailbox, with mail sent only to the owner's other mailbox. The
addresses used are the owner's choice and are not written here: the results name them as
"the primary", "alias A" and so on.

**Round A — the server as deployed, no code change.** Tests what Gmail writes when the
server gives no From.

- [x] A0. Baseline: no extra **Send mail as** entry. Draft and send; note the `from` each
      answer reports.
- [x] A1. Owner adds an alias under **Send mail as**, default unchanged. Draft and send.
      Note whether adding it asked for a verification mail.
- [x] A2. Owner makes the alias the default. Draft and send: does Gmail write the alias?
- [x] A3. With A2 still set, reply to a message addressed to the primary, and to one
      addressed to the alias.
- [x] Owner sets the default back.

**Round B — a probe build.** A branch, `explore/send-as`, never merged, deployed over the
`fortu` service by the owner with `remote deploy` from the branch's checkout (the deploy
builds from the local source). It adds two things:

- `list_from_addresses`, read-only: the send-as entries as Gmail returns them, with each
  signature cut to its length and an SMTP relay to whether there is one.
- `from_address` on `create_draft` and `send_message`, written as the From header unchecked
  beyond being one line.

`send_message` with a `draft_id` still refuses a draft whose From isn't the primary, so the
probe sends each case directly, and `drafts.send` with another From is not covered.

The probe replaces the working connector while it is deployed, and its `from` has no check,
so keep every tool on **Always ask** and redeploy from `main` when the round ends. claude.ai
may need the connector reconnected to see the new tool and argument (a guess).

Each case is a draft, then a send to the owner's other mailbox, with From set to:

- [x] B1. The primary, with the name Gmail holds, and again with a different name.
- [ ] B2. A Workspace alias not added under **Send mail as**.
- [x] B3. The same alias once added, with **Treat as an alias** on, then off.
- [x] B4. An entry still pending verification, if one can be made.
- [ ] B5. A group address in the domain, not added, then added.
- [x] B6. An address in the domain that doesn't exist.
- [x] B7. An address outside the domain that isn't listed.
- [x] B8. A listed alias that has its own name, reply-to and signature in Gmail's settings.

For each case record:

- What the API answered: accepted, refused (and the error), or accepted with From rewritten.
- The From on the stored draft, and on the copy in Sent.
- At the receiving mailbox: `From`, `Sender`, `Reply-To`, `Return-Path`, and the SPF, DKIM
  and DMARC results in `Authentication-Results`.
- Whether Gmail's own page for the draft shows the same From in its picker.

Also from `list_from_addresses`: what the list holds before and after each settings change, and
whether an Admin console alias appears before the user adds it.

- [x] Write the results into "Facts found" below, dated.
- [x] Owner redeploys `fortu` from `main`; delete the test drafts; the branch stays unmerged.
- Acceptance: every case has a recorded result or a reason it couldn't be run, and the
  connector is back on `main`'s build.

## Stage 2 — Decision   [done]
- [x] Draft ADR 0007, `docs/design/0007-sending-from-other-addresses.md`: which addresses
      `from_address` accepts, who enforces it, and what a reply defaults to.
- [x] Owner accepted it as drafted on 2026-12-11. ADR 0006 carries an "Amended by" line and
      a dated note; Stages 3 to 6 below are rewritten to match.
- Acceptance: the ADR states the decision, the Stage 1 facts it rests on and the
  alternatives.

## Stage 3 — The addresses, and `from_address`   [done]
- [x] Read the send-as entries into a frozen value per entry (address, name, reply-to,
      signature, default, primary, usable), and one pure function from the entries and a
      requested address to the entry or a refusal. Usable means the primary, or
      `verificationStatus` of `accepted`; the primary has no status field — files:
      `src/gmail_mcp/gmail.py`
- [x] `from_address` on `create_draft`, `update_draft`, `send_message`, `reply` and
      `forward`. An address alone: a value with a name, an unlisted address or a pending one
      is refused before any write request — files: `src/gmail_mcp/gmail.py`,
      `src/gmail_mcp/server.py`
- [x] The builder takes a sender and a reply-to. No From for the default address; the
      entry's name and address for any other; the entry's reply-to for either — files:
      `src/gmail_mcp/mime.py`
- [x] `include_signature` adds the signature of the address the mail is from; `signature`
      stops looking the primary up by address — files: `src/gmail_mcp/gmail.py`
- [x] `list_accounts` reports the usable addresses, each one's name and which is the
      default — files: `src/gmail_mcp/server.py`
- [x] Tool descriptions stop saying "from this mailbox's address" — files:
      `src/gmail_mcp/server.py`
- Acceptance: tests show a usable address accepted and written with the entry's name and
  reply-to; an unlisted, pending or named one refused with no write request; no From
  written for the default; the signature of the chosen address; and each answer's `from`
  read back from Gmail. A mailbox with one address makes the same requests as before, plus
  the list.

## Stage 4 — Replies, and the mailbox's own addresses   [done]
- [x] A reply's sender: the one usable address among the original's To and Cc; for a
      message the mailbox sent, the address it was from; otherwise the default.
      `from_address` overrides. The same for `create_draft` and `send_message` with
      `reply_to_message_id` — files: `src/gmail_mcp/gmail.py`
- [x] `reply_recipients` leaves every usable address out of a reply's recipients, and
      treats a message from any of them as one the mailbox sent — files:
      `src/gmail_mcp/gmail.py`
- [x] `_from_this_mailbox` accepts a draft from any usable address, so `send_message` with
      a `draft_id` and `update_draft` work when the default isn't the primary.
      `update_draft` keeps the draft's sender unless `from_address` is given — files:
      `src/gmail_mcp/gmail.py`
- Acceptance: tests cover a reply to mail sent to another address, to mail sent to two of
  the mailbox's addresses (the default), and to mail the mailbox sent from another address;
  a reply to all that copies none of the mailbox's addresses; and a draft made under a
  non-primary default that is then updated and sent.

## Stage 5 — Docs and review   [done]
- [x] `docs/tools.md`: rewrite "The sender's name", and add a section on other addresses
      covering the rule for replies, that the primary shows in the headers, the SPF
      prerequisite, and that a failure arrives as a bounce.
- [x] `docs/setup.md` and `docs/remote.md`: adding and verifying an address in Gmail, and
      **Refresh tools list** on claude.ai after a deploy that changes a tool.
- [x] `README.md`, `CLAUDE.md`'s opening if it needs it, `CHANGELOG.md` (Unreleased).
- [x] Record the checks run; `minnel:code-reviewer` on the branch diff; fixes.
- Acceptance: a reader can set up an address and send from it from the docs alone; no
  Critical finding outstanding.

## Stage 6 — First real run (owner)   [done]
- [x] Deploy to `fortu` and refresh its tools. `list_accounts` names the three addresses.
- [x] Draft, send, reply and forward from another address: the name and reply-to arrive,
      and the mail is delivered.
- [x] Reply to mail sent to another address with no `from_address`: it goes from that
      address.
- [x] An unlisted address and a named one are each refused.
- [x] With another address as the default: a draft is made, updated and sent.
- [x] A draft made from an address that has a reply-to is updated: Gmail hands the
      Reply-To back in a form `update_draft` accepts.
- [x] With another address as the default and no name set on the primary, mail from the
      primary shows its address alone; set a name on it and it shows.
- [x] The `gmail` mailbox, with one address, behaves as before. It has five: see
      Deviations. Closed on the tests alone.
- Acceptance: every item holds.

---

## Facts found

2026-12-11, probe deployed to `fortu`:

- **A changed tool list needs a refresh in claude.ai.** After the deploy the connector kept
  serving the old 30 tools, through a restart of the desktop app. **Refresh tools list** in
  the connector's settings on claude.ai brought the new tool in. Stage 6 changes existing
  tools' arguments, so `docs/remote.md` should say this.
- **Baseline listing, no extra Send mail as entry.** One entry: the primary, `isPrimary` and
  `isDefault` both true, `displayName` and `replyToAddress` empty, no signature. It has no
  `verificationStatus` field at all, so a check for `accepted` must let the primary through
  without one. The empty `displayName` fits the name coming from the Google account.
- **An existing tool's new argument reached the server before the client showed it.** After
  the refresh the desktop app still listed `create_draft` without `from_address`, but a call
  that gave it was passed through: a From over two lines came back as the server's refusal.
- **Two entries added in Gmail, both unverified.** Adding a same-domain address under **Send
  mail as** left it `pending`: Gmail asks for verification even inside the domain. The list
  showed each with its name, reply-to and `treatAsAlias` as set.
- **Drafts (`drafts.create`), From as given, and what Gmail stored:**

  | Case | From given | From stored |
  |---|---|---|
  | B1 | the primary, with another name | kept, name included |
  | B4 | a pending entry, treated as alias | rewritten to the primary and its name |
  | B4b | a pending entry, not treated as alias | rewritten to the primary and its name |
  | B6 | an unlisted address in the domain | rewritten to the primary and its name |
  | B7 | an unlisted address outside the domain | rewritten to the primary and its name |

  Gmail refused none of them. It rewrites silently, so a From it won't honour shows only in
  the read-back. A name given with the primary's address survives, which is how a device's
  name got onto mail before the server stopped writing From.
- **Once verified**, both entries list as `accepted` with `isDefault` false, and drafts from
  them keep the From:

  | Case | From given | From stored |
  |---|---|---|
  | B3 | verified entry, treated as alias, address only | the address alone, no name |
  | B3b | verified entry, not treated as alias, address only | the address alone, no name |
  | B8 | verified entry, with a name other than its own | kept, with the name given |

  On a draft Gmail adds nothing from the entry: not its `displayName`, and no `Reply-To`
  though the entry has one. So if mail from an alias is to carry the entry's name and
  reply-to, the server writes them from the listing. Whether Gmail adds either at send time
  is not yet known.
- **Sends (`messages.send`) to the owner's consumer Gmail mailbox:**

  | Send | From given | From on the sent copy | Outcome |
  |---|---|---|---|
  | S0 | none | the primary, with its name | delivered |
  | S1 | verified entry, treated as alias | the entry's address, no name | bounced |
  | S2 | verified entry, not treated as alias | the entry's address, no name | bounced |
  | S3 | an unlisted address in the domain | rewritten to the primary and its name | delivered |

  A send treats From as a draft does: a verified entry is kept, anything else is rewritten
  to the primary without an error. Gmail added no name and no `Reply-To` from the entry at
  send time either, as far as the sent copy shows.

  Both sends from an entry bounced within seconds with `550 5.7.26`, "the sender is
  unauthenticated": DKIM did not pass and SPF for the domain did not pass. The test domain
  publishes no SPF, DKIM or DMARC record (checked with `dig` the same day). Mail from the
  primary was delivered all the same, so Gmail must authenticate the two differently when a
  domain has no records of its own; how is not established, since the server's `headers`
  form doesn't show `Authentication-Results`. The docs should say that sending from another
  address needs the domain's SPF and DKIM set up, and that a failure arrives as a bounce in
  the mailbox minutes later, not as an error from the tool.
- **SPF added, re-run too soon to tell.** An SPF record naming Google's senders was added to
  the domain at 10:46 UTC, and both sends were repeated a minute later (S4, S5). Both bounced
  with the same message, naming a sending address that the new record covers. The old TXT
  record had a one-hour lifetime and Gmail had looked it up four minutes earlier, so it was
  most likely still using its stored copy. Repeat after 11:45 UTC.
- **DKIM set up, third run still too soon.** A DKIM key was published at 10:51 UTC and
  signing started in the Admin console straight after. S6 and S7, sent at 10:52, bounced
  with the same message: DKIM not passing and SPF not passing. Neither change had taken
  effect a minute later.
- **First delivery from an entry, 10:54 UTC**, once the Admin console showed DKIM as
  authenticating. Of two sends a second apart, S8 (treated as alias) bounced as before and
  S9 (not treated as alias) arrived, in the recipient's Spam, with the entry's address as
  From and no name or `Reply-To`. The split is most likely signing coming on between the
  two, not the alias setting; a later run should show both arriving.
- **A DMARC record** (`p=none`, no reporting address) was added at about 11:00 UTC.
- **Round A, A0 and A1.** With two verified entries listed and the primary still the
  default, a draft with no From was stored from the primary with its name, as S0 was sent.
  Extra entries change nothing while the default is the primary. A2 and A3 wait for the
  owner to make an entry the default.
- **Reading every header.** The probe gained `get_all_headers`, read-only, which returns a
  message's headers in order, so `Sender`, `Return-Path` and `Authentication-Results` can be
  read. It has to be deployed to the mailbox that receives the probes as well.
- **Received headers**, read with `get_all_headers` at the receiving mailbox, for S0 (no
  From), S3 (unlisted From, rewritten) and S9 (From a verified entry):
  - No message has a `Sender` header, and none has `Reply-To`. Gmail adds neither when mail
    is sent as another address through the API.
  - `Return-Path` is the primary address on all three. The envelope sender stays the
    primary whatever From says, so the primary is visible to anyone who reads the headers
    of mail sent from an entry, and SPF is judged against it.
  - S0 and S3 carry a `DKIM-Signature` from Google's stand-in domain for the Workspace
    domain (`<domain>.<date>.gappssmtp.com`), which passed. That is why mail from the
    primary was delivered while the domain had no records.
  - S9 has no `DKIM-Signature` at all, and its results show neither DKIM nor SPF passing.
    Google did not put the stand-in signature on mail whose From was an entry. So mail from
    an entry is unauthenticated unless the domain's own records cover it: it bounced, or
    once reached Spam. The stand-in signature covers the primary only.
  - The domain's own signature was not yet on S9 at 10:54 UTC, and SPF still read as absent.
- **Round A, A2 and A3: an entry made the default.** The listing moved `isDefault` to the
  entry and set it false on the primary. With no From given:

  | Case | What was made | From Gmail wrote |
  |---|---|---|
  | A2 | a draft | the default entry, with the entry's name |
  | A2 | a send | the default entry, with the entry's name |
  | A3a | a reply draft to mail addressed to the primary | the default entry |
  | A3b | a reply draft to mail addressed to the default entry | the default entry |
  | A3c | a reply draft to mail addressed to the other entry | the default entry |

  This settles what ADR 0006 left untried: a message with no From goes from the default
  **Send mail as** address, not from the primary, and here Gmail does add the entry's name.
  It still wrote no `Reply-To` on the sent copy, though the entry has one. In all three
  replies Gmail used the default, not the address the original went to. That was with
  Gmail's **When replying to a message** setting on "Always reply from default address",
  which was not looked at before the run. The other setting was tried afterwards: see
  "The reply setting" below.

  So the server as released already sends from another address when the owner changes the
  default, and several things in it assume otherwise: the tools' descriptions say "from
  this mailbox's address", `_from_this_mailbox` refuses to send or update the drafts it
  just made, and `reply_recipients` leaves only the primary out of a reply's recipients.

  The A2 send bounced like the other sends from an entry (11:14 UTC, the domain's own DKIM
  still not signing).
- **Delivered from both entries, 11:47 UTC**, an hour after the SPF record went in (S10,
  S11). Both reached the Inbox with no bounce. S10's received headers: `spf=pass` for the
  primary's address, which is still the `Return-Path`; `dmarc=pass`; and still no
  `DKIM-Signature` of any kind, an hour after the Admin console showed DKIM as
  authenticating. So it was SPF that got mail from an entry delivered, and DMARC passed on
  SPF alone because the envelope sender and From share the domain. Whether Google ever
  DKIM-signs mail sent as an entry through the API is still open; Google's page says
  signing can take up to 48 hours to start. No `Sender` and no `Reply-To` again, though
  this entry has a reply-to address.
- **For the docs:** a domain needs an SPF record that covers Google before mail from
  another address in it is delivered; the primary working proves nothing, since Google
  signs the primary's mail under its own domain. An entry at a different domain from the
  primary would fail DMARC alignment on SPF, which is one more reason to keep to
  same-domain addresses.
- **The reply setting.** With the primary as default again and **When replying to a
  message** switched to "Reply from the same address the message was sent to", three reply
  drafts with no From were made on `main`'s build, to mail addressed to the primary (R1),
  to one entry (R2) and to the other (R3). Gmail wrote the primary on all three. The setting
  governs Gmail's own apps, not a draft made through the API: there Gmail always uses the
  default. A reply from the address the original went to has to be chosen by the server.
  The setting is not among the send-as fields the API returned, so the server can't read
  which way the owner has it.
- Not yet run: a group (B5), an entry's own signature, and whether a DKIM signature
  appears on mail from an entry later.

## Deviations
- 2026-12-11, Stage 1 — B2 and B5 not run. The domain has no Admin console alias or group
  to test with; the unlisted address in B6 stands in for B2, and Gmail treated it like any
  other unlisted address.
- 2026-12-11, Stage 1 — the probe's argument is `from_address` and its listing tool
  `list_from_addresses`, and it gained `get_all_headers`. It was also deployed to the
  receiving mailbox, `gmail`, to read received headers.
- 2026-12-11, Stage 1 — the test domain had no SPF, DKIM or DMARC record, and mail from an
  entry bounced until SPF was added. All three were set up during the stage.
- 2026-12-11, Stage 1 — B4 was run as two entries, one treated as an alias and one not, each
  tested pending and then verified.
- 2026-12-11, Stage 1 — sends from an entry were repeated five times while the DNS changes
  took effect (S1 to S11).
- 2026-12-11, Stage 1 — closed with both mailboxes redeployed from `main` and the thirteen
  probe drafts deleted. The default **Send mail as** address was confirmed as the primary
  again afterwards. The sent probes and their bounces were left in place.
- 2026-12-11, Stage 1 — checks on the probe's working tree, uncommitted on
  `explore/send-as`: `uv sync --locked` clean, `uv run pytest` 691 passed, `uv run ruff check
  .` and `ruff format --check .` clean, `uv run ty check src` clean.
- 2026-12-11, Stage 3 — `reply` and `forward` check the shape of `from_address` before they
  fetch the original, and `create_draft` reads the addresses after the original it replies
  to, so a bad address or reply id is still refused before anything else is fetched.
- 2026-12-11, Stage 3 — `list_accounts` answers with `send_from_unavailable` when Gmail
  can't be asked for the addresses, so it still says what the mailbox is.
- 2026-12-11, Stage 3 — the changelog line went in with the code. `docs/tools.md` and the
  setup pages still describe one address until Stage 5, as planned. Until Stage 4, a
  mailbox whose default isn't the primary still can't send or update a draft made here.
- 2026-12-11, Stage 3 — checks on the working tree of `feat/send-as-addresses`, to be
  committed as the Stage 3 commit: `uv sync --locked` clean, `uv run pytest` 764 passed,
  `uv run ruff check .` and `ruff format --check .` clean, `uv run ty check src` clean.
  Committed as `c92f99e`.
- 2026-12-11, Stage 4 — `update_draft` no longer refuses every draft with a Reply-To: one
  that matches the reply-to of the draft's own address is the server's, and is written
  again. Any other still stops the update.
- 2026-12-11, Stage 4 — `send_message` with a `draft_id` now reads the addresses before it
  sends, one more request, to accept a draft from any of them.
- 2026-12-11, Stage 4 — `reply` and `update_draft` check the recipients before they read
  the addresses, so a bad recipient is still refused first.
- 2026-12-11, Stage 4 — checks on the working tree of `feat/send-as-addresses`, to be
  committed as the Stage 4 commit: `uv sync --locked` clean, `uv run pytest` 798 passed,
  `uv run ruff check .` and `ruff format --check .` clean, `uv run ty check src` clean.
  Committed as `836b076`.
- 2026-12-11, Stage 5 — the how-to for another address lives in `docs/tools.md` alone;
  `docs/setup.md`, `docs/remote.md` and the README link to it. `CLAUDE.md` needed no change.
- 2026-12-11, Stage 5 — checks before the review, on the docs commit that follows `836b076`
  (it changes no code or test): `uv sync --locked` clean, `uv run pytest` 798 passed,
  `uv run ruff check .` and `ruff format --check .` clean, `uv run ty check src` clean.
- 2026-12-11, Stage 5 — `minnel:code-reviewer` on `25d8c2c`: no Critical finding, two
  Warnings, four Suggestions. Fixed: `update_draft` now refuses a Reply-To that isn't the
  draft address's own, alone and unnamed, where an unreadable one used to be dropped; the
  tools page says the primary goes out with no name when another address is the default and
  none is set for it; `from_address` refuses a character that doesn't print; `list_accounts`
  names the mailbox whatever goes wrong reading the addresses. Left: a clearer error for a
  send-as address outside ASCII, which recipients share, and marking the answer's `from`
  as unconfirmed when the read-back fails.
- 2026-12-11, Stage 5 — checks on the fixes' working tree, committed as `dc0d0c5`: `uv sync --locked` clean, `uv run pytest` 807 passed, `uv run ruff check .` and
  `ruff format --check .` clean, `uv run ty check src` clean.
- 2026-12-11, Stage 5 — the reviewer's re-run on `dc0d0c5`: no Critical, no Warning, two
  Suggestions, both taken. `update_draft` now knows the server's own Reply-To by what it
  parses to, one unnamed address, since an exact match would refuse the server's own draft
  if Gmail stores the header in angle brackets; whether Gmail does is a Stage 6 check. Checked
  against the finding by hand, as a fix after the one re-run. Checks on that tree, the commit
  after `62d632d`: `uv sync --locked` clean, `uv run pytest` 809 passed, `uv run ruff check .`
  and `ruff format --check .` clean, `uv run ty check src` clean.
- 2026-12-11, Stage 6 — the first deploy for this stage was of the probe branch by mistake,
  seen because `list_accounts` gave no `send_from`; nothing was drafted or sent through it,
  and the mailbox was redeployed from `main` at `91d6429`.
- 2026-12-11, Stage 6 — drafting checks on the deployed server, all as expected. A draft
  from an entry carried its name and reply-to; an unlisted address and a named one were
  each refused, the first naming the three usable addresses; a draft with no `from_address`
  was from the primary with the account's name; a reply drafted to mail sent to an entry
  was from that entry; a draft from an entry with a reply-to was updated and kept its
  address, Gmail having stored the Reply-To as the address alone; and `update_draft` with
  `from_address` moved a draft to another entry.
- 2026-12-11, Stage 6 — four sends, all delivered to the inbox with no bounce: a new
  message and a forward, each with `from_address` naming an entry; a reply with no
  `from_address` to mail sent to an entry, which went from that entry; and a draft from an
  entry sent by its id. Each arrived with the entry's name, and with its reply-to where the
  entry has one. Still to run: the two checks with another address as the default, and the
  mailbox with one address.
- 2026-12-11, Stage 6 — with an entry as the default: a draft with no `from_address` was
  from that entry with its name, was updated, and was sent by its id, the case the released
  server refused. A message with `from_address` naming the primary went out as the address
  alone, the primary having no name of its own in Gmail's settings, as the tools page says.
  Once the owner set a name on it under **Send mail as**, `list_accounts` listed the name
  and the next message from the primary carried it.
- 2026-12-11, Stage 6 — the second mailbox was assumed to have one address and has five,
  four of them added in Gmail long before this work. Deployed from `main`, it listed all
  five, drafted from its primary with the account's name when given no `from_address`, and
  refused an address that belongs to the other mailbox. The one-address case is covered by
  the tests alone. Not tried: sending from an entry that Gmail sends through another
  provider's SMTP server, which the exploration never had.
- 2026-12-11, Stage 6 — one send from the second mailbox as an entry at another mail
  provider. The server accepted it and Gmail stored it with the entry's name, then the
  recipient refused it within a second: `550 5.7.26`, unauthenticated mail from that
  provider's domain. So Gmail sent it through its own servers, and the provider's DMARC
  policy rejected it. Not known: whether the entry is set up in Gmail to send through the
  provider's SMTP server, which the server doesn't read, and so whether Gmail's API ignores
  that setting or the entry never had it. Mail from Gmail's own apps as that entry wasn't
  tried either.
- 2026-12-11, Stage 6 — the tools page gained a caveat for an address at another provider,
  and the backlog an item to read the relay setting and warn about or refuse such an
  address. Stage 6 stays open on its last item until the owner decides whether the
  mailbox with five addresses stands in for the one-address case.
- 2026-12-11, Stage 6 — `minnel:code-reviewer` on `e62c2e0`, the docs commit: no Critical
  finding, two Warnings, both on the new caveat claiming more than one send showed, fixed
  with the wording it suggested. Also taken: the backlog item moved below the one it had
  jumped, both it and the caveat now say Gmail ends such addresses in January 2027, and the
  backlog's Now line names `from_address` and ADR 0007. No code or test changed since
  `49fb0f4`, whose checks stand; run again on this tree all the same: `uv sync --locked`
  clean, `uv run pytest` 809 passed, `uv run ruff check .` and `ruff format --check .`
  clean, `uv run ty check src` clean.
- 2026-12-11, Stage 6 — closed by the owner with its last item unmet as written: neither
  real mailbox has one address, so that case rests on the tests
  (`test_a_mailbox_with_one_address_reads_the_list_once_and_writes_no_from`). The mailbox
  with five addresses drafted from its primary as before when given no `from_address`.
  Checks on `main` at `4437c28`: `uv sync --locked` clean, `uv run pytest` 809 passed,
  `uv run ruff check .` and `ruff format --check .` clean, `uv run ty check src` clean.

## Decisions
- 2026-12-11 — a new ADR, not an amendment to 0006 — because it adds an argument to five
  tools, changes who a reply is from and corrects three assumptions in the released server.
- 2026-12-11 — the argument is `from_address`, not `from` — because `from` is a Python
  keyword and the probe's name was already in use.

## Corrections
