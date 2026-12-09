# Plan: multi-account Gmail access for Claude   (drafted 2026-12-09)

**Status:** draft, awaiting Stage 0

## Goal

Claude can read and draft in more than one Gmail or Google Workspace mailbox in the same
session, with each mailbox labelled by alias, and no third-party hosted service holds access
to the mail.

## Background

- The built-in claude.ai Gmail connector holds one Google account per Claude account. It is
  connected to the `main` mailbox below.
- Users report native multi-account support in the Claude Duet preview and the mobile app, but
  only in some countries. Assume it isn't available; Stage 0 checks first. If it works, this
  plan is redundant.
- The feature request is anthropics/claude-code#27302 (open, no Anthropic reply as of
  2026-12-09). The workarounds below come from that thread and are unverified.

## Mailboxes

Addresses are kept out of the repo. Aliases and types:

| Alias | Type |
|---|---|
| `main` | Workspace, the owner's own organisation |
| `<alias>` | `<Workspace (which organisation) or consumer Gmail>` |

Fill every row before Stage 0 starts. The candidate choice and the OAuth setup both depend on
which mailboxes are consumer Gmail and which are Workspace, and in which organisation.

## Candidates

1. `gx-55/multi-gmail-mcp` on GitHub. Local stdio MCP server, one server for all accounts,
   tokens in a local file. Two users in the thread report it working. A package of the same
   name on npm (v1.0.4 reported) is presumably the same project: confirm that before
   installing anything.
2. `rayhu/surfski` on GitHub. MIT, self-hosted remote MCP server, added to Claude once as a
   custom connector, mailboxes under aliases. Posted by its author; no independent reports.
3. A minimal server of our own on the Gmail REST API, if neither of the above passes review.

Whichever is chosen must expose no tool that sends, deletes or labels mail, or be forked to
remove them (see "Scopes and the no-send guarantee").

Not candidates: hosted services (Fezola, ProxyLoom and similar). They would hold OAuth access
to the mail.

## Known dead ends (do not retry)

- Adding Google's own Gmail MCP endpoint (`gmailmcp.googleapis.com/mcp/v1`) a second time
  with a trailing `?` or other URL variant. Google rejects altered URLs and claude.ai rejects
  duplicates.
- Forwarding other mailboxes into the main one. Reading works, but the built-in connector has
  no `from` field, so replies go out from the main address.

## Constraints

- No third-party code runs against the mail until it has been read and the owner has approved
  it. Pin whatever is approved to a commit or exact version, installed from a lockfile with an
  integrity hash; never run it through `npx` or another unpinned fetch.
- Least privilege: `gmail.readonly` and `gmail.compose` only. No other scope without the
  owner's say-so.
- OAuth clients live in new, dedicated Google Cloud projects. Do not reuse the owner's
  existing projects.
- Tokens and client secrets stay out of the repo and out of any synced folder, iCloud's
  Desktop and Documents sync included. Document where they live and how to revoke them.
- The owner does every Google sign-in, consent screen and Cloud console step. Write exact
  instructions and stop.
- Follow this repo's `CLAUDE.md` and working agreement.

## Scopes and the no-send guarantee

Google describes `gmail.compose` as "Manage drafts and send emails", and no Gmail scope allows
drafts without sending. Both `gmail.readonly` and `gmail.compose` are restricted scopes. So the
scope cannot stop a send: the server must expose no send tool, and a Claude Code deny rule
backs that up. Deleting and labelling need `gmail.modify` or wider, so the scope should refuse
those; the acceptance tests check it.

## Per-mailbox permissions

Claude Code permission rules match MCP tools by name only. A settings file skips any `mcp__`
rule with an argument specifier, and an allow rule with one matches nothing. A server that
takes the account as a tool argument therefore can't get per-mailbox rules. Two ways round it:

- One server instance per mailbox, each registered under its own name, so each mailbox has its
  own tool names.
- A PreToolUse hook that reads `tool_input` and allows, asks or denies per account. A hook
  that times out doesn't block the call, so it must fail closed.

Stage 0 picks one.

## OAuth setup

| Setup | Accounts it serves | Token expiry | Drawbacks |
|---|---|---|---|
| Internal user type | Members of the project's Workspace organisation only; others get an `org_internal` error | The 7-day rule covers External apps in Testing, not this | Can't serve consumer Gmail or another organisation |
| External, Testing | Listed test users | Refresh tokens expire after 7 days. The likely cause of the weekly re-linking reported in the thread | Unusable for daily work |
| External, in production, unverified | Any account | Google's docs state the 7-day rule only for Testing and don't say production tokens escape it | Unverified-app warning; 100 users over the project's lifetime, never reset |
| Personal user type | Only the account that created the app | No 7-day expiry | One account per project; the choice can't be changed later |

Proposed:

- Workspace mailboxes in the owner's organisation: an Internal client in a new project under
  that organisation.
- A consumer Gmail mailbox: a Personal-type app in a new project created by that account. Such
  a project sits outside the owner's organisation, so this needs the owner's explicit
  exception to the project constraint above.
- A mailbox in another Workspace organisation: that organisation's admin controls may block an
  app that asks for restricted scopes. Check before linking.

## Risks

- **Prompt injection.** Every message Claude reads is text someone else wrote. With several
  mailboxes and draft tools in one session, a message can steer Claude into copying one
  mailbox's content into a draft in another. "Ask on drafts" is the guard only if each draft is
  read before it is approved.
- **Supply chain.** An npm package need not match its GitHub source, and install scripts run
  on install.

---

## Stage 0 — check and review, no installs   [not started]
- [ ] The owner fills in the mailbox table.
- [ ] Ask the owner whether "Add another account" appears for Gmail in the Claude mobile app.
      If it does, test it against the acceptance criteria that apply: a search in each mailbox,
      and a draft in the second mailbox with the correct From address, in the surfaces the
      owner uses. If it passes, write up how to use it and close the plan.
- [ ] Read the source of candidates 1 and 2. For each, report:
  - what it does with tokens, and where and how it stores them;
  - which scopes it requests;
  - any network calls other than to Google;
  - whether it exposes send, delete or label tools;
  - whether the account is a tool argument or a server instance;
  - dependency count, install scripts, and anything odd in either;
  - for the npm package, a diff of the published tarball against the GitHub commit, and
    whether it has a provenance attestation;
  - maintenance activity;
  - licence, read from the project's own LICENSE file.
- [ ] Recommend one, or building our own, with reasons.
- [ ] Answer the open questions below, each with a recommendation.
- Acceptance: the owner has chosen a candidate, a deployment model, a per-mailbox permission
  mechanism and an OAuth setup for each mailbox.

Stop for the owner's decision.

## Stage 1 — local setup   [not started]
- [ ] Write the Google Cloud steps for the owner: projects per the OAuth setup chosen, Gmail
      API enabled, consent screen with its user type and publishing status, OAuth client,
      scopes above.
- [ ] Install the approved server at the pinned version and register it as an MCP server, one
      instance per mailbox if Stage 0 chose that.
- [ ] Link each mailbox in the table. The owner does the sign-ins.
- [ ] Permissions: allow reads, ask on drafts, deny everything else, through the mechanism
      Stage 0 chose. Check each rule against the exact tool name of every server.
- [ ] Write the README.
- [ ] Verify against the acceptance criteria below.
- Acceptance:
  - `list accounts` (or equivalent) shows every mailbox in the table by alias.
  - A search for a known recent message succeeds in each mailbox, and the result names the
    mailbox it came from.
  - A draft created for the second mailbox appears in that mailbox's Drafts with the correct
    From address.
  - An attempt to send, delete or label is refused in every mailbox: send because the server
    has no such tool and a deny rule backs that up, delete and label by scope.
  - A search still succeeds in each mailbox 8 days after it was linked.
  - The README covers where tokens live, how to add or remove a mailbox, how to revoke access
    and how to update the pinned version.

Stop for the owner's review.

## Stage 2 — remote access   [not started; only if the owner asks]
- [ ] Make the same mailboxes reachable from claude.ai cloud chats and scheduled tasks, which
      cannot see a local stdio server. Propose hosting, how the endpoint is authenticated and
      what it costs, before building anything.
- Acceptance: the Stage 1 criteria hold from a claude.ai cloud chat.

---

## Open questions for Stage 0

- **Surfaces.** Claude Code only (the CLI and the desktop app's Code tab), or the desktop app's
  Chat tab as well? Claude Code's permission rules and hooks govern Claude Code sessions. An
  MCP server set up for the Chat tab in `claude_desktop_config.json` appears to get only
  per-call approval; the docs imply this without stating it. If Chat is in scope, the server
  itself has to enforce the invariants.
- **Local or remote.** Local is simpler and keeps tokens on the owner's machine, but works only
  while it is on, and only in Claude Code and the desktop app. Surfski is remote by design, so
  the answer bears on the candidate choice.
- **Token lifetime.** Confirm whether an unverified External app in production escapes the
  7-day expiry, if any mailbox ends up on one.
- **Other organisations.** Which Workspace organisations besides the owner's are involved, and
  do their admins allow the app?

## Out of scope

- Calendar and Drive for the second account.
- Sending mail.
- Any change to the existing claude.ai Gmail connector.

## References

- https://github.com/anthropics/claude-code/issues/27302
- https://github.com/anthropics/claude-code/issues/100407
- https://github.com/gx-55/multi-gmail-mcp
- https://github.com/rayhu/surfski
- Gmail API scopes: https://developers.google.com/workspace/gmail/api/auth/scopes
- Refresh token expiry: https://developers.google.com/identity/protocols/oauth2
- App audience (user type, publishing status, Personal apps):
  https://support.google.com/cloud/answer/15549945
- Unverified apps: https://support.google.com/cloud/answer/7454865
- Claude Code permissions: https://code.claude.com/docs/en/permissions
- Claude Code hooks: https://code.claude.com/docs/en/hooks

---

## Deviations

## Decisions

## Corrections
