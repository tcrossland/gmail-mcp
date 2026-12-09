---
name: review-hotspots
description: Where gmail-mcp reviews find problems - id path traversal, Keychain ACL, serve trusting --email, revoke paths, DoD command record
metadata:
  type: project
---

Hotspots from the first full review (2026-12-09, Stage 1 server, uncommitted on main at 9eb1df0).
Re-check each against the current code before citing it; mark fixed ones as such or delete.

- **Ids interpolated into URL paths** (`gmail.py`, `f"/threads/{thread_id}"` etc.). httpx2
  normalises `..`, so a tool argument can reach any GET on gmail.googleapis.com, including
  `users/<other>`; only Google's own userId check stops cross-mailbox reads. Look for an id
  regex or `quote(id, safe="")`.
- **Keychain ACL.** `keyring`'s macOS backend (`backends/macOS/api.py`, `set_generic_password`)
  calls SecItemAdd with no access list, so the creating interpreter (Homebrew python3.15)
  reads the client secret and refresh token with no prompt, from any script. The ADR's
  "the Keychain is the guard" overstates it against an agent with Bash.
- **`serve` trusts `--email`.** Login checks the address, but nothing stores it; serve labels
  results and sets the draft From from the CLI flag. Check whether a verified address is
  stored and compared.
- **Revoke paths in sign-in** (`cli.complete_sign_in`): partial-scope grants raised before
  revoke; the error claims "revoked" whatever `oauth.revoke` returned.
- **Re-login** (`cli.retire_stored_token`, added mid-review): revokes and deletes the working
  token before the browser opens, so an abandoned login leaves the alias unlinked. Revoking
  any token can end the client's whole grant, so revoke-after-store would kill the new one.
- **Errors outside `server.call`'s except list** (httpx2 transport errors, KeyError,
  UnicodeError from odd charsets, stdlib email ValueError) lose the alias; see
  [[mcp-sdk-behaviour]].
- **DoD record.** The DoD asks for each command's result and commit in the plan's Deviations
  before review; the author tends to report it in chat only. With no record, run the commands
  (sync, pytest, ruff check, ruff format --check: about 10 s total).

**Why:** the project's invariants are about what Claude can do to mail; these are the places
where code, not Google's scopes, carries them.
**How to apply:** start each review of `src/gmail_mcp/` with these, then the diff.
