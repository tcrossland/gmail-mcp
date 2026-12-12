---
name: filters-hotspots
description: gmail-mcp filters (ADR 0009, --filters, gmail.settings.basic): gate probes, what a settings.basic token reaches, what 5e75cae closed and what stayed open
metadata:
  type: project
---

Reviewed 2026-12-12, branch feat/mail-filters at a05e805 (thorough). Re-check each point
against the current code before citing it. Related: [[manage-hotspots]], [[send-hotspots]].

What held up (check it stays so):
- The gate is `oauth.capabilities` over all eight flag sets (`itertools.product`), read by
  `server.grant_capabilities`; `_add_filter_tools` runs only under `if filters:`. Mutants
  that pass `filters=True` in `cmd_serve`, `cmd_serve_http` or `remote.build_http_app`, or
  register the tools unconditionally or under `manage`, each failed a test.
- `create_filter` builds `addLabelIds` from `add_label_id` plus the fixed STARRED and
  IMPORTANT, and `removeLabelIds` from fixed INBOX, UNREAD, IMPORTANT, SPAM. No argument
  reaches `forward`. `add_label_id` must answer `type: "user"` from `GET /labels/<id>`
  before the POST, so `trash`, `Trash`, `CATEGORY_*`, `STARRED` are refused whether Gmail
  answers system, 404 or no type (probed).
- MCPServer silently ignores unknown tool arguments (a `forward` argument beside a valid
  call made the filter without it). `test_create_filter_has_no_way_to_forward_trash_or_mark_spam`
  raises only because its call has no action; its schema assertion is the real check.

Untested plumbing (pre-existing pattern, all flags): `cmd_login` and `cmd_remote link` pass
`--manage/--send/--filters` to `new_auth_request` and `complete_sign_in` with no test;
mutating either call to `True` survives. Wrong in only one of the two fails safe
(`check_granted_scopes` refuses).

Google's reference, fetched 2026-12-12: `filters.create` lists only `gmail.settings.basic`;
`filters.list` accepts `gmail.readonly`. A filter's action can `forward` to an address
already verified in Gmail, so a stolen settings.basic token can make forwarding or TRASH
filters; the tools can't.

Closed by 5e75cae (re-run 2026-12-12, check they stay so): `create_filter` answers from
Gmail's POST reply merged over the body, naming labels via `_label_names` (GET /labels,
`once=True`, 5 s, failure gives ids). GET on 5xx retries, so the test's one-read count
catches dropping `once`. `delete_filter` answers through `_filter_shown`, forward_to
included. `never_spam` and deleting an owner's forwarding filter are named in ADR 0009,
SECURITY.md and docs/tools.md; kept on purpose (approved plan). CLAUDE.md's `--manage`
line now says "mail, labels or drafts". The no-forward test now sends a valid action and
asserts the POSTed body, so it no longer passes only because the call lacked an action.
`filter_body` refuses Cc/Cf/Zl/Zp, so bidi overrides and ZWSP are refused, NBSP kept;
Cs/Co/Cn now pass to Gmail.

Still open at 5e75cae: server instructions say filters "none forwards, trashes or marks
spam" though `delete_filter` can remove an owner's forwarding filter (CLAUDE.md got "a tool
makes"; the instructions didn't). CLAUDE.md invariant line left unwrapped (125 cols).

**Why:** the filter invariant rests on which keys `filter_body` writes and on one GET of the
label's type.
**How to apply:** start any review touching `filter_body`, `create_filter`, `FILTERS_SCOPE`
or `_add_filter_tools` here. Mutating a scratch copy and running the suite with the
worktree's `.venv` python and `PYTHONPATH=<copy>/src` takes about 10 s a run.
