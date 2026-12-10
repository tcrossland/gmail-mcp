---
name: review-hotspots
description: Where gmail-mcp reviews find problems - id traversal, Keychain ACL and ADR 0002's folder, serve address check, revoke paths, unwrapped errors, DoD record
metadata:
  type: project
---

First full review 2026-12-09 (uncommitted tree on 9eb1df0); re-review of the fixes in 72b0686
the same day. Re-check each against the current code before citing it.

Fixed in 72b0686 (check they stay fixed):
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
- **Errors and the alias**: fixed after 72b0686 (second re-review, 2026-12-09) by a final
  `except Exception` in `server.call` giving "[alias] unexpected error: <Type>", with tests for
  a surrogate draft body and a label missing its id. Check every tool still goes through
  `call`, and that nothing inside raises `ToolError` itself (it would be rewrapped). Gap: the
  traceback is dropped (`from None`, no log). See [[mcp-sdk-behaviour]].
- **DoD record**: the author records the commands in the plan's Deviations but names the base
  plus "uncommitted tree", not the commit that holds it. Cite only if `git diff <commit>` on
  the checked paths is empty; otherwise run (sync, pytest, ruff check, ruff format --check:
  about 10 s).

- **Docs wording (2026-12-09, review of 62a94d2..dbf64cb)**: README, CHANGELOG and setup.md say
  the folder's shell has "no network access", but the settings only prompt (empty
  allowedDomains asks); Google hosts are denied outright. Check the wording stays honest.
  setup.md's template must match the real mail folder's settings.json (12 deny rules in the
  template, 13 mcp__ rules added per machine, enabledPlugins in prose).

**Why:** the invariants are about what Claude can do to mail; these are the places where code
or local settings, not Google's scopes, carry them.
**How to apply:** start each review of `src/gmail_mcp/` or `docs/design/0002-*` with these.

- **Remote/Stage 2 (reviewed 2026-12-10, uncommitted tree on 3a641ae)**: `remote.require_bearer`
  passes every non-`http` scope through (should be lifespan only); docs/remote.md step 5 is
  reused for updates and rotation but sets `GMAIL_MCP_PUBLIC_HOST` from the guessed URL, undoing
  a later `--update-env-vars` fix; Keychain-to-gcloud pipes lack `pipefail`; `cli.parser()`
  runs `int(os.environ["PORT"])` for every command. Recheck each against the code.

- **cloudrun.py / `gmail-mcp remote` (reviewed 2026-12-10, uncommitted tree on 22153f2)**: weak
  spots found: `rotate` stores the new hash (`put_secret`) before showing the token, and deploy
  mounts `:latest`, so a failure leaves a live hash nobody knows; `rotate` refuses when no
  service exists, so a deploy that died after printing the token has no recovery; `remove`
  deletes the project-wide `roles/run.builder` binding (shared in the ADR 0003 shared-project
  fallback) and reports already-missing resources as failures; budget `--filter-projects` uses
  the project ID, the API may want the number. `.gcloudignore` and `.dockerignore` limit the
  uploaded source to pyproject, uv.lock, README, src. Recheck each.

- **cloudrun.py re-review (2026-12-10, uncommitted tree on 530af3f)**: the seven Warnings are
  fixed (token shown first, builder binding kept, own_budgets by name+project ID/number, 421
  logic sound because the bearer check runs before the host check). New weak spots: `remove`
  and `rotate` treat any failed quiet describe (`service_url`, `exists`) as "not there", so a
  permission or network error reads as "already gone" / "not deployed"; `check_token` accepts
  any status but 0/401 (403, 404, 5xx pass); rotate-before-deploy needs the Secret Manager
  API already enabled (deploy enables it later); keychain checks run only for secrets not
  already stored. Recheck each.
