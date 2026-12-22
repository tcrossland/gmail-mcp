# ADR 0006 — Sending mail, opt-in per mailbox

**Status:** accepted   **Date:** 2026-12-10
**Amended by:** [ADR 0007](0007-sending-from-other-addresses.md), on which address mail is from,
and [ADR 0009](0009-mail-filters-opt-in-per-mailbox.md), which adds a third flag.

## Context

Since ADR 0001 no tool has sent mail: Claude drafts and the owner sends from Gmail. ADR 0005
kept that rule when it added tools that change mail.

Claude's built-in Gmail connector sends, replies and forwards, and downloads attachments, for
the one mailbox it reaches. The owner wants the same in the other mailboxes.

Google's API reference fixes what a grant needs (checked 2026-12-10):

- `messages.send` accepts `gmail.compose`, which every mailbox's grant already holds, as well
  as `gmail.send` and `gmail.modify`. `drafts.send` accepts `gmail.compose` and
  `gmail.modify`, but not `gmail.send`.
- Downloading an attachment is allowed by `gmail.readonly`.

So no mailbox needs a new permission to send. What keeps a mailbox from sending is that the
server offers no tool for it.

Mail is text written by other people. ADR 0003 records that claude.ai skips tool approval in
some modes, and ADR 0005 that its **Always ask** setting asks even in auto mode.

## Decision

A mailbox can opt in to sending. One that hasn't gets no tool that sends.

- **The opt-in is the sign-in**, as in ADR 0005. `gmail-mcp login --send` and `gmail-mcp
  remote link --send` also request `gmail.send`. The scope adds no power to the grant: it is
  the mark the server reads. `--send` and `--manage` are independent, and a sign-in keeps
  only the flags given on it.
- **The server follows the grant.** At start-up it reads the scopes Google reports and
  registers the sending tools only when `gmail.send` is among them and the whole set is one
  of the four a sign-in can produce (eight since ADR 0009 added `--filters`). Any other set, or a failed refresh, registers the read
  and draft tools only.
- **The sending tools** match the built-in connector's: `send_message` (a new message, or a
  draft that already exists), `reply` (optionally to everyone) and `forward` (with the
  original's attachments). Each can carry an HTML body beside the plain text. The From
  address is always the mailbox's own.
- **Attachment download** is read-only and offered in every mailbox.
- **Not offered:** inline images in new mail and send-as addresses. Attaching a new file and
  Gmail signatures were not offered at first; both were added on 2026-12-10 under the same
  opt-in, with no new scope. See "Tools that send mail" in `docs/tools.md`.

This amends ADR 0001 and ADR 0005, which said no tool sends mail in any mailbox.

**Amended 2026-12-11.** The server no longer writes the From header. Gmail writes it when it
stores a draft or sends a message, with the address and name its own apps use, and each
answer reports the sender by reading it back. The server had been taking the name from recent
sent mail when Gmail's settings held none, and a device sending notifications as the mailbox
lent every draft and message its name. Not tried: a mailbox whose default **Send mail as**
address is another one, where Gmail might write that address. See "The sender's name" in
`docs/tools.md`.

**Amended 2026-12-11 by ADR 0007.** The untried case was tried: with no From, Gmail writes
the default **Send mail as** address, not always the mailbox's own. A mailbox can now send
from any address Gmail lists for it as verified, so "the From address is always the
mailbox's own" and "send-as addresses" under "Not offered" no longer hold.

**Amended 2026-12-11.** Every message and draft now carries an HTML version. When the call
gives none, the server makes one that shows the same text, line breaks and spacing. Gmail
opens a draft with only plain text in its plain-text mode, and mail sent from that mode had
a line break about every 70 characters.

## Consequences

- Sent mail can't be recalled. Every tool added before this one could be undone, or lost
  only a draft or a label.
- In a mailbox that opts in, text in a message can steer a chat into sending mail in the
  owner's name, or into mailing the mailbox's contents to an outsider. `forward` does that
  in one call, attachments included.
- The server has no check of its own on who mail goes to. claude.ai's approval of each call
  is the only guard, so the docs tell an opted-in mailbox to set the sending tools to
  **Always ask**. On 2026-12-10 that setting stopped a scheduled task in auto mode, and the
  same task sent unasked while the tools were on **Needs approval**, the setting a new tool
  arrives with.
- The deployed server's bearer token now guards the power to send as the owner, for a
  mailbox that opts in. Before, the worst a holder could do was read mail and leave a draft.
- A mailbox linked for Claude Code and also deployed shares one token, so it can send from
  both or neither.
- The project's first promise changes from "never sends" to "sends only from a mailbox that
  opts in". A mailbox that hasn't opted in is unchanged, bar the attachment tool.
- Attachment download puts attachment contents, which other people wrote, in front of the
  model in every mailbox.
- Opting in or out means signing in again, at a terminal.

## Alternatives considered

- Sending under `--manage` — rejected because a mailbox may want labels and Trash without
  the one action that can't be undone.
- Sending in every mailbox, as the built-in connector does — rejected because it removes
  the default the project was built on.
- A flag on `serve` or a stored setting — rejected for the reasons in ADR 0005.
- A list of allowed recipients kept by the server — not built. It would stop mail going to
  strangers, at the cost of a setting to maintain, and could be added later.
- Sending drafts only, so each message exists in Gmail before it goes — rejected because a
  chat can create and send a draft in two calls, so it adds a step without adding a check.

## Later changes

**2026-12-22:** the Context says the built-in connector reaches one mailbox. That limit no
longer holds: see the later changes to
[ADR 0001](0001-own-server-one-instance-per-mailbox.md#later-changes). The decision stands,
since a mailbox here has tools that send only
if it opted in at sign-in.
