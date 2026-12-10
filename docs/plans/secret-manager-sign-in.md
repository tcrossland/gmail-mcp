# Plan: sign in straight to Secret Manager   (approved 2026-12-10)

**Status:** in progress — all four stages done, not yet archived

## Goal

A mailbox used only from claude.ai can be linked and deployed with its OAuth client and
refresh token stored only in Secret Manager, never in the macOS Keychain. The Keychain path
stays for mailboxes that Claude Code also uses. Decision: ADR 0004
(`docs/design/0004-secrets-straight-to-secret-manager.md`).

## Out of scope

- Sign-in hosted on Cloud Run.
- The local server reading Secret Manager.
- Any change to scopes or tools.

---

## Stage 1 — decision and plan   [done]
- [x] ADR 0004.
- [x] This file, and the backlog's "Now" pointing at it.
- Acceptance: the ADR states the decision, what it amends in ADR 0001, and the alternatives.

## Stage 2 — code   [done]
- [x] `cloudrun.link`: check `gcloud`, billing and the Secret Manager API; take the OAuth
      client from `--client-file` or the stored secret; refuse an existing token without
      `--relink`, and with it revoke the old one first; sign in through an injected function;
      store the token and address; revoke the new token if a write fails; switch a deployed
      service to the new versions — files: `src/gmail_mcp/cloudrun.py`
- [x] `gmail-mcp remote link` and its options, with the sign-in built from
      `_wait_for_redirect` and `complete_sign_in` — files: `src/gmail_mcp/cli.py`
- [x] `remote deploy` names `remote link` when a secret is in neither place.
- [x] `gmail-mcp logout --keep-grant`.
- [x] Tests for each, with the fake runner and a fake sign-in.
- Acceptance: `link` never calls `security`; secret values reach `gcloud` on stdin only; no
  browser opens before the token can be stored; `deploy` after `link` copies nothing from the
  Keychain; `logout --keep-grant` makes no request to Google.

## Stage 3 — docs   [done]
- [x] `docs/remote.md`: the remote-only path, signing in again, the shared-token section
      scoped to mailboxes linked locally.
- [x] `docs/setup.md` and `README.md`: create the client, then either path; where tokens live;
      the command table.
- [x] `CLAUDE.md` commands, `CHANGELOG.md`.
- Acceptance: a reader can set up a remote-only mailbox from `docs/remote.md` without
  touching the Keychain steps, and the docs say the path is untried off macOS.

## Stage 4 — a real run   [done]
- [x] The owner runs `gmail-mcp remote link --relink` for one mailbox, confirms its claude.ai
      connector still answers, and that the Keychain holds nothing new for the alias.
      2026-12-10: run by the owner on a deployed mailbox, in 39 seconds. It kept the stored
      client, revoked the old token, signed in, stored the new token as version 2, moved the
      service to it, destroyed version 1 and checked the endpoint. Its output shows `gcloud`
      calls only, none to `security`. Afterwards, through the claude.ai connector,
      `list_accounts` named the mailbox and `list_labels` returned its labels, so the new
      token reaches Gmail. The first-time path with `--client-file` is still unrun.
      The owner then ran it on the second mailbox. The first attempt ended with Google's
      `access_denied` after the old token was revoked, leaving the mailbox without a token;
      `list_labels` returned `invalid_grant`. The same command run again succeeded, and
      `list_labels` then returned the labels. `logout --keep-grant --forget-client` cleared
      both mailboxes' Keychain entries.
- Acceptance: the connector's `list_accounts` names the mailbox after the relink.

---

## Deviations
- 2026-12-10, Stage 2 — two additions the plan didn't list: a command whose program is
  missing now counts as a failed command, so `remote deploy` off macOS reports the missing
  Keychain entry and names `remote link` in place of a traceback; and `link` checks the
  endpoint after moving a deployed service to the new token.
- 2026-12-10, Stage 3 — `docs/remote.md` gained an unnumbered "Link the mailbox" section ahead
  of step 1, so the numbered steps the deploy command's output refers to keep their numbers.
- 2026-12-10 — on the tree of the commit that added this entry, after Stage 3:
  `uv sync --locked` ok; `uv run pytest` 169 passed; `uv run ruff check .` ok;
  `uv run ruff format --check .` ok.
  `remote link` has run only against the fake runner.
- 2026-12-10, after Stage 4 — the failed run showed two messages wanting: a sign-in refused
  after the revoke now says the mailbox is down until the command is run again, a timed-out
  sign-in included, and `logout --keep-grant` says it didn't revoke the token, not that the
  token is valid. On the tree of the commit that added this entry: `uv sync --locked` ok;
  `uv run pytest` 171 passed; `uv run ruff check .` ok; `uv run ruff format --check .` ok.

## Decisions

## Corrections
