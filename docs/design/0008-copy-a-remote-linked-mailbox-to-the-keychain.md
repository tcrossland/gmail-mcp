# ADR 0008 — A remote-linked mailbox joins Claude Code by copying its token

**Status:** accepted   **Date:** 2026-12-12

## Context

ADR 0004 lets `gmail-mcp remote link` sign a mailbox in straight to Secret Manager, with
nothing in the Keychain. Such a mailbox couldn't then be added to Claude Code without
fetching its OAuth client's JSON file from Google again, importing it and signing in with
`gmail-mcp login`.

That second sign-in issues a second refresh token under the same OAuth client. Revoking a
token can end the client's whole grant for the account, and the local commands revoke in
several places: `login --relink`, `logout`, and a sign-in refused for its scopes or account.
Any of them could then stop the deployed server. `docs/remote.md` already calls two tokens
under one client untried and unsupported.

A mailbox linked with `login` and then deployed already works both ways, with one token
shared by the Keychain and Secret Manager. `remote deploy` copies it out of the Keychain, and
`remote refresh-token` copies it again after a relink.

## Decision

Add `gmail-mcp remote pull`. It reads the client, the refresh token and the verified address
from Secret Manager through `gcloud`, checks them as `deploy` does, and writes them to the
Keychain through `keyring`. The mailbox is then in the same state as one linked with `login`
and deployed.

- No sign-in, consent screen or revoke. The Keychain gets the token the service runs on.
- A Keychain entry with a different value (client, token or address) is overwritten only
  with `--replace`, since an imported client's secret may exist nowhere else. An old token
  is never revoked, since revoking it could end the shared grant.
- Secret values reach the process on `gcloud`'s standard output and the Keychain through
  `keyring`, never as a command's arguments, and are never printed.

## Consequences

- Adding Claude Code to a remote-linked mailbox is one command, with no file from Google.
- The token is now on the laptop as well, under ADR 0002's caveats about the Keychain. This
  is the owner's choice per mailbox, and ADR 0004's "Secret Manager is the only place" holds
  only until it is made.
- Both copies are one grant. `login --relink` or `logout` on the Mac stops the service, as for
  any mailbox linked both ways; after `remote link --relink`, the Keychain holds a revoked
  token until `remote pull --replace` copies the new one.
- `--manage` and `--send` come from the shared grant, so the local server and the deployed
  one offer the same tools.

## Alternatives considered

- Copy only the OAuth client, then sign in locally with `login` — rejected because it makes a
  second token under the same client, where a revoke on one side can stop the other.
- Store the client in Secret Manager in Google's file format, so `import-client` can read it —
  rejected for the same reason: it still ends in a second sign-in.
- A second OAuth client in the same project for local use — not done. It would give each side
  its own grant, but means another console step per mailbox and two clients to keep track of.
