# Changelog

All notable, user-facing changes. Format: Keep a Changelog; versions follow SemVer.

No version has been released yet: everything so far is under Unreleased.

## [Unreleased]

### Added

- A local MCP server that reads and drafts in one Gmail mailbox per instance, with no tool
  that sends mail unless the mailbox opts in. `create_draft` takes one address or a list for
  `to`, `cc` and `bcc`.
  Setup: `docs/setup.md`.
- `serve-http`, to run a mailbox's server on Cloud Run for claude.ai behind a bearer token.
  `gmail-mcp remote` deploys, rotates and removes it, from a terminal only, for aliases of up
  to 20 characters. Setup: `docs/remote.md`.
- `gmail-mcp remote link` signs in and stores a mailbox's client and token in Secret Manager
  only, with no Keychain entry; `--relink` signs in again. Setup: `docs/remote.md`.
- `gmail-mcp logout --keep-grant` removes a mailbox's Keychain entries without revoking its
  token, so a deployed server carries on.
- `--manage` on `login` and `remote link` opts a mailbox in to seventeen tools that label,
  archive, trash, mark spam, manage labels and edit drafts. Other mailboxes don't get them.
  See "Tools that change mail" in the README.
- `--send` on `login` and `remote link` opts a mailbox in to `send_message`, `reply` and
  `forward`. See "Tools that send mail" in the README.
- `download_attachment` reads an attachment of up to 5 MB, by the `part_id` that
  `get_message` and `get_thread` now list.
- `create_draft` and `update_draft` take an optional `html_body`.
- Mail and drafts show your name beside the mailbox's address, taken from Gmail's settings
  or recent sent mail.

### Changed

- `get_thread` returns at most 100,000 characters of bodies, newest messages first; older
  bodies are marked `truncated`, and `get_message` still reads one.
- `search_threads` and `list_drafts` fetch their results eight at a time.
- An unexpected error in a tool is logged to stderr with where it failed.
- `gmail-mcp remote` shows `gcloud`'s progress as plain lines, not an animated spinner.

### Fixed

- An HTML message with no `</head>` tag no longer reads as an empty body.
- `gmail-mcp login` no longer stalls behind a browser connection that sends nothing.
- `status` and `import-client` end a failure with one `error:` line, not a traceback.
- A comma inside one `to`, `cc` or `bcc` entry is refused with a message saying how to fix it.
- `gmail-mcp remote rotate` treats a service that never started as not deployed.
