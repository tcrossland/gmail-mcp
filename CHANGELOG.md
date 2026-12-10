# Changelog

All notable, user-facing changes. Format: Keep a Changelog; versions follow SemVer.

No version has been released yet: everything so far is under Unreleased.

## [Unreleased]

### Added

- An MCP server that reads and drafts in one Gmail mailbox per instance, each under an alias,
  run locally for Claude Code. Setup: `docs/setup.md`.
- `gmail-mcp remote`, to run a mailbox's server on your own Cloud Run for claude.ai behind a
  bearer token, with the Google client and token kept in Secret Manager. Setup:
  `docs/remote.md`.
- `--manage` at sign-in opts a mailbox in to seventeen tools that label, archive, trash, mark
  spam, manage labels and edit drafts. See "Tools that change mail" in the README.
- `--send` at sign-in opts a mailbox in to `send_message`, `reply` and `forward`. See "Tools
  that send mail" in the README.
- `download_attachment` reads an attachment of up to 12 MB.
- Drafts and sent mail show your name beside the mailbox's address.
