# gmail-mcp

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

Each instance has nine tools:

| Tool | What it does |
|---|---|
| `list_accounts` | Names the mailbox, its address and the server's version. |
| `search_threads` | Searches with Gmail search syntax, such as `from:x newer_than:7d`, up to 50 threads a page. |
| `get_thread` | Reads every message in a thread as plain text, and lists each one's attachments. With `format` set to `headers` it returns each message's headers and snippet only, to scan a long thread. |
| `get_message` | Reads one message as plain text. `format` set to `headers` returns its headers and snippet only, and `html` its HTML as it came, cut at 100,000 characters. |
| `list_labels` | Lists the mailbox's labels. |
| `create_draft` | Creates a draft, or a reply in an existing thread with the message it answers quoted after the new text. It can carry files and your Gmail signature. It isn't sent. |
| `list_drafts` | Lists drafts, newest first, up to 50 a page; a search query narrows them. |
| `get_draft` | Reads one draft. |
| `download_attachment` | Reads one attachment, up to 12 MB: text as text, a picture as a picture, any other file as itself. |

Each result that names a thread or a draft has a `view_url` that opens it in Gmail.

When Gmail refuses a request as one too many (HTTP 429), the server waits and tries again,
up to twice. It does the same for a read that meets a server error at Google. A request that
changes mail is not repeated after a server error, since it may have gone through, and a
request that sends mail is never repeated.

A draft, and any mail a mailbox sends, shows the mailbox's sender's name beside its address.
The server finds it when it starts: the name under **Send mail as** in Gmail's settings, or
failing that the name on the newest of the mailbox's 50 most recent sent messages that has
one. Only mail sent from Gmail itself or through its API counts, so a device that sends
notifications as the mailbox doesn't lend it its name, and nor does mail you send from a
desktop program over SMTP. A name changed in Gmail's settings
shows after a restart; one taken from sent mail follows what was last sent under a name. A
mailbox with neither shows the address alone.

By default there is no tool that sends, deletes, archives or labels mail. The OAuth grant
holds two scopes: `gmail.readonly`, and `gmail.compose` for drafts. Google offers no scope
that allows drafts without also allowing sending, so what stops such a mailbox sending is
that the server gives it no tool that sends. `tests/test_server.py` checks the tool list is
exactly these nine and that they only read or create a draft, and `tests/test_oauth.py` that
the scopes are these two.

### Tools that change mail

A mailbox you sign in with `--manage` gets eighteen more tools. Its grant then also holds
`gmail.modify`, the narrowest scope Google accepts for labels and Trash.

| Tools | What they do |
|---|---|
| `label_thread`, `label_message` | Add labels, by the ids `list_labels` gives. `STARRED` stars and `UNREAD` marks unread. |
| `unlabel_thread`, `unlabel_message` | Remove labels. Removing `INBOX` archives and removing `UNREAD` marks read. |
| `update_message_labels` | Add some labels to a message and remove others in one call. |
| `trash_thread`, `trash_message` | Move to Trash, where Gmail keeps mail for 30 days. |
| `untrash_thread`, `untrash_message` | Take out of Trash. |
| `mark_thread_spam`, `mark_message_spam` | Move to Spam, out of the inbox. |
| `unmark_thread_spam`, `unmark_message_spam` | Move from Spam back to the inbox. |
| `create_label`, `update_label`, `delete_label` | Create, rename or delete a label of your own. Deleting is permanent and takes the label off every message. |
| `update_draft` | Replaces a draft's recipients, subject and body. It isn't sent. A draft with an attachment, a Reply-To or another From address is refused. |
| `delete_draft` | Deletes a draft. Permanent: it doesn't go to Trash. |

None of these tools sends mail, and none deletes a received or sent message for good: only a
draft or a label. `gmail.modify` doesn't allow deleting mail without Trash. The server reads
the grant's scopes from Google each time it starts and offers these tools only when the grant
holds `gmail.modify` and nothing unexpected, so there is no setting that turns them on
without the sign-in. `list_accounts` reports `can_change_mail`.

Opting a mailbox in has a cost. Mail is text other people wrote, and a message can try to
steer Claude into archiving or trashing other mail, deleting a label, or rewriting a draft you
wrote before you send it. Set these tools to **Always ask**, and leave a mailbox out if you
use it from chats that skip approval. To opt in or out, see
[Letting a mailbox change mail](docs/remote.md#letting-a-mailbox-change-mail). The reasoning
is in [ADR 0005](docs/design/0005-mail-changing-tools-opt-in-per-mailbox.md).

### Tools that send mail

A mailbox you sign in with `--send` gets three more tools. `--send` and `--manage` are
separate choices, and a mailbox can have either, both or neither.

| Tool | What it does |
|---|---|
| `send_message` | Sends a new message, or a draft that already exists. It can go in an existing thread as a reply, with the message it answers quoted, and can carry files. A draft with another From address is refused. |
| `reply` | Replies to a message in its thread: to the address it is from, or to everyone with `reply_all`. The original is quoted after the new text, with its formatting and the pictures shown inside its text, unless the call sets `quote_original` to false. A message with a Reply-To address is refused until the call names who the reply goes to. |
| `forward` | Sends a message on with its text, formatting and attachments, after an optional note. The original's HTML goes as it came. A message over 10 MB is refused, and so is one with a file the server can't read out of it. |

Each sends at once, from the mailbox's own address, as plain text with an optional HTML
version. None can send from another address.

`create_draft`, `send_message` and `reply` take `attachments`: up to 20 files and 10 MB
together. A file is given in the call as base64, or named by the `message_id` and `part_id`
of an attachment already in the mailbox, which the server fetches itself. `update_draft`
refuses a draft that has files. In a reply that quotes the original, the files share the
10 MB with the quoted text and the pictures it shows; `quote_original` false leaves the
whole 10 MB to the files. A file's name can't be over 255 characters, or hold an encoded
word such as `=?utf-8?b?...?=`, which a mail program may show as some other name. A reply
that quotes lists the pictures it carried as `inline_pictures` in its result, as a forward
does.

In claude.ai, naming a file in the mailbox is the form that works. A file uploaded to the
chat can't be handed to the server: the model would have to write its base64 out in the
call, and a 34 KB picture already overran what it can write (tested 2026-12-10). Base64
suits only content of a few kilobytes that the model writes itself.

Every tool that writes mail takes `include_signature`, which adds a Gmail signature after
the new text: the one chosen under "For new emails use" in Gmail's settings for the
mailbox's address. A signature that is saved there but not chosen isn't added. It is off
unless the call sets it.

The sign-in asks Google for one more scope, `gmail.send`. It gives the grant no new power,
since `gmail.compose` can already send: the server reads it as the sign that you chose
sending, and offers these tools only when it is there. `list_accounts` reports `can_send`.

Sending is the one thing here that can't be undone. A message can try to steer Claude into
mailing your mail to someone else, or sending in your name, and `forward` hands over a
message and its attachments in one call. A reply carries the text of the message it answers
to everyone it goes to. The server doesn't check who mail goes to: your
approval of each call is the only guard. Set these tools to **Always ask** and read each
call before approving it. Two calls don't show who the mail goes to: `reply` with
`reply_all`, which copies everyone the message went to, and `send_message` with a draft's
id. Ask Claude to list the recipients, or read the draft, first. Leave a mailbox out if you
use it from chats that skip approval. To opt in or out, see
[Letting a mailbox send mail](docs/remote.md#letting-a-mailbox-send-mail). The reasoning is
in [ADR 0006](docs/design/0006-sending-mail-opt-in-per-mailbox.md).

## How it keeps mail and tokens safe

In both uses:

- **One Google Cloud project and OAuth client per mailbox**, in Google's Personal mode, which
  accepts sign-in only from the account that created it.
- **Sign-in only from the command line**, on your own machine. It refuses a grant with the
  wrong scopes or the wrong account, and the token never goes in the repository or a synced
  folder.

On claude.ai:

- **Tokens in Secret Manager, in the mailbox's own project**, and nowhere else:
  `gmail-mcp remote link` writes them there as it signs in. The Cloud Run service reads them
  through a service account that can read that mailbox's secrets and nothing else.
- **A bearer token guards the public endpoint.** The server stores only its SHA-256. Anthropic
  holds the token as part of the connector's settings, which makes it the one hosted service
  with access to the mail, and it can call the server's tools only, not the Gmail API.
- **claude.ai's per-tool permissions are the controls.** Set the read tools to **Always
  allow**, `create_draft` and any tool that changes or sends mail to **Always ask**, and block
  the send tools of any other mail connector. **Needs approval** is weaker: a chat in auto
  mode can call such a tool without asking. A cloud scheduled task does the same, and a tool added by a
  later deploy arrives on **Needs approval**, so set it yourself.
  [The connector's settings](docs/remote.md#2-add-the-connector-in-claudeai) have the detail.

In Claude Code:

- **Tokens in the macOS Keychain.** A mailbox linked this way and also deployed has a copy
  in Secret Manager.
- **Mail tools in one sandboxed folder.** The servers are registered only in a dedicated
  folder. Claude Code sessions there run shell commands in a sandbox with no network access
  unless you approve a prompt, Google's hosts are refused outright, and every tool that could
  send data elsewhere is denied. A session there can still read a token from the Keychain,
  but it has no route out of the machine without your approval.
- **A prompt before each draft or change.** In the mail folder, reads run without asking,
  and each draft and each tool that changes mail waits for your approval.

The reasoning is in the design decisions:
[one server instance per mailbox](docs/design/0001-own-server-one-instance-per-mailbox.md),
[remote access on Cloud Run](docs/design/0003-remote-access-on-cloud-run.md), with the threat
model and costs,
[reading mail in a sandboxed folder](docs/design/0002-read-mail-in-a-sandboxed-folder.md), and
[tools that change mail](docs/design/0005-mail-changing-tools-opt-in-per-mailbox.md).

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

The command line:

| Command | What it does |
|---|---|
| `gmail-mcp remote link` | Signs in and stores the mailbox's client and token in Secret Manager only. `--relink` signs in again; `--manage` adds the tools that change mail and `--send` the ones that send it. |
| `gmail-mcp remote deploy` | Sets up or updates the mailbox's Cloud Run service. |
| `gmail-mcp remote rotate` | Replaces the service's bearer token. |
| `gmail-mcp remote refresh-token` | Copies a token signed in again with `login` from the Keychain to the service. |
| `gmail-mcp remote remove` | Deletes the service, its secrets, service account and budget. |
| `gmail-mcp serve-http` | Runs the MCP server for one mailbox over HTTP behind a bearer token. Cloud Run starts it. |
| `gmail-mcp import-client` | Stores an OAuth client's JSON file in the Keychain. |
| `gmail-mcp login` | Signs in to the mailbox in your browser and stores the token in the Keychain. `--relink` replaces a linked token; `--manage` adds the tools that change mail and `--send` the ones that send it. |
| `gmail-mcp status` | Checks the Keychain's token reaches the expected address. |
| `gmail-mcp logout` | Revokes the token and removes it from the Keychain; `--forget-client` removes the client too, and `--keep-grant` leaves the token valid for a deployed server. |
| `gmail-mcp serve` | Runs the MCP server over stdio. Claude Code starts it. |
| `gmail-mcp new-bearer` | Makes a bearer token for `serve-http` and prints its SHA-256. |

Each command takes `--alias`, and all but `import-client`, `logout` and `new-bearer` take
`--email`; the `remote` commands also take `--project` and `--region`. Run
`uv run gmail-mcp <command> --help` for the rest, and `uv run gmail-mcp --version` for the
version.

### Where tokens live

A mailbox linked with `remote link` keeps its secrets only in Secret Manager, in its own
project: `gmail-mcp-<alias>-client` holds the OAuth client, `-refresh-token` the token,
`-address` the address the sign-in verified and `-bearer-sha256` the bearer token's hash.

A mailbox linked with `login` keeps them in your login keychain, under the service
`gmail-mcp`: `<alias>/client`, `<alias>/refresh-token` and `<alias>/address`. Keychain Access
shows them. If it is also deployed, Secret Manager holds a copy of each.

The tokens are stored nowhere else.

### Revoking access

For a mailbox linked with `login`:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp logout --alias <alias>
```

`logout` revokes the token at Google and deletes it from the Keychain. A deployed server that
shares the token stops working too.

For a mailbox linked with `remote link`, remove the app at
<https://myaccount.google.com/connections>, which works for any mailbox, or delete the
mailbox's Google Cloud project.

To take a mailbox down completely, see
[Removing remote access](docs/remote.md#removing-remote-access) for the Cloud Run service and
its secrets, and [Removing a mailbox](docs/setup.md#removing-a-mailbox) for the Keychain
entries, the local registration and its permission rules.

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

### Updating the pinned dependencies

Every dependency is pinned to an exact version in `pyproject.toml`, including the build
backend `uv_build`, and `uv.lock` pins the rest with hashes. To move one:

1. Read the new version's release notes, and its licence from its own metadata or LICENSE
   file.
2. Change its pin in `pyproject.toml`. For a package that is only in `uv.lock`, skip this
   step and pass `--upgrade-package <name>` to `uv lock` instead.
3. Update the lockfile, then run the tests and checks:

```bash
cd /path/to/gmail-mcp && uv lock && uv sync --locked && uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run ty check src
```

uv itself is pinned in the `Dockerfile` and in `.github/workflows/ci.yml`: move both with
`uv_build`, and replace the workflow's checksum with the new release's. The workflow also pins
each action's commit.

`uv tree --outdated` lists the packages with newer releases. After the update, run
`gmail-mcp remote deploy` again for each deployed mailbox, and restart Claude Code sessions in
the mail folder, so each server runs the new code.

## Licence

MIT. See [LICENSE](LICENSE).
