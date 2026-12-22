# Setting up a mailbox

Each mailbox gets its own Google Cloud project, its own OAuth client and its own server
instance. Repeat these steps once per mailbox. In the commands, replace `<alias>` with a short
name for the mailbox (lower-case letters, digits and hyphens) and `<address>` with its email
address. To deploy the mailbox for claude.ai, keep the alias to 20 characters.

Step 1 is needed however you use the mailbox. For claude.ai only, go from step 1 to
[remote.md](remote.md), which signs in without the Keychain. Steps 2 to 5 set the mailbox up
for Claude Code on this Mac; a mailbox set up that way can be deployed for claude.ai too.
For a mailbox already linked with `remote link`, skip steps 2 and 3: `gmail-mcp remote pull`
copies it to the Keychain, as
[A mailbox also linked for Claude Code](remote.md#a-mailbox-also-linked-for-claude-code)
describes.

You need [uv](https://docs.astral.sh/uv/) installed and this repository cloned at a release
tag ([README](../README.md#setting-up)), and for steps 2 to 5 a Mac.

## 1. Create the OAuth client in Google Cloud

Do this signed in to Google as the mailbox's own account. A Personal-mode app accepts sign-in
only from the account that created it, so the wrong account here means the sign-in in step 3
fails with `client_user_mismatch`. Check the account picker at the top right of the console
before each step.

1. Open the Personal mode onboarding page:
   <https://console.cloud.google.com/auth/overview/personal>.
2. Under **Personal mode project**, choose **Create a new project**. Don't reuse a project that
   holds anything else. For a Google Workspace account, create it under your organisation.
3. For **Application type**, choose **Desktop app**.
4. Tick the Terms of Service box and click **Continue**.
5. In the **OAuth client created** dialog, click **Download JSON**. Google shows the client
   secret only in this dialog. Save the file somewhere that isn't synced (not iCloud Drive,
   Desktop or Documents if iCloud syncs them); `~/Downloads` is fine for the minute before
   step 2.
6. Enable the Gmail API for the same project:
   <https://console.cloud.google.com/apis/library/gmail.googleapis.com>, check the project
   picker shows the new project, then click **Enable**.

Personal mode needs no consent-screen publishing, verification or test users, and its refresh
tokens don't expire after 7 days.

### Google Workspace only: allow the app

`gmail.readonly` and `gmail.compose` are restricted scopes. If your organisation restricts
Gmail access for third-party apps, an administrator has to trust this client before step 3
works. In the [Admin console](https://admin.google.com), go to **Security** > **Access and
data control** > **API controls** > **Manage App Access**, configure a new app by its client
ID (it's in the JSON file, ending `.apps.googleusercontent.com`), and set its access to
**Trusted**. Check the labels against the console: Google moves them.

## 2. Store the client in the Keychain

```bash
cd /path/to/gmail-mcp && uv sync --locked && uv run gmail-mcp import-client --alias <alias> --file ~/Downloads/<client-file>.json && rm ~/Downloads/<client-file>.json
```

The client ID and secret now sit in your login keychain, under the service `gmail-mcp` and the
account `<alias>/client`. Signing in adds two more entries beside it: `<alias>/refresh-token`
and `<alias>/address`, the address the sign-in verified.

## 3. Sign in

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp login --alias <alias> --email <address>
```

Your browser opens Google's consent screen. Sign in as `<address>` and tick both boxes: read
your email, and manage drafts and send email. The second is the only Gmail permission that
allows drafts, and it also covers sending; the server gives a mailbox no tool that sends
unless you sign it in with `--send`. The command
refuses a grant with a box unticked, and revokes and discards a token for any account other
than `<address>`.

To sign in again to a linked mailbox, add `--relink`. It revokes the stored token at Google
before the browser opens, so a server already running for that mailbox fails until Claude Code
reconnects it (start a new session).

Then check the stored token. `status` also records the address it verified; `serve` refuses to
start for an address other than that one.

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp status --alias <alias> --email <address>
```

The mailbox is now linked on this Mac. To use it from claude.ai as well, go on to
[remote.md](remote.md) and skip its linking section.

## 4. Make a mail folder

Read mail only in Claude Code sessions started in one dedicated folder, here `~/mail`. The
Keychain entries can be read without a prompt by any script that runs on the same Python, so
a session that reads email, and is steered by a message to run commands, could read a token.
The folder's settings stop such a session from using or sending it: its Bash commands run in
Claude Code's sandbox with no network access unless you approve a prompt, Google's hosts are
refused outright, and every tool that could send data elsewhere is denied.

Create `~/mail/.claude/settings.json`:

```json
{
  "disableClaudeAiConnectors": true,
  "sandbox": {
    "enabled": true,
    "allowUnsandboxedCommands": false,
    "failIfUnavailable": true,
    "network": {
      "allowedDomains": [],
      "deniedDomains": [
        "gmail.googleapis.com",
        "oauth2.googleapis.com",
        "www.googleapis.com",
        "accounts.google.com",
        "*.googleapis.com"
      ]
    }
  },
  "permissions": {
    "defaultMode": "default",
    "disableAutoMode": "disable",
    "disableBypassPermissionsMode": "disable",
    "allow": [],
    "ask": [],
    "deny": [
      "WebFetch",
      "WebSearch",
      "Artifact",
      "ArtifactData",
      "ArtifactComments",
      "DesignSync",
      "SendMessage",
      "SendToProject",
      "SendToProjectContext",
      "RemoteTrigger",
      "Agent",
      "Workflow"
    ]
  }
}
```

Then add to `deny` a `mcp__<server>__*` rule for every other MCP server that can send data out
of the session: connectors the desktop app supplies (they appear under their own server names,
not as `claude_ai_…`), browser, terminal and computer-use tools, artifact publishing, and
anything that starts another session. For a Claude Code plugin that brings MCP servers, turn
the plugin off in the folder instead, under `enabledPlugins` in the same file:
`"enabledPlugins": {"<plugin>@<marketplace>": false}`. `claude mcp list`, run in the folder,
shows each remaining server; a plugin's appear as `plugin:<plugin>:<server>`, and plugins
synced from claude.ai come from the `synced` marketplace. The desktop app and the `claude` CLI
load different servers, so in the client you use for mail, ask a session in the folder to list
its tools and check that only the `mcp__gmail-<alias>__…` tools remain. From the CLI,
`claude --strict-mcp-config --mcp-config <file>`, with a file that lists the `gmail-<alias>`
servers, leaves out other configured servers; keep the deny list and the tool-list check
anyway.

The three mode settings keep every session in the folder in default mode: auto mode's
classifier can't approve network access, and bypass mode can't skip the prompt. A Bash
command that tries any host asks you first; Google's hosts are refused without asking.

Keep the folder out of iCloud Drive, Dropbox and any other synced folder. Sandboxed Bash can
write files there, and a sync client would upload them outside the sandbox's network
controls.

Allowed domains and permission allow rules add up across settings files. A
`sandbox.network.allowedDomains` entry or a `WebFetch(domain:…)` allow rule in your user
settings opens that host to the folder's sandbox too, and a `Bash(…)` allow rule there skips
the Bash prompt in the folder. After changing user or managed settings, check that they hold
no `sandbox.network.allowedDomains` entry and no `WebFetch(domain:…)` allow rule.

Open the folder in Claude Code once and accept the trust dialog, or its allow rules are
ignored.

## 5. Register the server in the mail folder

```bash
cd ~/mail && claude mcp add --scope local gmail-<alias> -- /path/to/gmail-mcp/.venv/bin/gmail-mcp serve --alias <alias> --email <address>
```

Local scope keeps the server out of every other folder. Its tools appear as
`mcp__gmail-<alias>__<tool>`. In `~/mail/.claude/settings.json`, allow the reads and ask
before each draft:

```json
"allow": [
  "mcp__gmail-<alias>__list_accounts",
  "mcp__gmail-<alias>__search_threads",
  "mcp__gmail-<alias>__get_thread",
  "mcp__gmail-<alias>__get_message",
  "mcp__gmail-<alias>__list_labels",
  "mcp__gmail-<alias>__list_filters",
  "mcp__gmail-<alias>__list_drafts",
  "mcp__gmail-<alias>__get_draft",
  "mcp__gmail-<alias>__download_attachment"
],
"ask": [
  "mcp__gmail-<alias>__create_draft"
]
```

Read each draft before approving it. Email is text other people wrote, and a message can try
to steer Claude into copying one mailbox's content into a draft in another.

### Tools that change mail

To let Claude also label, archive, trash and mark mail as spam, manage labels and edit drafts
in this mailbox, sign in with `--manage`. The tools and what opting in risks are under
[Tools that change mail](tools.md#tools-that-change-mail). For a mailbox already linked
(leave out `--relink` for a new one):

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp login --alias <alias> --email <address> --relink --manage
```

Tick all three boxes on Google's consent screen. If the mailbox is also deployed for
claude.ai, this revokes the token its service uses, and copying the new one there gives
claude.ai the same tools: see
[Letting a mailbox change mail](remote.md#letting-a-mailbox-change-mail) before you do.

Restart Claude Code sessions in the mail folder, then list each new tool under `ask`, never
`allow`:

```json
"ask": [
  "mcp__gmail-<alias>__create_draft",
  "mcp__gmail-<alias>__label_thread",
  "mcp__gmail-<alias>__unlabel_thread",
  "mcp__gmail-<alias>__label_message",
  "mcp__gmail-<alias>__unlabel_message",
  "mcp__gmail-<alias>__update_message_labels",
  "mcp__gmail-<alias>__trash_thread",
  "mcp__gmail-<alias>__untrash_thread",
  "mcp__gmail-<alias>__trash_message",
  "mcp__gmail-<alias>__untrash_message",
  "mcp__gmail-<alias>__mark_thread_spam",
  "mcp__gmail-<alias>__unmark_thread_spam",
  "mcp__gmail-<alias>__mark_message_spam",
  "mcp__gmail-<alias>__unmark_message_spam",
  "mcp__gmail-<alias>__create_label",
  "mcp__gmail-<alias>__update_label",
  "mcp__gmail-<alias>__delete_label",
  "mcp__gmail-<alias>__update_draft",
  "mcp__gmail-<alias>__delete_draft"
]
```

To opt out, run the same command without `--manage` and remove those rules. A sign-in keeps
only the flags given on it: add `--send` and `--filters` too if the mailbox has them.

### Tools that send mail

To let Claude send, reply and forward from this mailbox, sign in with `--send`, keeping
`--manage` and `--filters` if the mailbox has them. The tools and what opting in risks are under
[Tools that send mail](tools.md#tools-that-send-mail).

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp login --alias <alias> --email <address> --relink --send
```

Tick every box on Google's consent screen. Restart Claude Code sessions in the mail folder,
then add the three tools under `ask`, never `allow`:

```json
"mcp__gmail-<alias>__send_message",
"mcp__gmail-<alias>__reply",
"mcp__gmail-<alias>__forward"
```

Read the recipients and the text before approving each one: sent mail can't be recalled.
These three tools send data out of the mail folder, which its settings otherwise prevent, so
your approval of each call is what stands between a message's instructions and your mail
leaving. To opt out, run the command without `--send` and remove those rules.

A mailbox can also draft and send from other addresses you have verified for it in Gmail.
See [Sending from another address](tools.md#sending-from-another-address).

### Tools that make filters

To let Claude make and delete Gmail filters in this mailbox, sign in with `--filters`,
keeping `--manage` and `--send` if the mailbox has them. The tools and what opting in risks
are under [Filters](tools.md#filters).

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp login --alias <alias> --email <address> --relink --filters
```

Tick every box on Google's consent screen. Restart Claude Code sessions in the mail folder,
then add the two tools under `ask`, never `allow`:

```json
"mcp__gmail-<alias>__create_filter",
"mcp__gmail-<alias>__delete_filter"
```

To opt out, run the command without `--filters` and remove those rules.

## The command line

| Command | What it does |
|---|---|
| `gmail-mcp remote link` | Signs in and stores the mailbox's client and token in Secret Manager only. `--relink` signs in again; `--manage` adds the tools that change mail, `--send` the ones that send it and `--filters` the ones that make and delete filters. |
| `gmail-mcp remote deploy` | Sets up or updates the mailbox's Cloud Run service. |
| `gmail-mcp remote rotate` | Replaces the service's bearer token. |
| `gmail-mcp remote refresh-token` | Copies a token signed in again with `login` from the Keychain to the service. |
| `gmail-mcp remote pull` | Copies a mailbox linked with `remote link` from Secret Manager to the Keychain, for Claude Code. `--replace` overwrites different entries there without revoking the old token. |
| `gmail-mcp remote remove` | Deletes the service, its secrets, service account and budget. |
| `gmail-mcp serve-http` | Runs the MCP server for one mailbox over HTTP behind a bearer token. Cloud Run starts it. |
| `gmail-mcp import-client` | Stores an OAuth client's JSON file in the Keychain. |
| `gmail-mcp login` | Signs in to the mailbox in your browser and stores the token in the Keychain. `--relink` replaces a linked token; `--manage` adds the tools that change mail, `--send` the ones that send it and `--filters` the ones that make and delete filters. |
| `gmail-mcp status` | Checks the Keychain's token reaches the expected address. |
| `gmail-mcp logout` | Revokes the token and removes it from the Keychain; `--forget-client` removes the client too, and `--keep-grant` leaves the token valid for a deployed server. |
| `gmail-mcp serve` | Runs the MCP server over stdio. Claude Code starts it. |
| `gmail-mcp new-bearer` | Makes a bearer token for `serve-http` and prints its SHA-256. |

Each command takes `--alias`, and all but `import-client`, `logout` and `new-bearer` take
`--email`; the `remote` commands also take `--project`, and all of them but `pull` take
`--region`. Run
`uv run gmail-mcp <command> --help` for the rest, and `uv run gmail-mcp --version` for the
version.

## Where tokens live

A mailbox linked with `remote link` keeps its secrets only in Secret Manager, in its own
project: `gmail-mcp-<alias>-client` holds the OAuth client, `-refresh-token` the token,
`-address` the address the sign-in verified and `-bearer-sha256` the bearer token's hash.

A mailbox linked with `login` keeps them in your login keychain, under the service
`gmail-mcp`: `<alias>/client`, `<alias>/refresh-token` and `<alias>/address`. Keychain Access
shows them. If it is also deployed, Secret Manager holds a copy of each. A mailbox linked
with `remote link` and then copied with `remote pull` is in the same state.

The tokens are stored nowhere else.

## Revoking access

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
[Removing remote access](remote.md#removing-remote-access) for the Cloud Run service and its
secrets, and [Removing a mailbox](#removing-a-mailbox) for the Keychain entries, the local
registration and its permission rules.

## Removing a mailbox

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp logout --alias <alias> --forget-client && cd ~/mail && claude mcp remove --scope local gmail-<alias>
```

`logout` revokes the token at Google and deletes the alias's Keychain entries; without
`--forget-client` it keeps the OAuth client for a later `login`. Then delete the alias's rules
from `~/mail/.claude/settings.json`. To cut access from Google's side as well, remove the app at
<https://myaccount.google.com/connections>, or delete its Google Cloud project.

## After upgrading Python

The Keychain entries record which program created them. If `serve` stops connecting after a
Python upgrade, run `status` for each mailbox in a terminal: macOS may ask whether the new
Python may read them.
