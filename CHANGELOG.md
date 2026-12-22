# Changelog

All notable, user-facing changes. Format: Keep a Changelog; versions follow SemVer.

Each release's entry ends with a Tools section naming the tools it adds, or "none". After an
upgrade, claude.ai gives a new tool the **Needs approval** permission, so set each one
yourself.

## [Unreleased]

## [0.2.0] - 2026-12-22

**Development has stopped, and the repository will be archived in 2027.** From 2027-02-01,
Google's terms appear to rule out running this server as it is, for personal use too. Use
Claude's built-in Gmail connector instead. See
[ADR 0010](docs/design/0010-googles-mcp-requirement-covers-this-server.md).

### Added

- `gmail-mcp remote pull` adds a mailbox linked with `remote link` to the Keychain for Claude
  Code. See `docs/remote.md`.
- A picture attached to new mail with `inline` set shows inside the HTML text, as
  `<img src="cid:att0">`. See "Attachments" in `docs/tools.md`.
- `search_threads` takes `messages_per_thread`, up to 5, to give each thread's earlier
  messages beside its latest.
- `list_filters` shows a mailbox's Gmail filters. `--filters` at sign-in adds tools that make
  and delete filters, which can't forward, trash or mark spam. See "Filters" in
  `docs/tools.md`.

### Changed

- The HTTP server runs on Starlette 1.11.1 and uvicorn 0.58.0.

### Tools

- `list_filters`, for every mailbox.
- `create_filter` and `delete_filter`, for a mailbox signed in with `--filters`.

## [0.1.0] - 2026-12-12

### Added

- An MCP server that reads and drafts in one Gmail mailbox per instance, each under an alias,
  run locally for Claude Code. Setup: `docs/setup.md`.
- `gmail-mcp remote`, to run a mailbox's server on your own Cloud Run for claude.ai behind a
  bearer token, with the Google client and token kept in Secret Manager. Setup:
  `docs/remote.md`.
- `--manage` at sign-in opts a mailbox in to eighteen tools that label, archive, trash, mark
  spam, manage labels and edit drafts. See "Tools that change mail" in `docs/tools.md`.
- `--send` at sign-in opts a mailbox in to `send_message`, `reply` and `forward`. See "Tools
  that send mail" in `docs/tools.md`.
- `download_attachment` reads an attachment of up to 12 MB.
- New mail and replies can carry files and add your Gmail signature, and a reply quotes the
  original. See "Attachments" and "Signatures" in `docs/tools.md`.
- Drafts and sent mail show your name beside the mailbox's address.
- `from_address` on the tools that draft and send picks which of a mailbox's verified
  **Send mail as** addresses the mail is from; `list_accounts` lists them as `send_from`.
- A reply goes from the address the message was sent to, when that is one of the mailbox's
  own; `from_address` overrides it.
- `gmail-mcp --version` prints the version, and `list_accounts` gives it as `server_version`.
- Each call to a tool that drafts, changes or sends mail leaves a log line with the mailbox,
  the tool and the ids involved, and no mail content. See "What the server logs" in
  `docs/remote.md`.
- When Google refuses a mailbox's token, the error says how to sign in again.
- A request Gmail refuses as one too many (HTTP 429) is tried again, up to twice; a request
  that sends mail is never repeated. See "Trying a request again" in `docs/tools.md`.

### Tools

All new in this release.

- Every mailbox: `list_accounts`, `search_threads`, `get_thread`, `get_message`,
  `list_labels`, `create_draft`, `list_drafts`, `get_draft`, `download_attachment`.
- With `--manage`: `label_thread`, `unlabel_thread`, `label_message`, `unlabel_message`,
  `update_message_labels`, `trash_thread`, `untrash_thread`, `trash_message`,
  `untrash_message`, `mark_thread_spam`, `unmark_thread_spam`, `mark_message_spam`,
  `unmark_message_spam`, `create_label`, `update_label`, `delete_label`, `update_draft`,
  `delete_draft`.
- With `--send`: `send_message`, `reply`, `forward`.
