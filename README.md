# gmail-mcp

An [MCP](https://modelcontextprotocol.io) server that lets Claude read and draft mail in your
own Gmail and Google Workspace mailboxes. Each mailbox gets its own server instance under a
short alias, such as `work` or `home`, and every result names the mailbox it came from. It
never sends mail, and no third party holds your Google tokens: the server runs on your Mac for
Claude Code, or in your own Google Cloud project for claude.ai, and talks to the Gmail API
directly.

It is for one person who wants Claude to search, read and draft across several of their own
mailboxes without handing their Google tokens to anyone but Google. It runs on macOS,
optionally with Google Cloud Run.

## What it can do

Each instance has eight tools, which Claude Code shows as `mcp__gmail-<alias>__<tool>`:

| Tool | What it does |
|---|---|
| `list_accounts` | Names the mailbox and its address. |
| `search_threads` | Searches with Gmail search syntax, such as `from:x newer_than:7d`. |
| `get_thread` | Reads every message in a thread as plain text, with attachment names. |
| `get_message` | Reads one message. |
| `list_labels` | Lists the mailbox's labels. |
| `create_draft` | Creates a draft, or a reply in an existing thread. It isn't sent. |
| `list_drafts` | Lists drafts, newest first. |
| `get_draft` | Reads one draft. |

There is no tool that sends, deletes, archives or labels mail. The OAuth grant holds two
scopes: `gmail.readonly`, and `gmail.compose` for drafts. Google offers no scope that allows
drafts without also allowing sending, so the guard against sending is that no code here sends.
`tests/test_server.py` checks the tool list is exactly these eight, and `tests/test_oauth.py`
that the scopes are these two.

## How it keeps mail and tokens safe

- **One Google Cloud project and OAuth client per mailbox**, in Google's Personal mode, which
  accepts sign-in only from the account that created it.
- **Tokens in the macOS Keychain**, never in the repository or a synced folder. Sign-in runs
  only from the command line, and it refuses a grant with the wrong scopes or the wrong
  account.
- **Mail tools in one sandboxed folder.** The servers are registered only in a dedicated
  folder. Claude Code sessions there run shell commands in a sandbox with no network access
  unless you approve a prompt, Google's hosts are refused outright, and every tool that could
  send data elsewhere is denied. A session there can still read a token from the Keychain,
  but it has no route out of the machine without your approval.
- **A prompt before each draft.** In the mail folder, reads run without asking and each draft
  waits for your approval.

The reasoning is in the design decisions:
[one server instance per mailbox](docs/design/0001-own-server-one-instance-per-mailbox.md),
[reading mail in a sandboxed folder](docs/design/0002-read-mail-in-a-sandboxed-folder.md) and
[remote access on Cloud Run](docs/design/0003-remote-access-on-cloud-run.md).

## Setting up

You need a Mac, [uv](https://docs.astral.sh/uv/), [Claude Code](https://code.claude.com), and
a Google account for each mailbox. uv installs Python 3.15 for the project.

[docs/setup.md](docs/setup.md) walks through each mailbox: creating the OAuth client, storing
it in the Keychain, signing in, making the mail folder and registering the server. The
command line it uses:

| Command | What it does |
|---|---|
| `gmail-mcp import-client` | Stores an OAuth client's JSON file in the Keychain. |
| `gmail-mcp login` | Signs in to the mailbox in your browser. `--relink` replaces a linked token. |
| `gmail-mcp status` | Checks the stored token reaches the expected address. |
| `gmail-mcp logout` | Revokes the token and removes it; `--forget-client` removes the client too. |
| `gmail-mcp serve` | Runs the MCP server for one mailbox over stdio. Claude Code starts it. |
| `gmail-mcp serve-http` | Runs it over HTTP behind a bearer token, for claude.ai. |
| `gmail-mcp new-bearer` | Makes a bearer token for `serve-http` and prints its SHA-256. |

Each command takes `--alias`, and all but `import-client`, `logout` and `new-bearer` take
`--email`. Run
`uv run gmail-mcp <command> --help` for the rest.

### Where tokens live

In your login keychain, under the service `gmail-mcp`: `<alias>/client` holds the OAuth
client, `<alias>/refresh-token` the token, and `<alias>/address` the address the sign-in
verified. Keychain Access shows them. Local use stores nothing outside the Keychain; remote
access also copies them to Secret Manager in the mailbox's own project.

To add a mailbox, repeat the setup for it under a new alias.

### Revoking access

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp logout --alias <alias>
```

`logout` revokes the token at Google and deletes it from the Keychain. To cut access from
Google's side as well, remove the app at <https://myaccount.google.com/connections>, or delete
the mailbox's Google Cloud project. [Removing a mailbox](docs/setup.md#removing-a-mailbox)
covers the rest: the client, the server registration and its permission rules.

## Remote access

Claude.ai chats, the mobile app and cloud scheduled tasks can't start a local server. For
those, each mailbox's server can run on Google Cloud Run in that mailbox's own project, with
its tokens in Secret Manager, and be added to claude.ai as a custom connector. A bearer token
guards the public endpoint. `gmail-mcp remote` sets up the Google Cloud side;
[docs/remote.md](docs/remote.md) has the steps, and
[ADR 0003](docs/design/0003-remote-access-on-cloud-run.md) the threat model and costs: well
under $1 a month for two mailboxes.

Anthropic holds each bearer token as part of the connector's settings. That makes it the one
hosted service with access to the mail in remote use, and it can call the read and draft tools
only, not the Gmail API.

claude.ai has none of the local folder's sandbox or deny rules. Its per-tool permissions are
the controls there: approve each draft, and block the send tools of any other mail connector.
Three cases call tools without asking, `create_draft` included: a chat in auto mode, Research
mode, and cloud scheduled tasks. A draft made there still can't send itself, but you won't see
it first. Switch a chat to manual mode before asking it to draft.

## Development

```bash
uv sync --locked
```

```bash
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check .
```

The tests use a fake Google endpoint and an in-memory keyring: they need no network and don't
touch the Keychain. CI runs the same commands on every pull request and on each push to `main`,
and builds the `Dockerfile`'s image.
Changes are listed in [CHANGELOG.md](CHANGELOG.md).

### Updating the pinned dependencies

Every dependency is pinned to an exact version in `pyproject.toml`, including the build
backend `uv_build`, and `uv.lock` pins the rest with hashes. To move one:

1. Read the new version's release notes, and its licence from its own metadata or LICENSE
   file.
2. Change its pin in `pyproject.toml`. For a package that is only in `uv.lock`, skip this
   step and pass `--upgrade-package <name>` to `uv lock` instead.
3. Update the lockfile, then run the tests and checks:

```bash
cd /path/to/gmail-mcp && uv lock && uv sync --locked && uv run pytest && uv run ruff check . && uv run ruff format --check .
```

uv itself is pinned in the `Dockerfile` and in `.github/workflows/ci.yml`: move both with
`uv_build`, and replace the workflow's checksum with the new release's. The workflow also pins
each action's commit.

`uv tree --outdated` lists the packages with newer releases. After the update, restart Claude
Code sessions in the mail folder so each server runs the new code.

## Licence

MIT. See [LICENSE](LICENSE).
