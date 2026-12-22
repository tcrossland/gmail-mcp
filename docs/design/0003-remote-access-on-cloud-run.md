# ADR 0003 — Remote access on Cloud Run, with a bearer token per mailbox

**Status:** accepted   **Date:** 2026-12-09
**Amended by:** [ADR 0005](0005-mail-changing-tools-opt-in-per-mailbox.md), for a mailbox
that opts in to more tools and a third scope, and
[ADR 0006](0006-sending-mail-opt-in-per-mailbox.md), for one that opts in to sending, where
whoever holds the bearer token can send mail.

## Context

ADR 0001 runs one local stdio server per mailbox, so the mail tools exist only in Claude Code
on the owner's Mac. The owner also wants them in claude.ai cloud chats, the mobile app and
cloud scheduled tasks. Those reach a custom connector from Anthropic's cloud, over public
HTTPS on port 443, from 160.79.104.0/21 and 153.61.208.0/20. A remote server has to be
reachable from there whether or not the Mac is on.

What shapes the choice:

- claude.ai can send a static header on every request to a custom connector, on every plan.
  Changing the header means removing the connector and adding it again.
- ADR 0002 exists because a chat that reads mail could read the Google tokens from its own
  shell. A remote server keeps the tokens where no chat runs.
- claude.ai has no sandbox, no network allowlist and no deny rules of the kind ADR 0002 uses.
  Its only control over a connector's tools is a per-tool setting: allowed, needs approval or
  blocked.
- Each mailbox already has its own Google Cloud project, created through Personal-mode OAuth
  onboarding (ADR 0001).

**Can a Personal-mode project run Cloud Run and Secret Manager?** Google's docs don't settle
it. The Auth Platform help pages (https://support.google.com/cloud/answer/15549945 and
https://support.google.com/cloud/answer/15544987, read 2026-12-09) describe Personal mode as
the OAuth user type of an ordinary Cloud project: the onboarding page creates or selects a
project, other accounts can be Owners or Editors on it, and the setting governs only which
account may authorise its OAuth clients. Neither page mentions billing or other APIs, and
nothing in them restricts either.

**Cost.** Read from Google's pricing pages on 2026-12-09, in USD as the pages state it. A
budget alert in another currency uses the billing account's own prices.

| Item | Price and free tier | Source |
|---|---|---|
| Cloud Run, request-based billing (Tier 1 region) | $0.000024 per vCPU-second and $0.0000025 per GiB-second while a request is handled, $0.40 per million requests. Free each month per billing account: 180,000 vCPU-seconds, 360,000 GiB-seconds, 2 million requests. Instances that aren't minimum instances cost nothing when idle. | https://cloud.google.com/run/pricing |
| Secret Manager | $0.06 per active secret version per location per month (an automatic replication policy counts as one location); $0.03 per 10,000 access operations. Free each month per billing account: 6 active versions, 10,000 access operations. Destroyed versions and management operations are free. | https://cloud.google.com/secret-manager/pricing |
| Artifact Registry storage | $0.10 per GiB-month above 0.5 GiB free per billing account. Pulls within one region are free. | https://cloud.google.com/artifact-registry/pricing |
| Internet egress, Premium tier | First GiB a month free per billing account, then $0.12 per GiB. | https://cloud.google.com/vpc/network-pricing |

For two services at minimum instances 0, four secrets each and a few hundred requests a day
(about 18,000 requests a month in all):

- Cloud Run: at 1 vCPU, 512 MiB and up to 2 seconds a request, about 36,000 vCPU-seconds and
  18,000 GiB-seconds a month, well inside the free tier: $0.
- Secret Manager: 8 active versions, 6 of them free: $0.12. Cloud Run fetches a mounted
  secret from Secret Manager each time the file is read
  (https://cloud.google.com/run/docs/configuring/services/secrets). The server reads its four
  files once, at start-up, so access operations stay in the free tier.
- Artifact Registry: one image per project. With a cleanup policy that keeps the last few
  images, it stays near the free 0.5 GiB; each GiB over costs $0.10.
- Egress: text results of a few tens of KB each come to about half a GiB a month, inside the
  free GiB.

Total: about $0.12 a month, while image storage and egress stay inside their free allowances.

## Decision

- Host each mailbox's server on Google Cloud Run, one service per mailbox, in the mailbox's
  own Personal-mode project from ADR 0001. The owner's first step in the remote setup links
  billing and enables the Cloud Run and Secret Manager APIs there, which confirms what the
  docs leave open. If a Personal-mode project refuses either, fall back to one new hosting
  project under the owner's organisation.
- Each service runs as its own service account, which holds Secret Manager Secret Accessor on
  that mailbox's four secrets and nothing else. In the fallback hosting project, the same rule
  keeps each service out of the other's secrets.
- Four secrets per mailbox in Secret Manager, mounted into the service as files: the Google
  refresh token, the OAuth client, the verified address and the SHA-256 of the bearer token.
  The service reads them through a read-only backend and can't write them.
- Authenticate claude.ai with a long random bearer token per mailbox, which the owner adds as
  an `Authorization` header when adding the connector. The server stores only the token's
  hash and compares hashes in constant time. A new token means a new secret version and
  re-adding the connector.
- Serve MCP over Streamable HTTP, stateless, with the allowed hosts set to the service's
  public host.
- The service is public: the Cloud Run Invoker IAM check is turned off, which Google's docs
  recommend over granting `allUsers` and which works under a domain-restricted-sharing
  organisation policy (https://cloud.google.com/run/docs/authenticating/public). Minimum
  instances 0, request-based billing.
- Container images are built from a Dockerfile with base images pinned by digest.
- A budget on the billing account of $2 a month, alerting at 50% and 100% of actual spend and
  at 100% of forecast spend. Expected spend is under $0.50, so $2 flags anything unusual
  within days: one service left at one minimum instance costs about $10 a month at idle rates
  before the free tier, and a stolen bearer token used in bulk shows up as requests and
  egress. A budget alerts; it doesn't stop spending.
- In claude.ai the owner sets this server's `create_draft` to needs approval in each mailbox,
  and blocks the built-in Gmail connector's send, forward and reply tools.
- The invariants hold unchanged: the same eight tools, the same two scopes, every result names
  its mailbox, and the owner does every Google sign-in, console and `gcloud` step.

## Consequences

- The tools work from claude.ai cloud chats, the mobile app and cloud scheduled tasks, with
  the Mac off.
- Google tokens stay in Secret Manager and the service's memory. No chat has a shell that can
  read them, which closes the path ADR 0002 guards against for remote use.
- The public endpoint's only guard is the bearer token. Anyone who holds it can read the
  mailbox and create drafts in it, but can't send: the server has no send tool, and the token
  never leaves the service.
- Anthropic holds each bearer token, as connector configuration. That is an exception to the
  plan's goal that no third-party hosted service holds access to the mail, limited to claude.ai
  use: Anthropic can call the read and draft tools, not the Google API.
- claude.ai has none of ADR 0002's controls. A message can steer a chat into leaking mail
  through web search or fetch, an artifact, or another connector, including the built-in Gmail
  connector's send tool on the Workspace mailbox. Blocking that connector's send, forward and
  reply tools, and approving each draft, are the controls left; the owner sets them in
  claude.ai, where nothing in this repo checks them.
- A chat in auto mode, Research mode and cloud scheduled tasks call tools without per-call
  approval, even for a tool set to needs approval, so in those a draft is created without the
  owner seeing it first. A draft still can't send itself. (Auto mode observed 2026-12-10.)
- Rotating a bearer token means a new secret version, a new revision and re-adding the
  connector in claude.ai. Old secret versions are destroyed rather than disabled, since
  disabled versions are still billed.
- The server gains an HTTP mode, a read-only secret-file backend and two dependencies for
  serving HTTP, and the repo gains a Dockerfile. Local use under ADR 0002 is unchanged.
- The owner now runs cloud infrastructure: two services, a billing account and a budget, at
  well under $1 a month.

## Alternatives considered

- This Mac behind a tunnel such as Tailscale Funnel — rejected because the tools would work
  only while the Mac is on and awake, which defeats scheduled tasks, and a public endpoint on
  the Mac sits beside the Keychain entries ADR 0002 already finds too easy to read. It costs
  nothing in money.
- A rented VPS — rejected because the owner would patch and secure a whole machine, with the
  tokens on its disk, for a service that handles a few hundred requests a day. It costs a few
  dollars a month or more, where Cloud Run at this load sits inside the free tier.
- OAuth with Google sign-in in front of the endpoint instead of a bearer token — rejected for
  now. claude.ai supports OAuth for custom connectors as well as a static header
  (https://claude.com/docs/connectors/building/authentication, read 2026-12-09), and OAuth
  would tie access to the owner's Google account rather than a long-lived secret. It needs an
  authorisation server in the service and another OAuth client per project, all to guard a
  single user's endpoint. Revisit it if the bearer token's exposure becomes the larger risk.
- One new hosting project for both services from the start — kept as the fallback. It would
  put both mailboxes' secrets in one project, held apart only by IAM, where separate projects
  keep them apart by default.
- Restricting ingress to Anthropic's published ranges — not done. Cloud Run has no source-IP
  filter of its own; it would need an external load balancer and Cloud Armor in front of each
  service, not costed here.
