# ADR 0010 — Google's MCP requirement covers this server

**Status:** accepted   **Date:** 2026-12-22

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
