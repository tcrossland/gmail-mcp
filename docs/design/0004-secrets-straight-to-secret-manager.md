# ADR 0004 — A remote-only mailbox's secrets go straight to Secret Manager

**Status:** accepted   **Date:** 2026-12-10
**Amended by:** [ADR 0008](0008-copy-a-remote-linked-mailbox-to-the-keychain.md), which
lets such a mailbox be copied to the Keychain for Claude Code.

## Context

ADR 0001 keeps each mailbox's OAuth client and refresh token in the macOS Keychain, and ADR
0003 added a server on Cloud Run that reads copies of them from Secret Manager. Setting up
the remote server therefore meant signing in on a Mac with `gmail-mcp login`, then letting
`gmail-mcp remote deploy` read the Keychain with macOS's `security` command and copy the
entries out.

The main use is now claude.ai through Cloud Run. For a mailbox used only there, the Keychain
is a stop on the way to the place the secrets are needed, and it has costs:

- A second copy of each refresh token sits on the laptop, where ADR 0002 already finds the
  Keychain too easy to read from a script on the same Python.
- Remote-only use needs macOS, though nothing on Cloud Run does.
- A token signed in again has to be copied out a second time (`remote refresh-token`).

Two things stay fixed. A Personal-mode OAuth client is a Desktop app client, which signs in
through a loopback redirect on the machine that starts it. And ADR 0001 keeps sign-in on a
command the owner starts, never a tool and never a public page.

## Decision

Add `gmail-mcp remote link`. For a mailbox used only from claude.ai it:

- signs in on the owner's machine with the same loopback flow, scope check and account check
  as `gmail-mcp login`;
- writes the OAuth client, the refresh token and the verified address to Secret Manager in
  the mailbox's own project, through `gcloud` on stdin, and nowhere else;
- never reads or writes the Keychain.

Secret Manager is then the only place such a mailbox's secrets are stored. The Keychain
remains the home of a mailbox that Claude Code uses, and `remote deploy` still copies from it
when Secret Manager lacks a secret, so a mailbox used both ways works as before.

`gmail-mcp logout --keep-grant` removes a mailbox's Keychain entries without revoking its
token, for a mailbox that moves from both uses to claude.ai only.

This amends ADR 0001's "refresh tokens are kept in the macOS Keychain" and its consequence
that the setup is tied to macOS: both now hold for local use only.

## Consequences

- A remote-only mailbox leaves no token on the laptop. The token exists in the sign-in
  process's memory, on `gcloud`'s stdin, and in Secret Manager.
- Remote-only setup needs a browser and the Google Cloud CLI, not the Keychain. It hasn't
  been tried off macOS.
- The machine that signs in still sees the token for a moment, so it must be one the owner
  trusts, as before.
- Signing in again is one command: `remote link --relink` revokes the old token, stores the
  new one and moves the service to it.
- To revoke the old token, `--relink` reads it from Secret Manager into memory. Whoever can
  run `gcloud` as the mailbox's account could already read it.
- The owner needs Secret Manager's API and billing in place before signing in, so the
  command sets those up first and opens the browser only once it can store the result.
- A mailbox now has one of two homes for its secrets, and the docs have to say which commands
  go with which.

## Alternatives considered

- Keep the Keychain as the first stop and delete the entries after the copy — rejected
  because it still needs macOS, and the token rests on disk between the two steps.
- Host the sign-in on Cloud Run — rejected because it needs a Web application client and a
  public sign-in page, which ADR 0001 rules out, and Personal mode's client is a Desktop app.
- Have the local server read Secret Manager too, so there is one home for every mailbox —
  rejected because it puts Google Cloud credentials inside the mail folder that ADR 0002
  keeps off the network.
