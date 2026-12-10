# Plan: the nine items before 0.1.0

**Status:** done — merged 2026-12-10

## Goal

Ship the nine backlog items grouped under 0.1.0, so the first release describes itself
correctly, says how to install it, and tells its owner which version runs, what it changed
and when to sign in again.

## Out of scope

- Cutting the release: the tag, the version and the changelog's release header are the
  owner's.
- A package on PyPI. The `gmail-mcp` name there is another project's.
- Any new scope, opt-in or tool. Nothing here changes an invariant.
- The owner's own checks before the tag: the live pass on real mailboxes and the token's
  seven-day check.

## Decisions

- **Install is a clone at a release tag.** Every documented command runs `uv run gmail-mcp`
  from the clone, and `remote deploy` builds the image from its `Dockerfile`, so a clone is
  needed either way. The docs name the releases page, not a version that goes stale, and
  say that `gmail-mcp` on PyPI is unrelated.
- **Each release's changelog entry ends with a "Tools" line** naming the tools it adds, or
  "none". The first release's line names every tool. The rule goes in the changelog's
  preamble.
- **A refused refresh token gets its own error.** When Google answers a refresh with
  `invalid_grant`, the error says the token has expired or been revoked and names both ways
  to sign in again: `gmail-mcp login --relink` for a Keychain mailbox and
  `gmail-mcp remote link --relink` for a deployed one. The OAuth layer doesn't know which
  the mailbox is, so the message gives both.
- **`gmail-mcp --version` prints the installed version, and `list_accounts` gains
  `server_version`.** `/health` stays as it is: it answers without the bearer token.
- **One log line for each call to a tool that drafts, changes or sends.** It holds the
  alias, the tool, whether it succeeded, and the ids the call named or returned. It holds no
  address, subject, label name or body. Read tools log nothing. `serve-http` and `serve`
  set the package's logger to INFO so the line reaches Cloud Logging or stderr.
- **Retries are narrow.** A request answered 429 is retried whatever its method, since
  Gmail refused it without acting. A request answered 500, 502, 503 or 504 is retried only
  when it is a GET: a send that failed that way may have gone, and a second try could send
  twice. At most two retries, waiting one second then two, or Google's `Retry-After` up to
  eight seconds. The wait is injected so tests don't sleep.
- **The type checker is chosen in Stage 4**, by running the candidates on the code. It must
  read Python 3.15 syntax, which the code uses, and its licence is read from its own
  metadata before it is pinned.

## Stage 1 — Words and docs   [done]
- [x] Correct the descriptions that say it cannot send — files: `pyproject.toml`, `SECURITY.md`
- [x] Say how to install a released version — files: `README.md`, `docs/setup.md`
- [x] The changelog's "Tools" line and its rule — files: `CHANGELOG.md`
- [x] Issue templates and a short CONTRIBUTING — files: `.github/ISSUE_TEMPLATE/`,
      `CONTRIBUTING.md`
- Acceptance: no tracked file says the server cannot send; a reader with no clone can get
  one at a release; the checks pass.

## Stage 2 — What the server tells its owner   [done]
- [x] `gmail-mcp --version`, and `server_version` in `list_accounts`
- [x] The sign-in-again error for a refused refresh token
- [x] The log line for calls that draft, change or send
- Acceptance: a test for each; the log line's test asserts no address, subject or body
  appears in it.

## Stage 3 — Retries   [done]
- [x] Retry on 429, and on 5xx for a GET — files: `src/gmail_mcp/gmail.py`
- Acceptance: tests show a POST answered 503 is not retried, a GET is, and a third failure
  surfaces Google's reason.

## Stage 4 — Type checking in CI   [done]
- [x] Choose and pin a type checker; record its licence
- [x] Fix or annotate what it finds
- [x] Add it to CI and to the commands in `CLAUDE.md` and the README
- Acceptance: the checker passes locally and in CI with no blanket ignore.

## Stage 5 — Docs, checks and review   [done]
- [x] README, `SECURITY.md`, changelog and backlog
- [x] `minnel:code-reviewer` on the branch diff

## Deviations
- 2026-12-10, Stage 1 — `SECURITY.md`'s "Supported versions" was reworded here, not in Stage 5: the wording holds before and after the first tag.
- 2026-12-10, Stage 1 — the install paragraph links the repository's tags page, which lists a release whether or not a GitHub release was made for it.

- 2026-12-10, Stage 2 — the refused-token message is a plain `AuthError` with new wording, not a new error type: nothing needs to tell the two apart.
- 2026-12-10, Stage 2 — a logged id is shown only when it is letters, digits, `_` and `-`, at most 128 of them; anything else shows as `?`, so a call can't write mail or a forged line into the logs.
- 2026-12-10, Stage 3 — no changelog line for the retry: before the first release Unreleased lists capabilities, and this refines the tools it already names. The README says what is retried.
- 2026-12-10, Stage 3 — a 403 that Gmail labels as a rate limit is not retried: the plan named 429 and the server errors only.
- 2026-12-10, Stage 4 — the checker is ty 1.4.0 (MIT, read from the LICENSE file in its package; no dependencies). It and mypy 2.4.1 both read the 3.15 syntax and found much the same; ty needs no stub packages.
- 2026-12-10, Stage 4 — the check covers `src` only. The tests give 47 findings, nearly all from reading `email` payloads without narrowing; they are left for later.
- 2026-12-10, Stage 4 — 18 findings fixed by narrowing types, with no ignore comment. An inline picture with no name now passes `filename=None`, the default, in place of leaving the argument out.
- 2026-12-10, checks on `26db192`: `uv sync --locked` clean; `uv run pytest` 699 passed; `uv run ruff check .` and `uv run ruff format --check .` clean; `uv run ty check src` clean.
- 2026-12-10, review: no Critical findings. Three Warnings in the logging fixed in `387b48d`; a re-run on that commit found its tests couldn't fail, fixed in the commit after it and checked by removing each fix in turn.
- 2026-12-10, checks after the review fixes: `uv run pytest` 701 passed; `uv run ruff check .`, `uv run ruff format --check .` and `uv run ty check src` clean.
- 2026-12-10, after review — the two requests that send mail are never retried, on 429 included: nothing from Google confirms a refused send wasn't acted on. Decided by the owner; replaces "429 is retried for any method".
- 2026-12-10, CI on `7dd1f02`: `test` (with the type check) and `image` passed. Merged to `main` as `4fcd047`.

## Corrections
