# ADR 0009 — Mail filters, opt-in per mailbox

**Status:** accepted   **Date:** 2026-12-12

## Context

Claude's built-in Gmail connector lists and creates filters. A filter is a standing rule: Gmail
applies it to every message that arrives after it is made, with no one approving each one.

Google's reference, read 2026-12-12:

- `users.settings.filters.list` and `.get` accept `gmail.readonly`, which every mailbox here
  already has. `.create` and `.delete` accept only `gmail.settings.basic`. There is no update:
  a filter is changed by deleting it and making another.
- A filter's criteria are `from`, `to`, `subject`, `query`, `negatedQuery`, `hasAttachment`,
  `excludeChats`, `size` and `sizeComparison`. Its action adds and removes label ids and can
  `forward` to an address already verified in Gmail. Adding `TRASH` deletes matching mail;
  removing `SPAM` is "never send it to Spam". One user label per filter, 1,000 filters at most.
- `gmail.settings.basic` is a restricted scope: "See, edit, create, or change your email
  settings and filters in Gmail." Beyond filters it is accepted by `updateVacation` (the
  auto-reply, which sends mail), `updateImap`, `updatePop`, `updateLanguage`, and
  `sendAs.update` and `.patch` for the primary address. It doesn't reach auto-forwarding or
  forwarding addresses, which need `gmail.settings.sharing`, a scope Google keeps for service
  accounts with domain-wide delegation.

ADR 0005 opts a mailbox in to tools that change mail by the scopes it is signed in with, and
ADR 0006 does the same for sending.

## Decision

Every mailbox can list its filters. A mailbox signed in with `--filters` can also create and
delete them, within limits the server checks.

- **`list_filters`** is offered to every mailbox. It needs no new scope.
- **The opt-in is the sign-in.** `gmail-mcp login --filters` and `gmail-mcp remote link
  --filters` ask for `gmail.settings.basic` as well. The server follows the grant as ADR 0005
  says: it offers `create_filter` and `delete_filter` only when the grant holds exactly the
  scopes of a sign-in with `--filters`, alone or with `--manage` and `--send`.
- **`create_filter` takes Gmail's criteria and a fixed set of actions:** add one of the
  mailbox's own labels, star, mark important or not important, skip the inbox, mark read,
  and never send to Spam. It refuses to forward, to add `TRASH` or `SPAM`, and any other
  system label. Forwarding, deleting and marking spam stay something the owner sets in Gmail.
- **`delete_filter`** removes one filter by id. A filter is the one more thing a tool deletes
  permanently, beside a draft and a label. It never deletes mail.
- No tool reads or changes the other settings the scope reaches.

This amends ADR 0005's scopes for a mailbox that opts in, and the invariants in `CLAUDE.md`.

## Consequences

- In a mailbox signed in with `--filters`, text in a message can steer a chat into making a
  filter that skips the inbox or relabels future mail: hiding a bank's alerts, say. The
  filter goes on working after the chat ends, and no later approval sees it. The docs say to
  set these tools to **Always ask**, and to look at `list_filters` now and then.
- A filter can't send mail on, delete it or mark it as spam, so a steered chat can't set up
  silent forwarding or deletion through this server.
- `never_spam` lets a steered chat wave a sender past Gmail's spam filter: phishing from that
  sender then lands in the inbox, marked important if the filter says so. The approval
  prompt shows the sender and the flag; the owner chose to keep the action.
- `delete_filter` can remove a filter the owner made in Gmail, including one that forwards,
  trashes or marks spam, which no tool here can make again. Its answer gives the whole
  filter, so the owner can set it up again in Gmail.
- A stolen refresh token for such a mailbox can do more than the tools. It can make any
  filter Gmail allows, one that trashes, marks spam or forwards to an address the owner has
  already verified included; set an auto-reply that sends mail to everyone who writes;
  change IMAP and POP access; and change the primary address's name and signature. It could
  already read everything, and with `--send` send.
- A filter with a `query` applies Gmail's search syntax to new mail, which the server passes
  through. Gmail checks it.
- Opting in or out means signing in again, made by the owner at a terminal.
- Deleting a filter can't be undone. The mail it already acted on stays as it was.
- The docs carry a third tool list, and the tool-approval advice covers the new tools.

## Alternatives considered

- Allow forwarding, Trash and Spam as Gmail's own filters do — rejected by the owner on
  2026-12-12: a steered chat could leak or delete every future message without a trace.
- Fold filters into `--manage` — rejected because a filter outlasts the chat and needs a scope
  that also reaches the auto-reply. An owner who wants labels and Trash shouldn't get that
  as well.
- An `update_filter` that deletes and recreates — rejected for now: two calls the owner
  approves separately show what changes, and a failure between them would lose the filter.
- No `list_filters` without the opt-in — rejected because it needs no new scope and shows the
  owner what rules already act on their mail.

## Later changes

**2026-12-22, correction:** the Context says Claude's built-in Gmail connector lists and creates
filters. Google's Gmail MCP server, which the connector uses, has both tools, but the connector
offered neither when checked on 2026-12-19 and 2026-12-22. The decision doesn't depend on it.
