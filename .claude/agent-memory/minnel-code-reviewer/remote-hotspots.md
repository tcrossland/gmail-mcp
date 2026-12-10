---
name: remote-hotspots
description: Weak spots found in gmail-mcp's remote server and cloudrun.py (gmail-mcp remote) reviews, 2026-12-10
metadata:
  type: project
---

Split from [[review-hotspots]] on 2026-12-10. Re-check each against the current code before
citing it.

- **Remote/Stage 2 (reviewed 2026-12-10, uncommitted tree on d2441fc)**: `remote.require_bearer`
  passes every non-`http` scope through (should be lifespan only); docs/remote.md step 5 is
  reused for updates and rotation but sets `GMAIL_MCP_PUBLIC_HOST` from the guessed URL, undoing
  a later `--update-env-vars` fix; Keychain-to-gcloud pipes lack `pipefail`; `cli.parser()`
  runs `int(os.environ["PORT"])` for every command. Recheck each against the code.

- **cloudrun.py / `gmail-mcp remote` (reviewed 2026-12-10, uncommitted tree on 1091bff)**: weak
  spots found: `rotate` stores the new hash (`put_secret`) before showing the token, and deploy
  mounts `:latest`, so a failure leaves a live hash nobody knows; `rotate` refuses when no
  service exists, so a deploy that died after printing the token has no recovery; `remove`
  deletes the project-wide `roles/run.builder` binding (shared in the ADR 0003 shared-project
  fallback) and reports already-missing resources as failures; budget `--filter-projects` uses
  the project ID, the API may want the number. `.gcloudignore` and `.dockerignore` limit the
  uploaded source to pyproject, uv.lock, README, src. Recheck each.

- **cloudrun.py re-review (2026-12-10, uncommitted tree on 3ae723b)**: the seven Warnings are
  fixed (token shown first, builder binding kept, own_budgets by name+project ID/number, 421
  logic sound because the bearer check runs before the host check). New weak spots: `remove`
  and `rotate` treat any failed quiet describe (`service_url`, `exists`) as "not there", so a
  permission or network error reads as "already gone" / "not deployed"; `check_token` accepts
  any status but 0/401 (403, 404, 5xx pass); rotate-before-deploy needs the Secret Manager
  API already enabled (deploy enables it later); keychain checks run only for secrets not
  already stored. Recheck each.
