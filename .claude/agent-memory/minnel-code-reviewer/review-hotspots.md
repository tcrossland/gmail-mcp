---
name: review-hotspots
description: Where gmail-mcp reviews find problems - id traversal, Keychain ACL and ADR 0002's folder, serve address check, revoke paths, unwrapped errors, DoD record
metadata:
  type: project
---

First full review 2026-12-09 (uncommitted tree on 4858709); re-review of the fixes in e7997e7
the same day. Re-check each against the current code before citing it.

Fixed in e7997e7 (check they stay fixed):
- **Ids in URL paths**: `gmail.ID` regex and `gmail._id` on every interpolated id, including
  ids from Google's own listings. Test `test_ids_that_could_leave_the_endpoint_...`.
- **`serve` trusting `--email`**: `cli.check_stored_address` against `<alias>/address`, which
  only `login` and `status` write, from Google's profile response.
- **Revoke paths**: `complete_sign_in.refuse` revokes on scope, profile and account refusals,
  wording depends on `oauth.revoke`'s result. Gap left: `exchange_code` raising after Google
  issued tokens (no refresh token, odd `expires_in`) revokes nothing.
- **Re-login**: only with `--relink`; retires the old token before the browser opens
  (documented: an abandoned relink leaves the alias unlinked).

Still open or partly open:
- **Keychain ACL** (`keyring` macOS backend, no access list): not fixed in code; mitigated by
  ADR 0002's sandboxed mail folder. See [[claude-code-sandbox-settings]] for what the folder's
  settings do and don't pin. Recheck the ADR's claims against the Claude Code version in use.
- **Errors and the alias**: fixed after e7997e7 (second re-review, 2026-12-09) by a final
  `except Exception` in `server.call` giving "[alias] unexpected error: <Type>", with tests for
  a surrogate draft body and a label missing its id. Check every tool still goes through
  `call`, and that nothing inside raises `ToolError` itself (it would be rewrapped). Gap: the
  traceback is dropped (`from None`, no log). See [[mcp-sdk-behaviour]].
- **DoD record**: the author records the commands in the plan's Deviations but names the base
  plus "uncommitted tree", not the commit that holds it. Cite only if `git diff <commit>` on
  the checked paths is empty; otherwise run (sync, pytest, ruff check, ruff format --check:
  about 10 s).

- **Docs wording (2026-12-09, review of 62168f0..546deb9)**: README, CHANGELOG and setup.md say
  the folder's shell has "no network access", but the settings only prompt (empty
  allowedDomains asks); Google hosts are denied outright. Check the wording stays honest.
  setup.md's template must match the real mail folder's settings.json (12 deny rules in the
  template, 13 mcp__ rules added per machine, enabledPlugins in prose).
  Since b495307 (2026-12-10) the README is a summary: tool detail is in docs/tools.md, and
  why **Needs approval** is weaker than **Always ask** is only in remote.md's connector
  section and the ADRs. Check pointers that cite the README for it (SECURITY.md).
- **Third-party claims (2026-12-10, review of docs/pre-publish)**: ADR 0003 says Anthropic
  holds the bearer token and so has access to the mail in remote use. Any sentence saying "no
  third party" has access must be scoped to Google tokens or to local use; grep
  `third part|hosted` across README, CLAUDE.md, ADR 0001 and the plan when one changes.
  Likewise "each draft waits for approval" holds only in the local folder and in a claude.ai
  chat in manual mode.
- **Rewritten history (2026-12-10)**: main was rewritten before publication. Hashes cited here
  and in the plan were remapped; the old and new commits differed only in ADR 0001 and the
  plan, not in code. Old objects may linger unreachable locally, so `git cat-file -e` passing
  doesn't show a hash is on main: use `git merge-base --is-ancestor <hash> main`.

**Why:** the invariants are about what Claude can do to mail; these are the places where code
or local settings, not Google's scopes, carry them.
**How to apply:** start each review of `src/gmail_mcp/` or `docs/design/0002-*` with these.

Remote and Cloud Run weak spots: see [[remote-hotspots]].
