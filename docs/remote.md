# Remote access from claude.ai

Claude.ai chats, the mobile app and cloud scheduled tasks can't start a local server: they
reach a custom connector from Anthropic's cloud, over public HTTPS. This guide runs one
mailbox's server on Google Cloud Run, in the mailbox's own Google Cloud project, and adds it to
claude.ai as a custom connector. Repeat it once per mailbox. The reasoning, the threat model
and the costs (well under $1 a month for two mailboxes) are in
[ADR 0003](design/0003-remote-access-on-cloud-run.md).

The server has the same tools as the local one for Claude Code, and no tool that sends mail
unless the mailbox opts in.
Its URL is public; a bearer token, which only you and claude.ai hold, is the guard. The server
stores only the token's SHA-256.

`gmail-mcp remote` does the Google Cloud part through `gcloud`. You run it in your own
terminal, signed in as the mailbox's address; it won't run without a terminal. It prints each
`gcloud` command before running it. Adding the connector in claude.ai stays manual, since
claude.ai has no API for it.

## Before you start

- The mailbox has its OAuth client: [setup.md](setup.md) step 1 done, and the JSON file it
  downloads still to hand. The rest of that guide is for Claude Code.
- The [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) is installed and signed in
  as the mailbox's address, the account that created its Personal-mode project.
  `gmail-mcp remote` runs `gcloud` as that address whichever account is active, so other accounts can stay
  signed in. If `gcloud auth list` doesn't list the address, sign it in:

```bash
gcloud auth login <address> --no-launch-browser
```

  The command prints a link: open it in a browser, sign in as that address, and paste the code
  it shows back into the terminal. It also makes the address `gcloud`'s active account;
  `gcloud config set account <other-address>` switches back.

  A Google Workspace address can be asked to prove itself again later, when the session
  length its administrator sets for Google Cloud runs out. A `remote` command then stops with
  `Reauthentication failed. cannot prompt during non-interactive execution`. Run
  `gcloud auth login <address>` in a terminal: it asks for the account's password there, not
  in a browser, and doesn't show it as you type (seen 2026-12-11). To sign in through the
  browser instead, add `--force`.
- You know the mailbox's project ID, shown at the top of its page in the Cloud console, and
  have picked a region near you from Cloud Run's Tier 1 regions on its
  [pricing page](https://cloud.google.com/run/pricing).
- If the project has no billing account linked yet, you have one you can link: its ID is in
  `gcloud billing accounts list`. Docker isn't needed: Cloud Build builds the image from the
  repository's `Dockerfile`.

## Link the mailbox

For a mailbox used only from claude.ai, sign in straight to Secret Manager. Nothing is stored
in the Keychain. Replace the placeholders, and leave out `--billing-account` if the project
already has billing linked:

```bash
cd /path/to/gmail-mcp && uv sync --locked && uv run gmail-mcp remote link --alias <alias> --email <address> --project <project-id> --region <region> --client-file ~/Downloads/<client-file>.json --billing-account <billing-account-id> && rm ~/Downloads/<client-file>.json
```

It links the billing account if none is linked, enables Secret Manager and stores the OAuth
client there, all before the browser opens. Then Google's consent screen opens: sign in as
`<address>` and tick both boxes, read your email, and manage drafts and send email. The
second is the only Gmail permission that allows drafts. The server gives a mailbox no tool
that sends unless you sign it in with `--send`.
The command refuses a grant with a box unticked or for another account, stores the refresh
token and the address it verified as two more secrets, and revokes a token it can't store.

It needs a browser on the machine you run it on. It doesn't use the Keychain, so it isn't
tied to macOS, but it hasn't been tried on another system.

Skip this section for a mailbox already linked for Claude Code with `gmail-mcp login`:
`deploy` copies that mailbox's client and token out of the Keychain.

## 1. Deploy

Replace the placeholders, and leave out `--billing-account` if the project already has
billing linked:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote deploy --alias <alias> --email <address> --project <project-id> --region <region> --billing-account <billing-account-id>
```

It prints a heading for each step:

- **Billing and APIs:** links the billing account if none is linked, then enables Cloud Run,
  Cloud Build, Artifact Registry, Secret Manager and the budgets API.
- **Budget:** 2 a month in the billing account's currency, alerting at 50% and 100% of actual
  spend and at 100% of forecast. If it can't create one, it warns and carries on; create it in
  the console under **Billing** > **Budgets & alerts**
  (<https://console.cloud.google.com/billing/budgets>) with those settings, scoped to the
  project. A budget alerts; it doesn't stop spending.
- **Service account:** `gmail-mcp-<alias>`, which can read this mailbox's four secrets and
  nothing else.
- **Secrets:** keeps the OAuth client, the refresh token and the address that `remote link`
  stored, and checks the address is `--email` and the client is valid. Any of the three that
  Secret Manager lacks it copies from the Keychain, without showing it; macOS then asks
  whether `security` may read each item: choose **Allow**, not **Always Allow**. It makes a
  bearer token, stores its SHA-256 as the fourth secret and prints the token straight away.
- **Build role and deploy:** lets Cloud Build build the image and deploys it, which takes a
  few minutes. A Cloud Run service has two URLs; the server answers to the predictable one,
  `https://gmail-mcp-<alias>-<project-number>.<region>.run.app`, and to any URL the service
  already had, so a connector added with that one keeps working. The service runs at most
  two instances, each handling four requests at once: a call that carries large attachments
  holds about 110 MB, and Cloud Run's default of 80 at once could exhaust an instance's
  512 MiB in the middle of a send.
- **Check:** a request without the token must get 401 and `/health` 200, and a new token must
  be accepted. Each check retries while the new revision starts, for up to about two minutes,
  then stops with what it got.

At the end it prints the connector URL and the bearer token again. Keep the terminal open for
step 2. If a run stops after printing the token and you didn't copy it, run `rotate` (below)
for a new one.

If linking billing or enabling the APIs fails on a Personal-mode project, stop there: ADR
0003's fallback is one new hosting project under your organisation, and `--project` then
names that project for both mailboxes.

## 2. Add the connector in claude.ai

1. In claude.ai, open **Customize** > **Connectors** > **Add** > **Add custom connector**.
2. Name it after the mailbox, for example `Gmail (<alias>)`, and give the connector URL
   `deploy` printed.
3. Under the advanced settings, send the bearer token `deploy` printed as **Authorization:
   Bearer**. Changing it later means removing the connector and adding it again.
4. On the connector's page, under **Permissions**, set the nine read tools to **Always
   allow** and `create_draft` to **Always ask**.
5. If the built-in Gmail connector is connected, block its tools that send: `send_message`,
   `reply` and `forward`. Do so for every account connected to it, since each has its own
   copy of the tools (seen 2026-12-22). A message this server returns could otherwise steer a
   chat into sending mail through one.

Then clear the terminal, so the token isn't left in its scrollback.

claude.ai offers four settings for each tool (seen 2026-12-10): **Always allow**, **Needs
approval**, **Always ask** and **Blocked**. **Needs approval** asks before each use except in
a chat in auto mode, where a tool is called unasked unless an automated check flags it as
risky. **Always ask** asks in auto mode too, so use it for any tool that writes.

A tool the server gains in a later deploy arrives on **Needs approval** (seen 2026-12-10),
whatever the others are set to, so check this page after each deploy that adds tools. Choose
**Refresh tools list** there first: claude.ai keeps the list, and each tool's arguments, from
before the deploy until you do (seen 2026-12-11). A chat that was already open may need
starting again to see the change.

Cloud scheduled tasks run in auto mode with nobody there. One sent mail unasked through a
tool on **Needs approval**; with the tool on **Always ask**, the same task stopped and
waited for approval (both seen 2026-12-10). A Research run leaves out a connector unless its
tools are on **Always allow**.

## Updating the server

After a change to the code, run the step 1 command again. It keeps the secrets, the token and
the host that exist, and deploys a new revision. To check which version a deployed server
runs, ask Claude to call `list_accounts`: the result's `server_version` is the version in the
clone it was deployed from.

## What the server logs

Each call to a tool that drafts, changes or sends mail writes one line to the service's logs
in Cloud Logging: the mailbox's alias, the tool, whether it worked, and the ids of the
messages, threads, drafts and labels it named or made. For example:

```text
INFO gmail_mcp.server [work] trash_thread ok thread_id=18c2f0a1b2c3d4e5 result.thread_id=18c2f0a1b2c3d4e5
```

A line never holds an address, a subject or any text of a message. A value is shown only
when it is shaped like an id (letters, digits, `_` and `-`); anything else shows as `?`. A
single word passed where an id belongs is shaped like one, so it is shown. A failed call's
labels are counted, not shown, since a label's name given in place of its id is the likeliest
cause. The read tools write no line, and the server turns off the HTTP library's own request
lines, which would hold each search's query. The local server writes the same lines to its
standard error.

## Rotating the bearer token

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote rotate --alias <alias> --email <address> --project <project-id> --region <region>
```

This prints a new token before storing its hash, switches the service to a revision that
reads the new hash, destroys the old hash, and checks the new token is accepted. Once
`rotate` finishes, the old token no longer works. Remove the connector in claude.ai and add
it again with the new token, as in step 2. Before a first deploy, `rotate` only stores the
token (enabling Secret Manager if needed), and `deploy` then uses it.

Rotating also means a revision from before the rotation can't start again, since its hash is
destroyed: roll back by deploying, not by switching traffic to an old revision.

## Signing in again

For a mailbox linked with `remote link`:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote link --alias <alias> --email <address> --project <project-id> --region <region> --relink
```

It revokes the stored token before the browser opens, so the service fails from then until
the new token is stored. It then moves the service to the new token, destroys the old
version and checks the endpoint answers.

## Letting a mailbox change mail

A mailbox signed in with `--manage` also gets the tools that label, archive, trash, mark spam,
manage labels and edit drafts, listed under
[Tools that change mail](tools.md#tools-that-change-mail). Read what opting in risks
there first. The sign-in asks for one more scope, `gmail.modify`: tick every box on Google's
consent screen.

For a mailbox linked with `remote link`, sign in again with the flag:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote link --alias <alias> --email <address> --project <project-id> --region <region> --relink --manage
```

A service deployed before these tools existed needs the new code as well: run `remote deploy`
again, as under [Updating the server](#updating-the-server). Add `--manage` to the first
`remote link` to opt a new mailbox in from the start.

Then, in claude.ai, open the connector's page and set every new tool under **Permissions**
to **Always ask**: see [step 2](#2-add-the-connector-in-claudeai) for why not **Needs
approval**. The new tools appear there without removing and adding the connector again (seen
2026-12-10).

To opt out, run the same command without `--manage`. The server then starts without these
tools. Every later `--relink` needs `--manage` again to keep them, and `--send` and
`--filters` likewise: a sign-in asks Google only for what its flags name.

For a mailbox linked with `gmail-mcp login`, add `--manage` to `login --relink` instead, then
copy the token to the service as the next section describes. The local server and the remote
one share that token, so both get the tools or neither does. Giving each its own token with a
different choice hasn't been tried and isn't supported: both would sit under one OAuth
client, where revoking one can end the other.

## Letting a mailbox send mail

A mailbox signed in with `--send` also gets `send_message`, `reply` and `forward`, listed
under [Tools that send mail](tools.md#tools-that-send-mail). Read what opting in risks
there first: sent mail can't be recalled, and your approval of each call is the only check on
where it goes.

Sign in again with the flag, keeping `--manage` and `--filters` if the mailbox has them:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote link --alias <alias> --email <address> --project <project-id> --region <region> --relink --send
```

The sign-in asks for one more scope, `gmail.send`: tick every box on Google's consent
screen. A service deployed before these tools existed needs the new code first, so run
`remote deploy` as under [Updating the server](#updating-the-server).

Then, in claude.ai, set the three tools to **Always ask** on the connector's page. Each
call then stops at a prompt listing its arguments. Answer with **Allow once**: the prompt
also offers **Always allow** (seen 2026-12-10), which would let every later send through
unasked. The three tools arrive on **Needs approval**, which a scheduled task doesn't stop for, so
set them before anything else uses the mailbox. In a scheduled task the prompt's second
button is **Allow for all scheduled runs**: don't use it for a tool that sends.

To opt out, sign in again without `--send`. As with `--manage`, a mailbox linked with
`gmail-mcp login` takes the flag on `login --relink`, and shares its choice with its
deployed service.

A mailbox can also draft and send from other addresses you have verified for it in Gmail,
with no further sign-in. See
[Sending from another address](tools.md#sending-from-another-address).

## Letting a mailbox manage filters

A mailbox signed in with `--filters` also gets `create_filter` and `delete_filter`, listed
under [Filters](tools.md#filters). Read what opting in risks there first: a filter keeps
acting on new mail with no one approving it.

Sign in again with the flag, keeping `--manage` and `--send` if the mailbox has them:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote link --alias <alias> --email <address> --project <project-id> --region <region> --relink --filters
```

The sign-in asks for one more scope, `gmail.settings.basic`: tick every box on Google's
consent screen. A service deployed before these tools existed needs the new code first, so
run `remote deploy` as under [Updating the server](#updating-the-server).

Then, in claude.ai, set the two tools to **Always ask** on the connector's page, and answer
each prompt with **Allow once**. They arrive on **Needs approval**, which a scheduled task
doesn't stop for, so set them before anything else uses the mailbox.

To opt out, sign in again without `--filters`. Filters already made stay in Gmail until you
delete them there or with `delete_filter`. As with `--manage`, a mailbox linked with
`gmail-mcp login` takes the flag on `login --relink`, and shares its choice with its
deployed service.

## A mailbox also linked for Claude Code

To add Claude Code to a mailbox linked with `remote link`, copy its client, token and address
from Secret Manager to the Keychain:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote pull --alias <alias> --email <address> --project <project-id>
```

No browser opens and nothing is revoked. If the Keychain already holds a different client,
token or address for the alias, it stops: a client imported for this Mac may exist nowhere
else. `--replace` overwrites them, without revoking the old token. Then check the
token with `gmail-mcp status` and carry on from step 4 of [setup.md](setup.md). The reasoning
is in [ADR 0008](design/0008-copy-a-remote-linked-mailbox-to-the-keychain.md).

The local server and the remote one then use the same refresh token. `gmail-mcp login
--relink` or `logout` revokes it at Google, which stops both. After a relink, copy the new
token to the service:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote refresh-token --alias <alias> --email <address> --project <project-id> --region <region>
```

To stop using the mailbox from Claude Code but keep the deployed server, remove the Keychain
entries without revoking the token:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp logout --alias <alias> --keep-grant --forget-client
```

From then on, sign in again with `remote link --relink`.

After `remote link --relink` on a mailbox that is still linked for Claude Code, the Keychain
holds the revoked token. Copy the new one with `remote pull --replace`, then start a new
Claude Code session.

## Removing remote access

Remove the connector in claude.ai, then:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote remove --alias <alias> --email <address> --project <project-id> --region <region> --yes
```

This deletes the service, its secrets, its service account and its budget, and lists
anything it couldn't delete; run it again to retry, since it skips what's already gone. It
leaves the project, which also holds the mailbox's OAuth client, Cloud Build's build
permission, which other services in the project may use, and the built images in Artifact
Registry; delete the images from the console's Artifact Registry page if you won't deploy
again. Without `--yes` it asks you to type the alias first. Deleting the secrets doesn't
revoke the token at Google: for a mailbox linked with `remote link`, remove the app at
<https://myaccount.google.com/connections> as well. The Keychain entries and any local
registration for Claude Code are unaffected.
