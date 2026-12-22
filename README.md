# gmail-mcp

**Development has stopped, and this repository will be archived in 2027.** From 2027-02-01,
Google's terms appear to rule out running this server as it is: they require AI agents to use
Google's own MCP servers or command-line tool, and this server calls the Gmail API directly.
Personal use isn't exempt, and Google may block or limit its calls from that date.

Use Claude's built-in Gmail connector instead, as the maintainer is moving to do. It can reach
several accounts, in beta on Free, Pro and Max plans
[since 2026-12-16](https://claude.com/changelog/connect-multiple-google-accounts), and needs
no server of your own. A possible exception is a Workspace organisation whose administrator
certifies the server under Google's
[internal-use exception](https://developers.google.com/workspace/guides/quota-dashboard#turn-on-internal).
[ADR 0010](docs/design/0010-googles-mcp-requirement-covers-this-server.md) gives the reasoning
and what the move gives up.

An [MCP](https://modelcontextprotocol.io) server that lets Claude read and draft mail in your
own Gmail and Google Workspace mailboxes. In the mailboxes where you allow it, Claude can
also label, archive or trash mail, and send it. Each mailbox gets its own server instance
under a short alias, such as `work` or `home`, and every result names the mailbox it came
from. A mailbox sends nothing unless you opt it in, and no third party holds your Google
tokens: the server runs in your own Google Cloud project for claude.ai, or on your Mac for
Claude Code, and talks to the Gmail API directly.

It is for one person who wants Claude to search, read and draft across several of their own
mailboxes without handing their Google tokens to anyone but Google. The main use is from
claude.ai, its mobile app and cloud scheduled tasks, through a server on Google Cloud Run.
Claude Code on a Mac can use the same mailboxes through a local server.

## What it can do

Each mailbox's server has ten tools, which read and draft:

| Tool | What it does |
|---|---|
| `list_accounts` | Names the mailbox, its addresses and the server's version. |
| `search_threads` | Searches with Gmail search syntax. |
| `get_thread`, `get_message` | Read a thread or one message. |
| `list_labels`, `list_filters` | List the mailbox's labels and its filters. |
| `create_draft` | Creates a draft or a reply in a thread. It isn't sent. |
| `list_drafts`, `get_draft` | List drafts and read one. |
| `download_attachment` | Reads one attachment, up to 12 MB. |

By default there is no tool that sends, deletes, archives or labels mail. You opt a mailbox
in to more when you sign it in:

- **`--manage` adds eighteen tools that change mail**: label, archive, trash, mark as spam,
  manage labels, and edit or delete drafts. Deleting a draft or a label is permanent; none
  deletes a received or sent message for good.
- **`--send` adds `send_message`, `reply` and `forward`.** Each sends at once, from the
  mailbox's own address or another you have
  [verified for it in Gmail](docs/tools.md#sending-from-another-address).
- **`--filters` adds `create_filter` and `delete_filter`.** A filter acts on new mail as it
  arrives; none made here forwards, trashes or marks spam.

Opting in has a cost. Mail is text other people wrote, and a message can try to steer Claude
into trashing other mail, or into sending your mail to someone else. Sending can't be undone,
and your approval of each call is the only guard. Set these tools to **Always ask**, and
leave a mailbox out if you use it from chats that skip approval.

[docs/tools.md](docs/tools.md) describes every tool, what opting in risks, and the limits on
attachments.

## How it keeps mail and tokens safe

- **One Google Cloud project and OAuth client per mailbox**, in Google's Personal mode, which
  accepts sign-in only from the account that created it.
- **Sign-in only from the command line**, on your own machine. The server has no sign-in
  tool, and a grant with the wrong scopes or the wrong account is refused.
- **On claude.ai, tokens live in Secret Manager** in the mailbox's own project. A bearer
  token guards the server's public endpoint, and the server stores only its SHA-256.
- **Anthropic holds that bearer token** as part of the connector's settings. It is the one
  hosted service with access to the mail, and it can call the server's tools only, not the
  Gmail API.
- **claude.ai's per-tool permissions are the controls.** Set the read tools to **Always
  allow** and every tool that drafts, changes or sends to **Always ask**. **Needs approval**
  is weaker: a chat in auto mode or a scheduled task can call the tool unasked, and a tool
  added by a later deploy starts on it.
  [The connector's settings](docs/remote.md#2-add-the-connector-in-claudeai) have the detail.
- **In Claude Code, tokens live in the macOS Keychain**, and the mail tools are registered
  only in one sandboxed folder, where each draft, change and send waits for your approval. A
  session there can still read a token from the Keychain, but it has no route out of the
  machine without your approval. [docs/setup.md](docs/setup.md#4-make-a-mail-folder) has the
  detail, and [ADR 0002](docs/design/0002-read-mail-in-a-sandboxed-folder.md) the reasoning.

[SECURITY.md](SECURITY.md) says what the server defends against and what it doesn't, and how
to report a vulnerability. The reasoning is in the [design decisions](docs/design/), which
include the costs of [running on Cloud Run](docs/design/0003-remote-access-on-cloud-run.md).

## Setting up

You need [uv](https://docs.astral.sh/uv/) and a Google account for each mailbox. uv installs
Python 3.15 for the project. For claude.ai you also need the
[Google Cloud CLI](https://cloud.google.com/sdk/docs/install) and a billing account; for
Claude Code, a Mac and [Claude Code](https://code.claude.com).

Clone the repository at a release tag, listed on its
[tags page](https://github.com/tcrossland/gmail-mcp/tags):

```bash
git clone --depth 1 --branch <tag> https://github.com/tcrossland/gmail-mcp.git
```

Every command in these guides runs from that clone, and `remote deploy` builds the server's
image from the clone's `Dockerfile`. There is no package to install: the `gmail-mcp` project
on PyPI is someone else's and unrelated to this one.

Each mailbox takes these steps, repeated under a new alias for each one:

1. **Create its OAuth client** in a Google Cloud project of its own.
   [docs/setup.md](docs/setup.md), step 1.
2. **For claude.ai**: `gmail-mcp remote link` signs in and stores the client and token in
   Secret Manager, `gmail-mcp remote deploy` runs the server on Cloud Run, and you add it to
   claude.ai as a custom connector. [docs/remote.md](docs/remote.md). It costs well under $1
   a month for two mailboxes.
3. **For Claude Code**: store the client in the Keychain, sign in, make the mail folder and
   register the local server. [docs/setup.md](docs/setup.md), steps 2 to 5.

Steps 2 and 3 are independent. For a mailbox used both ways, do step 3 and then deploy:
`remote deploy` copies what it needs from the Keychain.

[The command line](docs/setup.md#the-command-line) lists every command.
[Where tokens live](docs/setup.md#where-tokens-live) and
[Revoking access](docs/setup.md#revoking-access) are in the same guide.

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

```bash
uv run ty check src
```

The tests use a fake Google endpoint and an in-memory keyring: they need no network and don't
touch the Keychain. CI runs the same commands on every pull request and on each push to `main`,
and builds the `Dockerfile`'s image.
Changes are listed in [CHANGELOG.md](CHANGELOG.md), and [CONTRIBUTING.md](CONTRIBUTING.md)
says how a change is made and reviewed.

## Licence

MIT. See [LICENSE](LICENSE).
