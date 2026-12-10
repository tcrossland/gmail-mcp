# Plan: sign in straight to Secret Manager   (approved 2026-12-10)

**Status:** in progress — Stage 3 of 4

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

## Stage 3 — docs   [current]
- [ ] `docs/remote.md`: the remote-only path, signing in again, the shared-token section
      scoped to mailboxes linked locally.
- [ ] `docs/setup.md` and `README.md`: create the client, then either path; where tokens live;
      the command table.
- [ ] `CLAUDE.md` commands, `CHANGELOG.md`.
- Acceptance: a reader can set up a remote-only mailbox from `docs/remote.md` without
  touching the Keychain steps, and the docs say the path has been run on macOS only.

## Stage 4 — a real run   [not started]
- [ ] The owner runs `gmail-mcp remote link --relink` for one mailbox, confirms its claude.ai
      connector still answers, and that the Keychain holds nothing new for the alias.
- Acceptance: the connector's `list_accounts` names the mailbox after the relink.

---

## Deviations
- 2026-12-10, Stage 2 — two additions the plan didn't list: a command whose program is
  missing now counts as a failed command, so `remote deploy` off macOS reports the missing
  Keychain entry and names `remote link` in place of a traceback; and `link` checks the
  endpoint after moving a deployed service to the new token.

## Decisions

## Corrections
