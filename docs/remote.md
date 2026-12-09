# Remote access from claude.ai

Claude.ai chats, the mobile app and cloud scheduled tasks can't start a local server: they
reach a custom connector from Anthropic's cloud, over public HTTPS. This guide runs one
mailbox's server on Google Cloud Run, in the mailbox's own Google Cloud project, and adds it to
claude.ai as a custom connector. Repeat it once per mailbox. The reasoning, the threat model
and the costs (well under $1 a month for two mailboxes) are in
[ADR 0003](design/0003-remote-access-on-cloud-run.md).

The server has the same eight tools as the local one and no tool that sends mail. Its URL is
public; a bearer token, which only you and claude.ai hold, is the guard. The server stores
only the token's SHA-256.

## Before you start

- The mailbox is set up locally: [setup.md](setup.md) steps 1 to 3 done, and
  `gmail-mcp status` reports it. The remote server uses the same OAuth client and refresh
  token, copied from the Keychain into Google Secret Manager.
- The [Google Cloud CLI](https://cloud.google.com/sdk/docs/install) is installed, and you're
  signed in to it as the mailbox's own account, the one that created its Personal-mode
  project:

```bash
gcloud auth login --no-launch-browser
```

  The command prints a link: open it in a browser, sign in as the mailbox's account, and paste
  the code it shows back into the terminal.
- A billing account you can link to the project. Docker isn't needed: Cloud Build builds the
  image from the repository's `Dockerfile`.

Run every block below in the same terminal, after setting these. Replace the placeholders;
`<project-id>` is the mailbox's Personal-mode project, shown at the top of its console page.
Choose a region near you from Cloud Run's Tier 1 regions on its
[pricing page](https://cloud.google.com/run/pricing).

```bash
export ALIAS=<alias> EMAIL=<address> PROJECT=<project-id> REGION=<region> && export SERVICE="gmail-mcp-$ALIAS" && export SA="$SERVICE@$PROJECT.iam.gserviceaccount.com"
```

## 1. Link billing and enable the APIs

Link the billing account to the project in the console:
<https://console.cloud.google.com/billing/linkedaccount>. Check the project picker shows the
mailbox's project first. Then enable the APIs the server needs:

```bash
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project "$PROJECT"
```

If the console won't link billing to a Personal-mode project, or the APIs won't enable, stop
here: ADR 0003's fallback is one new hosting project under your organisation, and these steps
change to match.

## 2. Set a budget alert

In the console, open **Billing** > **Budgets & alerts** > **Create budget**
(<https://console.cloud.google.com/billing/budgets>). Scope it to the project, set 2 a month in
the billing account's currency, and alert at 50% and 100% of actual spend and at 100% of forecast spend. A budget alerts; it
doesn't stop spending.

## 3. Create the service account

```bash
gcloud iam service-accounts create "$SERVICE" --project "$PROJECT" --display-name "gmail-mcp for $ALIAS"
```

The server runs as this account, and it can read this mailbox's four secrets and nothing else.

## 4. Store the secrets

Copy the OAuth client, the refresh token and the verified address from the Keychain straight
into Secret Manager. `security -w` writes each value to the pipe, so it is never shown or saved
to a file. macOS asks whether `security` may read each item: choose **Allow**, not **Always
Allow**. `pipefail` stops the loop if a Keychain read fails, rather than storing an empty secret.

```bash
set -o pipefail; for name in client refresh-token address; do security find-generic-password -s gmail-mcp -a "$ALIAS/$name" -w | gcloud secrets create "$SERVICE-$name" --project "$PROJECT" --replication-policy=automatic --data-file=- || break; done
```

Make the bearer token. The command prints the token, once, and its SHA-256:

```bash
cd /path/to/gmail-mcp && uv run gmail-mcp new-bearer --alias "$ALIAS"
```

Keep the terminal open: the token goes into claude.ai in step 6, and nowhere else. Store the
hash, replacing `<sha256>` with the second line the command printed:

```bash
printf %s '<sha256>' | gcloud secrets create "$SERVICE-bearer-sha256" --project "$PROJECT" --replication-policy=automatic --data-file=-
```

Check that each of the four secrets holds a value. This prints each one's length, not its
contents; a 0 means that secret is empty, so delete it with `gcloud secrets delete` and create it
again:

```bash
for name in client refresh-token address bearer-sha256; do printf '%s: ' "$name"; gcloud secrets versions access latest --secret "$SERVICE-$name" --project "$PROJECT" | wc -c; done
```

Let the service account read the four secrets:

```bash
for name in client refresh-token address bearer-sha256; do gcloud secrets add-iam-policy-binding "$SERVICE-$name" --project "$PROJECT" --member="serviceAccount:$SA" --role=roles/secretmanager.secretAccessor || break; done
```

## 5. Deploy

A Cloud Run URL has the form `https://<service>-<project-number>.<region>.run.app`, so the
server's public host can be set before the first deploy. Cloud Build builds through the
project's Compute Engine default service account, which needs the Cloud Run builder role:

```bash
export NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)') && export HOST="$SERVICE-$NUMBER.$REGION.run.app" && gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$NUMBER-compute@developer.gserviceaccount.com" --role=roles/run.builder
```

```bash
cd /path/to/gmail-mcp && gcloud run deploy "$SERVICE" --source . --project "$PROJECT" --region "$REGION" --service-account "$SA" --no-invoker-iam-check --min-instances 0 --max-instances 2 --set-env-vars "GMAIL_MCP_ALIAS=$ALIAS,GMAIL_MCP_EMAIL=$EMAIL,GMAIL_MCP_PUBLIC_HOST=$HOST,GMAIL_MCP_SECRETS_DIR=/secrets" --set-secrets "/secrets/client/value=$SERVICE-client:latest,/secrets/refresh-token/value=$SERVICE-refresh-token:latest,/secrets/address/value=$SERVICE-address:latest,/secrets/bearer-sha256/value=$SERVICE-bearer-sha256:latest" --quiet
```

`--no-invoker-iam-check` makes the service public, as Google recommends for a public service;
the bearer token is the check. The first deploy creates an Artifact Registry repository named
`cloud-run-source-deploy` for the image.

Check the URL matches `$HOST`, and that the server refuses a request without the token and
answers its health check:

```bash
gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)' && echo "https://$HOST" && curl -s -o /dev/null -w 'no token: %{http_code}\n' -X POST "https://$HOST/mcp" && curl -s -w ' health: %{http_code}\n' "https://$HOST/healthz"
```

Expect the two URLs to match, `no token: 401` and `health: 200`. If the URLs differ, take the
host from the service and set it there:

```bash
export HOST=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)' | sed 's|^https://||') && echo "$HOST" && gcloud run services update "$SERVICE" --project "$PROJECT" --region "$REGION" --update-env-vars "GMAIL_MCP_PUBLIC_HOST=$HOST"
```

## 6. Add the connector in claude.ai

1. In claude.ai, open **Customize** > **Connectors** > **Add** > **Add custom connector**.
2. Name it after the mailbox, for example `Gmail (<alias>)`, and give the URL
   `https://<host>/mcp`.
3. Under the advanced settings, send the bearer token from step 4 as **Authorization:
   Bearer**. Changing it later means removing the connector and adding it again.
4. On the connector's page, under **Tool permissions**, set the seven read tools to **Always
   allow** and `create_draft` to **Needs approval**.
5. If the built-in Gmail connector is connected, block its tools that send: `send_message`,
   `reply` and `forward`. A message this server returns could otherwise steer a chat into
   sending mail through it.

Then clear the terminal, so the token isn't left in its scrollback.

Two cases call tools without asking you: Research mode, and cloud scheduled tasks, which run
unattended. A draft created there still can't send itself, but you won't see it before it's
made.

## Updating the server

Each deploy makes a new revision; the secrets stay as they are. In a new terminal, first run the
`export` block from [Before you start](#before-you-start) again, then take the host from the
deployed service, so a redeploy can't put back a host that step 5 had to correct:

```bash
export HOST=$(gcloud run services describe "$SERVICE" --project "$PROJECT" --region "$REGION" --format='value(status.url)' | sed 's|^https://||') && echo "$HOST"
```

Then deploy:

```bash
cd /path/to/gmail-mcp && gcloud run deploy "$SERVICE" --source . --project "$PROJECT" --region "$REGION" --service-account "$SA" --no-invoker-iam-check --min-instances 0 --max-instances 2 --set-env-vars "GMAIL_MCP_ALIAS=$ALIAS,GMAIL_MCP_EMAIL=$EMAIL,GMAIL_MCP_PUBLIC_HOST=$HOST,GMAIL_MCP_SECRETS_DIR=/secrets" --set-secrets "/secrets/client/value=$SERVICE-client:latest,/secrets/refresh-token/value=$SERVICE-refresh-token:latest,/secrets/address/value=$SERVICE-address:latest,/secrets/bearer-sha256/value=$SERVICE-bearer-sha256:latest" --quiet
```

## Rotating the bearer token

Make a new token with `new-bearer`, then add its hash as a new version and redeploy:

```bash
printf %s '<new-sha256>' | gcloud secrets versions add "$SERVICE-bearer-sha256" --project "$PROJECT" --data-file=-
```

Redeploy as in [Updating the server](#updating-the-server), which starts instances that read
the new hash. Remove the
connector in claude.ai and add it again with the new token. Destroy the old version, since a
disabled version is still billed: list them with
`gcloud secrets versions list "$SERVICE-bearer-sha256" --project "$PROJECT"`, then
`gcloud secrets versions destroy <version> --secret "$SERVICE-bearer-sha256" --project "$PROJECT"`.

## The refresh token is shared

The local server and the remote one use the same refresh token. `gmail-mcp login --relink` or
`logout` revokes it at Google, which stops both. After a relink, copy the new token into a new
secret version, then redeploy as in [Updating the server](#updating-the-server):

```bash
set -o pipefail; security find-generic-password -s gmail-mcp -a "$ALIAS/refresh-token" -w | gcloud secrets versions add "$SERVICE-refresh-token" --project "$PROJECT" --data-file=-
```

## Removing remote access

Remove the connector in claude.ai. Then, with the `export` block from
[Before you start](#before-you-start) run again, delete the service, its secrets, its service
account and the build role step 5 granted:

```bash
gcloud run services delete "$SERVICE" --project "$PROJECT" --region "$REGION" --quiet && for name in client refresh-token address bearer-sha256; do gcloud secrets delete "$SERVICE-$name" --project "$PROJECT" --quiet; done && gcloud iam service-accounts delete "$SA" --project "$PROJECT" --quiet && export NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)') && gcloud projects remove-iam-policy-binding "$PROJECT" --member="serviceAccount:$NUMBER-compute@developer.gserviceaccount.com" --role=roles/run.builder
```

This leaves the project, which also holds the mailbox's OAuth client, and the image in Artifact
Registry. Delete the image from the console's Artifact Registry page if you won't deploy again.
Local access is unaffected.
