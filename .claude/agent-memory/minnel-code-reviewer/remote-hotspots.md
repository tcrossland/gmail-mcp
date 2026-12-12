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

- **`subprocess_runner` stderr relay (reviewed 2026-12-10, d64a7a0)**: Popen plus an `os.pipe()`
  relayed by a thread (`_relay`). Measured weak spots: an `OSError` other than
  `FileNotFoundError` from Popen (a non-executable path) leaks both pipe ends; an interrupt in
  `communicate` no longer kills the child as `subprocess.run` did, and the non-daemon relay
  thread keeps the interpreter alive until the child ends; `filter(None, fds)` would skip fd 0.
  Sound, measured: 1.6 MB stderr + 2 MB stdout + 500 kB stdin without deadlock, no fd or thread
  growth over 200 normal/127 calls, invalid bytes become U+FFFD, `\r` becomes a line break.
  gcloud SDK facts read from the installed copy: `console_io.IsInteractive(error=True)` picks
  the non-interactive trackers when stderr isn't a tty; they write a stage header with no
  newline until the stage ends, so a line relay shows the stage only once it is over; the
  metrics reporter is spawned with all three streams as PIPE (`AsyncPopenArgs`), so it does
  not hold the relay's pipe. Recheck each.

- **`remote pull` (reviewed 2026-12-12, 7debb28; re-reviewed 63d86a9)**: 7debb28 checked only
  the Keychain token (a different client with no token was overwritten silently). 63d86a9
  fixed it: every entry is compared raw (empty counts as absent), different ones need
  `--replace`, only missing/different ones are written, token last, and keyring errors on
  *writes* become DeployError. Left open at 63d86a9: the three `store.load_*` reads sit outside
  that `try` (KeyringLocked, or NoKeyringError off macOS, gives a traceback), and `--replace`'s
  help text in `cli.parser` still says "token". keyring 25.7.0's macOS `set_generic_password`
  deletes then adds, so a failed write loses the old entry. Verified sound: gcloud's `secrets versions access` uses
  display format `value[terminator="",private]`, which keeps the payload out of
  `~/.config/gcloud/logs` (log checked, values not printed); keyring writes through ctypes,
  not `security` argv. Recheck each.
