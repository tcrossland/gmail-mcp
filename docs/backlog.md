# Backlog

Ordered top to bottom. The top item is what gets picked up next.
Tag each item — type: feat/fix/debt/chore, value: H/M/L, effort: H/M/L — and a
one-line "why now". Optional ID (BL-NN) only if you want plans or commits to
reference items. Next may group its items under a heading for the release they are
meant for ("### <version>"), earliest first, with the rest under "### Unscheduled";
the release ritual lists any item still under a version's heading when that version
is cut. Later is never grouped by release. When an item ships, delete the line here.
Until a first version is released, CHANGELOG.md (Unreleased) lists only what that
release adds, a line for each capability, so an item that refines one already listed
gets no line of its own. After the first release, move each shipped item's
user-facing outcome to Unreleased. Now names the active plan's file, and reads
"(none — no active plan)" when no plan is live.

## Now (this plan)
- (none — no active plan)

## Next

### 0.1.0
- Correct the descriptions that say it cannot send — fix — value: H, effort: L — `pyproject.toml` says "It cannot send", which `--send` made untrue; `SECURITY.md`'s "Supported versions" needs rewriting once a version exists
- Say how to install a released version — docs — value: H, effort: M — the docs assume a clone and there are no tags; the `gmail-mcp` name on PyPI is another project's, so say so and give the install from a git tag
- List new tools in each release's changelog entry — docs — value: M, effort: L — a tool added by a later deploy arrives on Needs approval in claude.ai, so an owner has to know which ones to set
- Name the command to run when Google refuses the refresh token — fix — value: M, effort: L — an expired or revoked token surfaces as "token endpoint refused the request: invalid_grant", with no pointer to signing in again
- `gmail-mcp --version`, and the version in `list_accounts` — feat — value: M, effort: L — after a release nothing says which version a deployed server runs; keep it out of `/health`, which answers without the bearer token
- A log line for each call that changes or sends mail — feat — value: M, effort: L — the server logs warnings and errors only; the alias, tool and ids, with no content, would show afterwards what was sent or trashed
- Retry a Gmail request on 429 and 5xx — feat — value: M, effort: M — a call fails on the first such response, and a long run of searches can meet Gmail's per-user rate limit
- Issue templates and a short CONTRIBUTING — docs — value: L, effort: L — nothing tells a first contributor how changes are reviewed here
- Type checking in CI — debt — value: L, effort: M — ruff runs, no type checker does

### Unscheduled
- (none)

## Later / maybe
- Inline pictures in new mail — feat — value: L, effort: M — new attachments go as files only; the built-in Gmail connector can show one inside the text
- Mail filters (`list_filters`, `create_filter`) — feat — value: M, effort: H — needs `gmail.settings.basic`, so an ADR, a change to the scope invariant and its own opt-in; a filter that forwards or deletes is a standing rule
- Workspace sensitivity labels — feat — value: L, effort: M — the built-in Gmail connector applies them; the scope it needs is unchecked

## Parked (with reason)
- Allowed-recipient list for the sending tools — feat — value: H, effort: M — a server-side check on where mail goes, noted in ADR 0006. Parked by the owner on 2026-12-10, with every tool on both connectors set to Always ask
