# Remote access from claude.ai

Claude.ai chats, the mobile app and cloud scheduled tasks can't start a local server: they
reach a custom connector from Anthropic's cloud, over public HTTPS. This guide runs one
mailbox's server on Google Cloud Run, in the mailbox's own Google Cloud project, and adds it to
claude.ai as a custom connector. Repeat it once per mailbox. The reasoning, the threat model
and the costs (well under $1 a month for two mailboxes) are in
[ADR 0003](design/0003-remote-access-on-cloud-run.md).

The server has the same eight tools as the local one for Claude Code and no tool that sends
mail. Its URL is public; a bearer token, which only you and claude.ai hold, is the guard. The
server stores only the token's SHA-256.

`gmail-mcp remote` does the Google Cloud part through `gcloud`. You run it in your own
terminal, signed in as the mailbox's address; it won't run without a terminal. It prints each
`gcloud` command before running it. Adding the connector in claude.ai stays manual, since
claude.ai has no API for it.

## Before you start

- The mailbox is linked on your Mac: [setup.md](setup.md) steps 1 to 3 done, and
  `gmail-mcp status` reports it. Steps 4 and 5 there, for Claude Code, aren't needed. The
  remote server uses the same OAuth client and refresh token, copied from the Keychain into
  Google Secret Manager.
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
- You know the mailbox's project ID, shown at the top of its page in the Cloud console, and
  have picked a region near you from Cloud Run's Tier 1 regions on its
  [pricing page](https://cloud.google.com/run/pricing).
- If the project has no billing account linked yet, you have one you can link: its ID is in
  `gcloud billing accounts list`. Docker isn't needed: Cloud Build builds the image from the
  repository's `Dockerfile`.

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
- **Secrets:** copies the OAuth client, the refresh token and the address from the Keychain
  straight into Secret Manager, without showing them, and checks the address is `--email` and
  the client is valid, for the copies and for any already stored. macOS asks whether `security` may read
  each item: choose **Allow**, not **Always Allow**. It makes a bearer token, stores its
  SHA-256 as the fourth secret and prints the token straight away.
- **Build role and deploy:** lets Cloud Build build the image and deploys it, which takes a
  few minutes. A Cloud Run service has two URLs; the server answers to the predictable one,
  `https://gmail-mcp-<alias>-<project-number>.<region>.run.app`, and to any URL the service
  already had, so a connector added with that one keeps working.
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
4. On the connector's page, under **Tool permissions**, set the seven read tools to **Always
   allow** and `create_draft` to **Needs approval**.
5. If the built-in Gmail connector is connected, block its tools that send: `send_message`,
   `reply` and `forward`. A message this server returns could otherwise steer a chat into
   sending mail through it.

Then clear the terminal, so the token isn't left in its scrollback.

Three cases call tools without asking you, even a tool set to **Needs approval**: a chat in
auto mode, Research mode, and cloud scheduled tasks, which run unattended. A draft created there
still can't send itself, but you won't see it before it's made. Switch a chat to manual mode
before asking it to draft.

## Updating the server

After a change to the code, run the step 1 command again. It keeps the secrets, the token and
the host that exist, and deploys a new revision.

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

## The refresh token is shared

The local server and the remote one use the same refresh token. `gmail-mcp login --relink` or
`logout` revokes it at Google, which stops both. After a relink, copy the new token to the
service:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp remote refresh-token --alias <alias> --email <address> --project <project-id> --region <region>
```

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
again. Without `--yes` it asks you to type the alias first. The Keychain entries and any local
registration for Claude Code are unaffected.
