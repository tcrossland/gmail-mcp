# ADR 0001 — Our own local server, one instance per mailbox

**Status:** accepted   **Date:** 2026-12-09
**Amended by:** [ADR 0004](0004-secrets-straight-to-secret-manager.md), on where secrets are
stored, and [ADR 0005](0005-mail-changing-tools-opt-in-per-mailbox.md) and
[ADR 0006](0006-sending-mail-opt-in-per-mailbox.md), on tools and scopes for a mailbox that
opts in.

## Context

Claude's built-in Gmail connector reaches one Google account per Claude account. The owner
wants Claude to read and draft in two mailboxes, one on Google Workspace and one on consumer
Gmail, with each mailbox labelled and no hosted third party holding access to the mail.
Claude must never be able to send.

Three facts shape the choice:

- Drafting needs `gmail.compose`, which Google describes as "Manage drafts and send emails".
  No Gmail scope allows drafts without sending, so only the server's tool set can rule out
  sending.
- Claude Code permission rules match MCP tools by name, not by argument. A server that takes
  the mailbox as a tool argument can't be given per-mailbox rules without a hook.
- Google's OAuth options differ by account. An Internal app serves only its own Workspace
  organisation. An External app in Testing gets refresh tokens that expire after 7 days. An
  unverified External app in production shows a warning, is capped at 100 users, and Google
  doesn't document its token lifetime. A Personal-type app serves only the account that
  created it, with no verification, no user cap and no 7-day expiry.

Two existing servers were reviewed at fixed commits; the findings are in the plan
(`docs/plans/archive/multi-account-gmail.md`, "Stage 0 findings").

## Decision

Build our own MCP server:

- A local stdio server in Python with a fixed tool set: list accounts, search, read a thread or
  message, list labels, create a draft, list and read drafts. No code that sends, deletes,
  modifies or links mail exists in it.
- One instance per mailbox, each registered in Claude Code under its own server name and
  configured with its alias and expected address.
- One Personal-type OAuth app per mailbox, in a Google Cloud project created by that mailbox's
  account, requesting `gmail.readonly` and `gmail.compose` only.
- Sign-in runs from a CLI command the owner starts, never as an MCP tool, and refuses to
  store a token for any account other than the expected one.
- Refresh tokens are kept in the macOS Keychain.

## Consequences

- Plain permission rules work: each mailbox has its own tool names, so reads can be allowed
  and drafts set to ask per mailbox, with no hook.
- Every result names its mailbox, because each server serves exactly one.
- No OAuth verification, user cap, warning screen or 7-day token expiry.
- We maintain the code ourselves, including its dependencies.
- Adding a mailbox means a new Google Cloud project, a sign-in and a new server registration.
- The consumer mailbox's project sits outside the owner's Workspace organisation.
- The servers work only where a local stdio server can run: Claude Code on the owner's Mac.
  claude.ai cloud chats, scheduled tasks and the mobile app can't reach them.
- Keychain storage ties the setup to macOS.
- A stolen refresh token could still send mail, since `gmail.compose` allows it. The Keychain
  doesn't guard it against scripts on the same Python; ADR 0002 sets out what does.

## Alternatives considered

- `gx-55/multi-gmail-mcp` — rejected because it requests send, modify and label scopes, exposes
  send tools that can't be switched off, stores tokens under an unchecked address, and has had
  no maintainer activity since 2026-08-13. Fixing it would replace most of its code.
- `rayhu/surfski` — rejected because it is remote only, needs one External OAuth app for all
  mailboxes, and has two tools that act on mail and can't be switched off (`delete_draft` and
  `unsubscribe`). It remains the reference design if remote access is wanted later.
- Our own server as a single instance with the mailbox as an argument — rejected because
  per-mailbox control would need a PreToolUse hook, which lets the call through if it times
  out, and one OAuth client for both mailboxes forces an unverified External app.
- An Internal OAuth client for the Workspace mailbox — workable, but a Personal-type app for
  each mailbox keeps both on the same setup.

## Later changes

**2026-12-22:** the one-account limit in the Context no longer holds. On 2026-12-16 Anthropic
announced [several Google accounts per Claude account](https://claude.com/changelog/connect-multiple-google-accounts)
for the built-in Gmail, Calendar and Drive connectors, in beta on Free, Pro and Max plans.

The decision stands for its other reasons:

- No hosted third party holds the Google tokens.
- A mailbox has a tool that sends or changes mail only if it opted in at sign-in.
- Every result names its mailbox, and sign-in refuses an account other than the expected one.

**2026-12-22:** Google's terms require AI agents to use its own MCP servers from 2027-02-01,
which puts this server's direct calls to the Gmail API in question. See
[ADR 0010](0010-googles-mcp-requirement-covers-this-server.md). It decides to
move to the built-in connector before that date, giving up the reasons listed above.
