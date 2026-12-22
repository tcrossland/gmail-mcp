# ADR 0010 — Google's MCP requirement covers this server

**Status:** accepted   **Date:** 2026-12-22
**Amended:** the trial is done and the choice made, under [Later changes](#later-changes).

## Context

From 2027-02-01 Google requires AI agents to reach Workspace data through its own MCP servers
or its command-line tool, `gwscli`. This server calls the Gmail API directly.

The rule is section 1 of the
[Workspace AI Tools Addendum](https://workspace.google.com/terms/ai-tools), which supplements
the Google APIs Terms of Service. Read 2026-12-22, in the version of 2026-12-21:

- It applies to any software that can obtain user data through a Workspace API and is driven
  by an AI agent or model. Claude calling this server's tools fits that.
- Only an MCP server or tool interface that Google makes available meets it. Running your own
  doesn't.
- Gmail is covered as a service, with no exception for a consumer account or for personal use.
  Google's [guide to its Gmail MCP server](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server)
  has a setup for one person's own account.
- It forbids disguising a tool to avoid the rule.
- A tool that a Workspace administrator certifies under the
  [internal-use exception](https://developers.google.com/workspace/guides/quota-dashboard#turn-on-internal)
  is exempt. The version of 2026-11-24 didn't have this exemption.

The exception needs a Workspace super administrator, a project in the organisation, and OAuth
clients with an Internal audience or service accounts. The administrator attests that no third
party uses the project to reach Workspace data.

Google's pages differ on what happens on 2027-02-01.
[The announcement](https://workspaceupdates.googleblog.com/2026/11/mcp-servers-cli-standardized-usage-tiers-now-available.html)
says technical enforcement begins.
[The page on usage tiers](https://developers.google.com/workspace/guides/quota-usage-tiers)
says agents that call the REST API directly are held to Standard Tier quotas. Neither says how
Google will recognise them.

This is the maintainer's reading of the terms. Google hasn't confirmed it, and it isn't legal
advice.

## Decision

- Treat the requirement as covering this server, in every mailbox.
- Before 2027-02-01, try having the server call Google's Gmail MCP server in place of the REST
  API, and choose what to do from the result. The trial is on the [backlog](../backlog.md).
- Don't rely on the internal-use exception. Whether its attestation holds when Claude reads
  the mail is a question for Google.
- Say in the README that the requirement applies to anyone who runs this server.

## Consequences

- From 2027-02-01, running the server as it is breaks Google's terms on this reading, and
  Google may block or limit its calls.
- If the trial works, the owner still holds the Google tokens, and the aliases and the opt-in
  per mailbox stay.
- A move needs a new sign-in for each mailbox, on an OAuth client marked for use by an AI
  agent. Google says some of its MCP endpoints
  [accept no other](https://support.google.com/cloud/answer/15549257#agentic-client).
- Google's documented tools don't download attachments or delete drafts, labels or filters, so
  a move may lose those.
- Work that depends on calling the REST API, such as its quota costs, waits for the trial.

## Alternatives considered

- Move to Claude's built-in Gmail connector — kept as the fallback. It reaches several accounts
  and needs no work here, but Anthropic holds the Google tokens and there is no opt-in per
  mailbox for the tools that change or send mail.
- Use the internal-use exception — not relied on, for the reason above. It can't cover a
  consumer mailbox, and a Workspace mailbox on a Personal-type app
  ([ADR 0001](0001-own-server-one-instance-per-mailbox.md)) would need a new project.
- Carry on unchanged — rejected because it breaks the terms on this reading, and the calls
  could stop working.

## Later changes

**2026-12-22, results of the trial:** run on one consumer mailbox, from a Mac, with a
Personal-type Desktop client marked for an AI agent and the scopes of a sign-in with
`--manage`. The calls went to `gmailmcp.googleapis.com/mcp/v1` from a script, not from this
server.

- Google's server accepted the sign-in and listed 30 tools. Searching, reading threads and
  listing labels, filters and drafts all worked.
- A search for 50 threads took 1.7 seconds, and 2.6 through this server's code: one run each.
- Search gives no attachment names. Reading a thread gives them, but no tool downloads the
  file.
- Sending a message to the mailbox's own address, and adding and removing a star, ran with no
  approval.
- Archiving was refused without a person's approval, through each of the three tools tried, and
  so was moving to Trash. For both, Google offers only "Allow once" and "Don't allow", so
  neither can run in a scheduled task with no one there.
- Claude's built-in Gmail connector archived the same message with no approval prompt from
  Google, from Claude Code and then in a one-off scheduled task on claude.ai with no one there.
  Nothing read explains the difference, so Google may start asking there too.
- On a Workspace mailbox, two more one-off scheduled tasks archived a message through the
  connector and read one from outside the organisation, with no approval prompt. The outside
  message was from Google itself, so mail from others might be treated differently.

[Google's guide to approvals](https://developers.google.com/workspace/guides/mcp-elicitation)
says sending to anyone else asks first and can offer "always allow", and that in a Workspace
mailbox reading mail from outside the organisation asks too, unless an administrator allows
it. Neither was tried through Google's server with this project's own sign-in.

Moving this server onto Google's would keep the Google tokens with the owner and the opt-in
per mailbox. It would lose unattended archiving and trashing, attachment downloads, and
deleting drafts, labels and filters.

**2026-12-22, decision:** move to Claude's built-in Gmail connector before 2027-02-01, in place
of moving this server onto Google's. The connector archives unattended and needs no server.
Its tool list adds three tools to the ones Google's server offered here: they download an
attachment, delete a draft and delete a label (listed, not tried).

- Anthropic then holds the Google tokens, which [ADR 0001](0001-own-server-one-instance-per-mailbox.md)
  set out to avoid.
- No tool is absent because a mailbox didn't opt in. Tools that change or send mail are limited
  by the permissions set on each account's connector instead.
- The connector has no filter tools, so filters are managed in Gmail.
- The deployed servers stay as a fallback until the move is done, and stop before 2027-02-01.
- Look at the decision again if Google starts asking for approval when the connector archives
  or reads mail.

The steps are on the [backlog](../backlog.md).

**2026-12-22, move done:** the owner finished the move the same day. The deployed servers were
removed once the connector had passed its checks, rather than kept as a fallback. Going back would mean
linking and deploying each mailbox again, and only until 2027-02-01.
