# ADR 0005 — Tools that change mail, opt-in per mailbox

**Status:** accepted   **Date:** 2026-12-10
**Amended by:** [ADR 0006](0006-sending-mail-opt-in-per-mailbox.md), on sending mail, and
[ADR 0009](0009-mail-filters-opt-in-per-mailbox.md), on filters.

## Context

ADR 0001 gave the server eight tools: read mail, list labels, and create, list and read
drafts. Nothing labels, archives, trashes or deletes, and each mailbox's grant holds two
scopes, `gmail.readonly` and `gmail.compose`.

Claude's built-in Gmail connector also labels, archives, trashes, marks spam and edits
drafts, for the one mailbox it reaches. The owner wants the same in the other mailboxes, but
not in all of them, and not at the cost of the rule that Claude never sends.

Google's API reference fixes what the grant must hold (checked 2026-12-10):

- Changing a message's or thread's labels, and moving either to or from Trash, needs
  `gmail.modify`. No narrower scope is accepted: `gmail.labels` creates and deletes labels
  but can't apply one.
- `gmail.modify` can't delete a message or thread permanently, bypassing Trash.
- Updating and deleting a draft are already allowed by `gmail.compose`. Deleting a draft is
  immediate and permanent. So is deleting a label, which also removes it from every message.
- `gmail.compose` already allows sending, so `gmail.modify` adds no sending power to a token.

Mail is text written by other people, and ADR 0003 records that claude.ai skips tool approval
in auto mode, Research mode and scheduled tasks. A tool that changes mail can therefore be
called on a message's say-so without the owner seeing it first.

## Decision

A mailbox can opt in to tools that change mail. One that hasn't keeps the eight tools and the
two scopes exactly.

- **The opt-in is the sign-in.** `gmail-mcp login --manage` and `gmail-mcp remote link
  --manage` request `gmail.modify` as well as the two existing scopes. Signing in again
  without `--manage` turns it off.
- **The server follows the grant.** At start-up it refreshes its access token and reads the
  scopes Google reports for it. It registers the extra tools only when they are exactly the
  three. With exactly the two, with any other set, or when the refresh fails or reports no
  scopes, it registers the eight and logs why. There is no flag or setting to turn the tools
  on without the grant.
- **The extra tools** match the built-in connector's: add and remove labels on a thread or a
  message (which covers archive, mark read and star), move either to and from Trash, mark and
  unmark either as spam, create, rename and delete a label, and update and delete a draft.
- **Still no tool sends mail**, in any mailbox. The only things a tool deletes permanently
  are a draft and a label, never a received or sent message.

This amends ADR 0001's tool set and scopes for a mailbox that opts in.

## Consequences

- In an opted-in mailbox, text in a message can steer a chat into archiving, trashing or
  mislabelling mail (hiding a security alert, say), deleting a label, or rewriting a draft
  the owner wrote before they send it. Where claude.ai skips approval, the owner doesn't see
  the call first.
- Updating a draft rebuilds it from its text, from the mailbox's own address, so formatting
  is lost. A draft with an attachment, an inline part, a Reply-To or another From address is
  refused, not stripped.
- A mailbox linked for Claude Code and also deployed shares one token, so it is opted in for
  both or neither.
- claude.ai's **Always ask** setting asks before a tool runs even in auto mode, where **Needs
  approval** doesn't (seen 2026-12-10). The docs recommend it for every tool that writes.
  Whether it holds in Research mode and scheduled tasks is untested.
- Trash and Spam keep mail for 30 days, and a label change can be reversed. A deleted draft
  or label can't be brought back, and a deleted label's messages lose it for good.
- A stolen refresh token for an opted-in mailbox can also trash and relabel mail. It could
  already read everything and send.
- Opting in or out means signing in again. Each change is deliberate and made by the owner at
  a terminal, never by a tool.
- The tool set can't disagree with the grant, since it is read from the grant each time the
  server starts. A server that can't reach Google at start-up comes up with the eight tools
  until it restarts.
- Google's documentation shows the scopes in a refresh response but doesn't promise them. If
  Google stops sending them, opted-in mailboxes fall back to the eight tools.
- The docs carry two tool lists, and tool-approval advice has to cover the new ones.

## Alternatives considered

- A flag on `serve` and `remote deploy` — rejected because it is a second switch that can
  disagree with the grant, and a deployed server's flags are easier to change than a sign-in.
- Record the opt-in beside the token, in the Keychain or Secret Manager — rejected because
  the record can drift from what Google granted, and it adds a secret to every deployment.
- Only the tools whose effects can be undone, leaving out draft and label deletion —
  rejected by the owner in favour of matching the built-in connector.
- Draft update and delete in every mailbox, since they need no new scope — rejected because
  updating a draft can change one the owner wrote, and one switch per mailbox is easier to
  reason about than two.
- `https://mail.google.com/`, the full-access scope — rejected because it allows permanent
  deletion.

## Later changes

**2026-12-22:** the Context says the built-in connector reaches one mailbox. That limit no
longer holds: see the later changes to
[ADR 0001](0001-own-server-one-instance-per-mailbox.md#later-changes). The decision stands,
since a mailbox here has tools that change mail
only if it opted in at sign-in.
