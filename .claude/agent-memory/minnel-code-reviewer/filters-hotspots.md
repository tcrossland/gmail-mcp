---
name: filters-hotspots
description: gmail-mcp filters (ADR 0009, --filters, gmail.settings.basic): what the gate probes showed, what a settings.basic token reaches, open findings from the 2026-12-12 review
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

Open after this review (check whether fixed):
- `create_filter` re-reads `list_filters` after the POST without a guard, so a failed read
  reports an error for a filter Gmail made (breaks the `_from_written` rule: a read after a
  write never fails the call).
- `delete_filter` answers with criteria only, dropping the action (forward, labels), so a
  deleted owner filter can't be rebuilt from the answer.
- `never_spam` lets a steered chat whitelist a sender past Gmail's spam filter; not in the
  ADR's consequences or SECURITY.md.
- CLAUDE.md's "Tools that label, trash or delete are exposed only ... `--manage`" is
  contradicted by `delete_filter` under `--filters` alone.

**Why:** the filter invariant rests on which keys `filter_body` writes and on one GET of the
label's type.
**How to apply:** start any review touching `filter_body`, `create_filter`, `FILTERS_SCOPE`
or `_add_filter_tools` here. Mutating a scratch copy and running the suite with the
worktree's `.venv` python and `PYTHONPATH=<copy>/src` takes about 10 s a run.
