# ADR 0002 — Read mail only in a sandboxed folder

**Status:** accepted   **Date:** 2026-12-09

## Context

ADR 0001 keeps each mailbox's refresh token and OAuth client in the macOS Keychain, through
`keyring`. A review found that this doesn't guard them as ADR 0001 assumed. `keyring` creates
its entries with no access list, so macOS trusts the program that created them: the Python
interpreter. Any script that runs on that interpreter reads them without a prompt, and that
was observed in practice.

The threat that matters is a Claude Code session that reads email. A message can carry
instructions; if the session follows them and has a shell, it can read a token and call
Gmail's API directly, including to send, which `gmail.compose` allows. The server's missing
send tool doesn't help, because no MCP tool is involved.

Claude Code's sandbox confines Bash commands, not MCP servers. Its network allowlist can be
set per folder, `deniedDomains` is refused in every permission mode, and permission rules can
deny the built-in web tools and any MCP server's tools.

## Decision

- Register the servers at local scope in one dedicated folder, so their tools exist only in
  sessions started there.
- In that folder's settings:
  - run Bash in the sandbox with an empty allowlist, no unsandboxed retry, and no fallback if
    the sandbox can't start;
  - refuse Google's API and sign-in hosts by name;
  - deny WebFetch, WebSearch and every other MCP server that can send data out;
  - pin the permission mode to `default`, so no classifier approves network access.

## Consequences

- A session that reads mail can't use a token from its shell: Google's hosts are refused, and
  any other host asks the owner first. Tested with a headless session: both curls refused,
  only the Gmail tools listed.
- A sandboxed shell in that folder can still read the Keychain entries. Getting a token out of
  the session takes the owner's approval of a network prompt.
- Mail tools exist only in sessions started in the mail folder.
- The deny list names this machine's MCP servers. A newly added server that can send data out
  needs a deny rule there too.
- Sessions in other folders have no mail tools, but their shells can read the Keychain too.
  An attack from there needs content that knows this setup exists.

## Alternatives considered

- Empty the Keychain entries' trusted-app list, so every read prompts — rejected because it
  means two prompts per mailbox at every session start, and "Always Allow" undoes it.
- Turn on the sandbox for every project — rejected because every project's shell would lose
  open network access, to guard tools that only one folder needs.
- Accept the risk and document it — rejected because the controls above cost little.
- Run `serve` from a separately signed binary, so other scripts aren't the trusted program —
  rejected for now as more build and signing work than the threat warrants.
