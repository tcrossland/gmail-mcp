# Changelog

All notable, user-facing changes. Format: Keep a Changelog; versions follow SemVer.

## [Unreleased]

### Added

- A local MCP server that reads and drafts in one Gmail mailbox per instance, with no tool
  that sends, deletes or labels mail. `create_draft` takes one address or a list for
  `to`, `cc` and `bcc`. Setup: `docs/setup.md`.
- `serve-http`, to run a mailbox's server on Cloud Run for claude.ai behind a bearer token.
  `gmail-mcp remote` deploys, rotates and removes it, from a terminal only, for aliases of up
  to 20 characters. Setup: `docs/remote.md`.
