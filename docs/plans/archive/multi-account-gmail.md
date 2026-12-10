# Plan: multi-account Gmail access for Claude   (drafted 2026-12-09)

**Status:** done (2026-12-10)

## Goal

Claude can read and draft in more than one Gmail or Google Workspace mailbox in the same
session, with each mailbox labelled by alias, and no third-party hosted service holds access
to the mail.

## Background

- The built-in claude.ai Gmail connector holds one Google account per Claude account. It is
  connected to the Workspace mailbox below.
- Users report native multi-account support in the Claude Duet preview and the mobile app, but
  only in some countries. Assume it isn't available; Stage 0 checks first. If it works, this
  plan is redundant.
- The feature request is anthropics/claude-code#27302 (open, no Anthropic reply as of
  2026-12-09). The workarounds below come from that thread and are unverified.

## Mailboxes

Addresses, aliases and the organisation's name are kept out of the repo. Mailboxes by type:

| Mailbox | Type |
|---|---|
| Workspace | Google Workspace, in an organisation the owner administers |
| Gmail | Consumer Gmail |

The candidate choice and the OAuth setup both depend on which mailboxes are consumer Gmail and
which are Workspace, and in which organisation. Add a row here before linking any further
mailbox.

## Candidates

1. `gx-55/multi-gmail-mcp` on GitHub. Local stdio MCP server, one server for all accounts,
   tokens in a local file. Two users in the thread report it working. A package of the same
   name on npm (v1.0.4 reported) is presumably the same project: confirm that before
   installing anything.
2. `rayhu/surfski` on GitHub. MIT, self-hosted remote MCP server, added to Claude once as a
   custom connector, mailboxes under aliases. Posted by its author; no independent reports.
3. A minimal server of our own on the Gmail REST API, if neither of the above passes review.

Whichever is chosen must expose no tool that sends, deletes or labels mail, or be forked to
remove them (see "Scopes and the no-send guarantee").

Not candidates: hosted services (Fezola, ProxyLoom and similar). They would hold OAuth access
to the mail.

## Known dead ends (do not retry)

- Adding Google's own Gmail MCP endpoint (`gmailmcp.googleapis.com/mcp/v1`) a second time
  with a trailing `?` or other URL variant. Google rejects altered URLs and claude.ai rejects
  duplicates.
- Forwarding other mailboxes into the Workspace one. Reading works, but the built-in
  connector has no `from` field, so replies go out from the Workspace address.

## Constraints

- No third-party code runs against the mail until it has been read and the owner has approved
  it. Pin whatever is approved to a commit or exact version, installed from a lockfile with an
  integrity hash; never run it through `npx` or another unpinned fetch.
- Least privilege: `gmail.readonly` and `gmail.compose` only. No other scope without the
  owner's say-so.
- OAuth clients live in new, dedicated Google Cloud projects, one per mailbox. Do not reuse
  the owner's existing projects. Projects for Workspace mailboxes sit under the owner's
  organisation; a consumer mailbox's project is created by that account and sits outside it
  (the owner's exception, 2026-12-09).
- Tokens and client secrets stay out of the repo and out of any synced folder, iCloud's
  Desktop and Documents sync included. Document where they live and how to revoke them.
- The owner does every Google sign-in, consent screen and Cloud console step. Write exact
  instructions and stop.
- Follow this repo's `CLAUDE.md` and working agreement.

## Scopes and the no-send guarantee

Google describes `gmail.compose` as "Manage drafts and send emails", and no Gmail scope allows
drafts without sending. Both `gmail.readonly` and `gmail.compose` are restricted scopes. So the
scope cannot stop a send: the server must expose no send tool, and a Claude Code deny rule
backs that up. Deleting and labelling need `gmail.modify` or wider, so the scope should refuse
those; the acceptance tests check it.

## Per-mailbox permissions

Claude Code permission rules match MCP tools by name only. A settings file skips any `mcp__`
rule with an argument specifier, and an allow rule with one matches nothing. A server that
takes the account as a tool argument therefore can't get per-mailbox rules. Two ways round it:

- One server instance per mailbox, each registered under its own name, so each mailbox has its
  own tool names.
- A PreToolUse hook that reads `tool_input` and allows, asks or denies per account. A hook
  that times out doesn't block the call, so it must fail closed.

Stage 0 picks one.

## OAuth setup

| Setup | Accounts it serves | Token expiry | Drawbacks |
|---|---|---|---|
| Internal user type | Members of the project's Workspace organisation only; others get an `org_internal` error | The 7-day rule covers External apps in Testing, not this | Can't serve consumer Gmail or another organisation |
| External, Testing | Listed test users | Refresh tokens expire after 7 days. The likely cause of the weekly re-linking reported in the thread | Unusable for daily work |
| External, in production, unverified | Any account | Google's docs state the 7-day rule only for Testing and don't say production tokens escape it | Unverified-app warning; 100 users over the project's lifetime, never reset |
| Personal user type | Only the account that created the app | No 7-day expiry | One account per project; the choice can't be changed later |

Proposed:

- Workspace mailboxes in the owner's organisation: an Internal client in a new project under
  that organisation.
- A consumer Gmail mailbox: a Personal-type app in a new project created by that account. Such
  a project sits outside the owner's organisation, so this needs the owner's explicit
  exception to the project constraint above.
- A mailbox in another Workspace organisation: that organisation's admin controls may block an
  app that asks for restricted scopes. Check before linking.

## Risks

- **Prompt injection.** Every message Claude reads is text someone else wrote. With several
  mailboxes and draft tools in one session, a message can steer Claude into copying one
  mailbox's content into a draft in another. "Ask on drafts" is the guard only if each draft is
  read before it is approved.
- **Supply chain.** An npm package need not match its GitHub source, and install scripts run
  on install.

---

## Stage 0 — check and review, no installs   [done]
- [x] The owner fills in the mailbox table.
- [x] Ask the owner whether "Add another account" appears for Gmail in the Claude mobile app.
      If it does, test it against the acceptance criteria that apply: a search in each mailbox,
      and a draft in the second mailbox with the correct From address, in the surfaces the
      owner uses. If it passes, write up how to use it and close the plan.
      2026-12-09: no such option. The connector's page shows only its URL,
      `gmailmcp.googleapis.com/mcp/v1`, added in March 2026: the built-in connector is
      Google's own Gmail MCP endpoint, one account per Claude account.
- [x] Read the source of candidates 1 and 2. For each, report:
  - what it does with tokens, and where and how it stores them;
  - which scopes it requests;
  - any network calls other than to Google;
  - whether it exposes send, delete or label tools;
  - whether the account is a tool argument or a server instance;
  - dependency count, install scripts, and anything odd in either;
  - for the npm package, a diff of the published tarball against the GitHub commit, and
    whether it has a provenance attestation;
  - maintenance activity;
  - licence, read from the project's own LICENSE file.
- [x] Recommend one, or building our own, with reasons. See "Stage 0 findings".
- [x] Answer the open questions below, each with a recommendation.
- Acceptance: the owner has chosen a candidate, a deployment model, a per-mailbox permission
  mechanism and an OAuth setup for each mailbox.

Stop for the owner's decision.

## Stage 0 findings (2026-12-09)

Both candidates were read at a fixed commit; nothing from either was installed or run.

**Candidate 1, `gx-55/multi-gmail-mcp`** (commit `7c28cb2`; npm 1.0.4). Not suitable.
- Scopes are hard-coded to `gmail.readonly`, `gmail.send`, `gmail.modify` and `gmail.labels`
  (`src/auth.js:11-16`).
- 19 tools with no way to switch any off, including `send_email`, `reply_to_email` and five
  that modify messages.
- `complete_auth` stores tokens under whatever address the caller typed, without checking
  which account signed in (`src/server.js:384-385`; open as its issue #6).
- Refresh tokens sit in plaintext SQLite in the home directory; npm 1.0.4 doesn't restrict
  the file's mode.
- The npm package is the same project but has no provenance, ships no lockfile and bundles a
  self-updater. The repo has had no maintainer activity since 2026-08-13.
- A fork would replace most of the roughly 600 lines that matter, so it costs about what our
  own server costs.

**Candidate 2, `rayhu/surfski`** (tag v0.1.1, commit `469ecd0`). Sound design, wrong shape.
- Scopes are exactly `gmail.readonly` and `gmail.compose` (`src/surfski/linking.py:20-23`).
  Send, triage and calendar tools exist behind flags that are off by default.
- Refresh tokens are encrypted at rest; every tool call checks the caller against an
  allowlist; no telemetry.
- Two default tools act on mail or the outside world and can't be switched off:
  `delete_draft` and `unsubscribe` (a POST to a URL from the message's headers).
- Most read results don't name the mailbox.
- It is remote only: a public HTTPS host, Docker, and one External OAuth app for all
  mailboxes, so the unverified-app route rather than Personal apps.
- Python, 99 locked packages.

**Recommendation: build our own (candidate 3).**
- A local stdio server in Python, with a fixed tool set: list accounts, search, read a thread
  or message, list labels, create a draft, list and read drafts. No send, delete, modify or
  link tools exist in the code.
- One server instance per mailbox, each registered under its own name. Claude Code
  permission rules then work by tool name, every result names its mailbox by construction,
  and no hook is needed.
- Each mailbox gets its own Personal-type OAuth app in a project created by that account:
  no verification, no user cap, no 7-day expiry, no warning screen. The Gmail mailbox's
  project sits outside the owner's organisation; that needs the owner's exception to the
  project constraint.
- Sign-in runs from a CLI command the owner starts, never as an MCP tool, and checks that
  the account that signed in is the expected one before storing its token.
- Refresh tokens in the macOS Keychain, not a file.
- surfski stays the reference design if Stage 2 goes ahead.

**Open questions, answered**
- Surfaces: Claude Code (CLI and the desktop app's Code tab). The Chat tab can register the
  same server; it has no tool that breaks an invariant, so only the ask-on-drafts rule is lost
  there.
- Local or remote: local. Remote waits for Stage 2.
- Token lifetime: Personal-type apps don't get the 7-day expiry. The 8-day acceptance check
  confirms it.
- Other organisations: none; the owner administers the Workspace organisation.

## Stage 1 — build and set up locally   [done]
- [x] Check which Python is the newest in bugfix support, and read the licence of each
      dependency from its own metadata before adding it: the MCP Python SDK, Google's auth and
      API client libraries, and whatever reaches the Keychain.
      2026-12-09: Python 3.15 (bugfix; 3.14 also bugfix, 3.13 security-only, per
      devguide.python.org). Runtime: `mcp` 2.3.0 (MIT, repo LICENSE), `httpx2` 2.18.1
      (BSD-3-Clause, repo LICENSE), `keyring` 25.7.0 (MIT, pyproject). Dev: `pytest` 9.2.0 and
      `ruff` 0.17.6 (both MIT, PyPI metadata). Google's client libraries are not used.
- [x] Write the Google Cloud steps for the owner: one project per mailbox, Gmail API enabled,
      Personal user type, a desktop OAuth client, the scopes above. In `docs/setup.md`.
- [x] Build the server: the fixed read and draft tools, one instance per mailbox configured with
      its alias and expected address, a CLI sign-in that refuses an account other than the
      expected one, refresh tokens in the macOS Keychain, tests. Dependencies pinned in a
      lockfile with hashes.
- [x] Register one instance per mailbox in Claude Code, each under its own server name.
      2026-12-09: as `gmail-<alias>`, running the repo's `.venv` script; moved from user scope
      to local scope in the sandboxed mail folder (ADR 0002).
- [x] Link each mailbox in the table. The owner does the sign-ins.
      2026-12-09: both linked; `status` reaches each mailbox. The Workspace sign-in needed
      no Admin console change.
- [x] Permissions per instance: allow reads, ask on drafts. Check each rule against the exact
      tool name of every server.
      2026-12-09: rules in the mail folder's settings. A headless session there listed
      exactly the 16 `mcp__gmail-<alias>__…` tools the rules name. The rules take effect once
      the owner accepts the folder's trust dialog. Still to check: the tool list in the
      desktop app, which loads servers the CLI doesn't.
- [x] Write the README.
      2026-12-09: what it does, its tools, the safety model, setup and development.
- [x] Verify against the acceptance criteria below. The 8-day search is deferred; see
      Deviations.
      2026-12-09: with each mailbox's stored token, `messages.modify`, `batchModify`,
      `trash`, `delete` and `batchDelete` on a made-up id all returned 403
      `ACCESS_TOKEN_SCOPE_INSUFFICIENT`, while a GET on the same id returned 404 and
      `labels.list` 200. The README now covers where tokens live, adding and removing a
      mailbox, revoking access and updating the pins. Still to do from the mail folder:
      `list_accounts`, a search and a draft in each mailbox, and the search on or after
      2026-12-17.
      2026-12-09, interactive session in the mail folder: `list_accounts` named each alias;
      a search in each mailbox returned results naming it; a draft created in the second
      mailbox showed its own address as From. The tool list failed: six plugin servers'
      sign-in tools were visible. The folder now turns off the three synced plugins, after
      which `claude mcp list` there shows only the two gmail servers. A new session then
      listed only the 16 gmail MCP tools, but also the built-in `Artifact`, `ArtifactData`,
      `ArtifactComments` and `DesignSync`, which publish to claude.ai; the folder now denies
      them. The next session listed only the 16 gmail MCP tools (pass), and named
      `SendMessage`, `SendToProject`, `SendToProjectContext` and `RemoteTrigger` among tools
      that could send data out; the folder now denies them too. The third session passed:
      only the 16 gmail MCP tools, and no messaging or publishing tools. It named `Agent`,
      whose `remote` option, by the tool's own description, runs a subagent in a cloud
      environment, so the folder now denies `Agent` and `Workflow` as well. Left open: the
      search on or after 2026-12-17.
- Acceptance:
  - Each mailbox in the table is reachable through its own server, and its `list_accounts`
    names it by alias.
  - A search for a known recent message succeeds in each mailbox, and the result names the
    mailbox it came from.
  - A draft created for the second mailbox appears in that mailbox's Drafts with the correct
    From address.
  - No server exposes a tool that sends, deletes or labels mail, and a direct API call with a
    stored token to delete or label is refused by scope.
  - A search still succeeds in each mailbox 8 days after it was linked.
  - The README covers where tokens live, how to add or remove a mailbox, how to revoke access
    and how to update the pinned dependencies.

Stop for the owner's review.

## Stage 2 — remote access   [done]

Make the same mailboxes reachable from claude.ai cloud chats, the mobile app and cloud
scheduled tasks, which cannot see a local stdio server.

- [x] 2a. Decide hosting, endpoint authentication and cost, and record them in an ADR.
      2026-12-09: Cloud Run, one service per mailbox in its own Personal-mode project, a
      bearer token per mailbox; about $0.12 a month, budget alert at $2. ADR 0003
      (`docs/design/0003-remote-access-on-cloud-run.md`).
- [x] 2b. Code: `remote.py` with an HTTP app and the bearer check, a read-only
      `SecretFileBackend` in `store.py`, `serve-http` and `new-bearer` CLI commands, uvicorn
      and starlette pinned, a Dockerfile with base images pinned by digest, tests.
      2026-12-10: done. `serve-http` takes its settings from `GMAIL_MCP_*` variables as well
      as flags, so Cloud Run needs no container args, and reads the bearer hash from the
      environment or `<secrets-dir>/bearer-sha256/value`. Run locally against the Gmail
      mailbox: no token 401, wrong token 401, wrong Host 421, right token answered naming the
      mailbox. The image build is untested here (no container runtime running); Cloud Build
      builds it at the first deploy.
- [x] 2c. The owner's steps in `docs/remote.md`: link billing and enable the APIs in each
      mailbox's project (this confirms Personal-mode projects can run them, or switches to the
      fallback hosting project), the budget alert, secrets piped from the Keychain, deploy,
      the claude.ai connector and its tool permissions, rotation and removal.
      2026-12-10: written; `gcloud` flags checked against Google's reference pages, not run.
      Later the same day the manual `gcloud` steps became a shell script, and after the
      owner's first two deploys a Python command, `gmail-mcp remote` (`deploy`, `rotate`,
      `refresh-token`, `remove`), which the owner runs; `deploy` keeps what exists, so it also
      updates. The guide keeps the prerequisites and the claude.ai connector steps.
- [x] 2d. Docs: a Remote access section in the README, a CHANGELOG line, the `serve-http`
      command in `CLAUDE.md`, ADR 0002 scoped to local use.
      2026-12-10: done; the sign-in invariant in `CLAUDE.md` now names `gcloud` steps too.
- [x] 2e. The owner deploys each mailbox with `gmail-mcp remote deploy` as `docs/remote.md`
      says, then the acceptance check below from a claude.ai cloud chat, and one read from a
      cloud scheduled task. 2026-12-10: both mailboxes deployed once with the shell script;
      both need a redeploy for `/health` and the second URL, and the second a `rotate`.
      2026-12-10, later: the owner reports this step complete. Checked from a desktop
      session through the two claude.ai connectors: each one's `list_accounts` named its own
      alias, and each listed only the eight read and draft tools. The search, the draft and
      the scheduled-task read are the owner's report.
- Acceptance: the Stage 1 criteria hold from a claude.ai cloud chat.

---

## Open questions for Stage 0

- **Surfaces.** Claude Code only (the CLI and the desktop app's Code tab), or the desktop app's
  Chat tab as well? Claude Code's permission rules and hooks govern Claude Code sessions. An
  MCP server set up for the Chat tab in `claude_desktop_config.json` appears to get only
  per-call approval; the docs imply this without stating it. If Chat is in scope, the server
  itself has to enforce the invariants.
- **Local or remote.** Local is simpler and keeps tokens on the owner's machine, but works only
  while it is on, and only in Claude Code and the desktop app. Surfski is remote by design, so
  the answer bears on the candidate choice.
- **Token lifetime.** Confirm whether an unverified External app in production escapes the
  7-day expiry, if any mailbox ends up on one.
- **Other organisations.** Which Workspace organisations besides the owner's are involved, and
  do their admins allow the app?

## Out of scope

- Calendar and Drive for the second account.
- Sending mail.
- Any change to the existing claude.ai Gmail connector.

## References

- https://github.com/anthropics/claude-code/issues/27302
- https://github.com/anthropics/claude-code/issues/100407
- https://github.com/gx-55/multi-gmail-mcp
- https://github.com/rayhu/surfski
- Gmail API scopes: https://developers.google.com/workspace/gmail/api/auth/scopes
- Refresh token expiry: https://developers.google.com/identity/protocols/oauth2
- App audience (user type, publishing status, Personal apps):
  https://support.google.com/cloud/answer/15549945
- Unverified apps: https://support.google.com/cloud/answer/7454865
- Claude Code permissions: https://code.claude.com/docs/en/permissions
- Claude Code hooks: https://code.claude.com/docs/en/hooks

---

## Deviations
- 2026-12-09, Stage 1 — Definition of Done commands, on `e7997e7`: `uv sync --locked` ok;
  `uv run pytest` 68 passed; `uv run ruff check .` ok; `uv run ruff format --check .` ok.
- 2026-12-09, Stage 1 — after the re-review fixes, on the commit that holds this line:
  `uv sync --locked` ok; `uv run pytest` 70 passed; `uv run ruff check .` ok;
  `uv run ruff format --check .` ok.
- 2026-12-09, Stage 1 — docs-only commits since: no code changed, so the record above
  stands; the third review cited it.
- 2026-12-09, Stage 1 — closed before the acceptance check "a search still succeeds in each
  mailbox 8 days after it was linked", at the owner's request. It only confirms that
  Personal-mode tokens don't expire after 7 days, and nothing else depends on it. Moved to the
  backlog for a search in each mailbox on or after 2026-12-17; a failure there is a fix to the
  Google Cloud setup or sign-in, not a reopened stage.
- 2026-12-10, Stage 2 — Definition of Done commands on the uncommitted Stage 2 tree on
  `f5a072b`, after the review fixes: `uv sync --locked` ok; `uv run pytest` 86 passed;
  `uv run ruff check .` ok; `uv run ruff format --check .` ok. Review (Sonnet) found no
  Critical; its four Warnings and four of its Suggestions are fixed. Not fixed: an empty
  `GMAIL_MCP_EMAIL` counting as set, a raw traceback for an unreadable secret file, tests for
  a lower-case scheme and a mismatched `Origin`.
- 2026-12-10, Stage 2 — The owner's first real deploys, with the shell script, found:
  `gcloud` acts as the active account, which may not own the mailbox's project (now always
  `--account` the mailbox's address); `/healthz` gets 404 from Cloud Run's front end, which
  reserves some paths ending in z (route now `/health`); `status.url` isn't the predictable
  URL gcloud prints, so the script switched hosts and made a second revision (the server now
  answers several hosts); the check hung without a timeout; and an interrupted run lost the
  new bearer token, printed only at the end (now printed when made).
- 2026-12-10, Stage 2 — `gmail-mcp remote` on the uncommitted tree on `1091bff`:
  `uv sync --locked` ok; `uv run pytest` 106 passed (17 in `tests/test_cloudrun.py` against a
  fake `gcloud` and `security`); `uv run ruff check .` ok; `uv run ruff format --check .` ok.
  Not yet run against Google.
- 2026-12-10, Stage 2 — Review of `3ae723b` (Sonnet): no Critical. Fixed its seven Warnings:
  `rotate` shows the token before storing its hash, works before a first deploy, and checks
  the new token is accepted (deploy too); `remove` skips what's gone, keeps the project-wide
  build permission and matches budgets by project; the guide's check time is corrected;
  Keychain values are checked before storing. Also: aliases over 20 characters refused, bad
  `gcloud` JSON reported, `remote` refuses to run without a terminal. Not taken: its claim
  that `--filter-projects` needs the project number (Google's reference page gives the ID,
  and the owner's deploy created a budget with it). On the uncommitted tree on `3ae723b`:
  `uv sync --locked` ok; `uv run pytest` 115 passed; `uv run ruff check .` ok;
  `uv run ruff format --check .` ok.
- 2026-12-10, Stage 2 — Re-review of the fixes (Sonnet), committed as `46ee771`: no Critical,
  the seven fixes hold. Its two new Warnings are fixed on the uncommitted tree on `46ee771`,
  checked against the findings here rather than by a third review: existence checks now list
  (a failed lookup is an error, not "missing"; `remove` reads everything before deleting),
  and `check_token` accepts only a 4xx other than 401, 403, 404 and 421, retrying 5xx. Its
  suggestions too: `rotate` before a deploy enables Secret Manager before showing a token and
  keeps only the newest hash; stored values are checked on redeploy; `remove` doesn't fail
  on a project without billing. `uv sync --locked` ok; `uv run pytest` 132 passed;
  `uv run ruff check .` ok; `uv run ruff format --check .` ok.
- 2026-12-10, Stage 2e — The first claude.ai test of the connectors: a chat called
  `create_draft` before loading its schema and passed `to` as a single string, which failed
  validation; the retry with a list worked. `create_draft` now takes one address or a list for
  `to`, `cc` and `bcc`; a string is one entry, never split. The same test found that a chat in
  auto mode creates drafts without asking, even with `create_draft` set to Needs approval;
  manual mode asks. On the uncommitted tree on `3f52095`: `uv sync --locked` ok;
  `uv run pytest` 138 passed; `uv run ruff check .` ok; `uv run ruff format --check .` ok.
- 2026-12-10 — Docs fixes ahead of publication, on `17579a0`: the README's token storage and
  draft-approval wording, and `CLAUDE.md`'s architecture link. No code changed.
  `uv sync --locked` ok; `uv run pytest` 138 passed; `uv run ruff check .` ok;
  `uv run ruff format --check .` ok.
- 2026-12-10 — CI added outside the plan's stages: `.github/workflows/ci.yml` runs the
  Definition of Done commands on pull requests and pushes to `main`, with `actions/checkout`
  v7.0.1 and `astral-sh/setup-uv` v10.4.2 (both MIT, from each repo's LICENSE) pinned by
  commit, uv's archive by SHA-256 and the runner as `ubuntu-24.04`. On the tree of `0b87c08`:
  `uv sync --locked` ok; `uv run pytest` 138 passed; `uv run ruff check .` ok;
  `uv run ruff format --check .` ok.
  The workflow itself is unrun until pushed.
- 2026-12-10 — Two fixes from a read of the whole source, outside the plan's stages: an HTML
  body is read when its `head` is never closed (it came back empty), and the sign-in listener
  answers the redirect while another connection idles. On `200e2d3`: `uv sync --locked` ok;
  `uv run pytest` 142 passed; `uv run ruff check .` ok; `uv run ruff format --check .` ok.
- 2026-12-10 — The same read's smaller findings, fixed: CLI commands end a failure with one
  line; a comma in one address entry gets a message saying what to do; a thread's bodies share
  100,000 characters, newest first; listings fetch their entries eight at a time; an unexpected
  error is logged without its message; `rotate` treats a service with no URL as not deployed;
  CI builds the image. On `a8c86f2`: `uv sync --locked` ok; `uv run pytest` 155 passed;
  `uv run ruff check .` ok; `uv run ruff format --check .` ok. The image job is unrun until
  pushed: no Docker daemon was running locally.
- 2026-12-10 — Plan closed with one acceptance criterion unmet: a search in each mailbox 8
  days after linking can't run before 2026-12-17. It stays in the backlog as its own item, as
  it did when Stage 1 closed.

## Decisions
- 2026-12-10 — Cloud Run setup as a Python command, `gmail-mcp remote`, rather than a shell
  script — because its steps carry state and parsing (JSON from gcloud, secrets on stdin),
  and in Python they are tested in the repo against a fake runner, with ruff, where the
  shell version was tested only by hand. It reads the Keychain through `security`, so macOS
  still asks the owner for each item.
- 2026-12-09 — Remote access on Google Cloud Run, one service per mailbox in that mailbox's
  own Personal-mode project, each with its own service account; secrets in Secret Manager
  mounted as files; claude.ai authenticated by a long random bearer token per mailbox, of
  which the server stores only the hash — because Google tokens then stay out of every chat's
  reach, the load sits inside Cloud Run's free tier, and claude.ai sends a static header on
  every plan. Google's docs don't say whether a Personal-mode project can link billing; if
  one can't, both services move to one new hosting project with a service account per
  service. Recorded as ADR 0003 (`docs/design/0003-remote-access-on-cloud-run.md`).
- 2026-12-09 — OAuth and Gmail calls written against Google's REST endpoints with `httpx2`
  rather than Google's client libraries — because `httpx2` already comes with `mcp`, and
  `google-auth-oauthlib` would add `requests`, `requests-oauthlib` and `oauthlib` for one
  loopback flow and a token refresh.
- 2026-12-09 — Read mail only in a dedicated folder: servers at local scope there, Bash
  sandboxed without network, Google's hosts refused, outward tools denied, default permission
  mode — because the Keychain entries are readable by any script on the same Python. Recorded
  as ADR 0002 (`docs/design/0002-read-mail-in-a-sandboxed-folder.md`).
- 2026-12-09 — Build backend pinned to `uv_build==0.13.13` (MIT OR Apache-2.0); build
  requirements sit outside `uv.lock`.
- 2026-12-09 — `login` revokes a stored token before signing in again, and only with
  `--relink`; the verified address is stored beside the token and `serve` refuses any other.
- 2026-12-09 — Build our own server rather than adopt `multi-gmail-mcp` or surfski — because
  the first needs most of its code replaced and the second is remote only, with tools that
  can't be switched off; see "Stage 0 findings".
- 2026-12-09 — Local stdio server in Python, one instance per mailbox, each with its own
  Personal-type OAuth app; refresh tokens in the macOS Keychain — because per-instance tool
  names make plain permission rules work, and Personal apps avoid verification, the user cap
  and the 7-day expiry. Recorded as ADR 0001
  (`docs/design/0001-own-server-one-instance-per-mailbox.md`).
- 2026-12-09 — Claude Code only (CLI and the desktop app's Code tab); local only until Stage 2.
- 2026-12-09 — The Gmail mailbox's project is created by that account, outside the owner's
  organisation: the owner's exception to the project constraint.

## Corrections
