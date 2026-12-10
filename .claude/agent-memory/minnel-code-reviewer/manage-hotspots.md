---
name: manage-hotspots
description: Weak spots in gmail-mcp's opt-in mail-changing tools (--manage, gmail.modify, grant_manages), from the two 2026-12-10 reviews
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/manage-tools: first at 2be45a8, then the fixes at 2b98693
(ADR 0005). Re-check each against the current code before citing it. General weak spots:
[[review-hotspots]].

What held up (check it stays so):
- The gate: `server.grant_manages` returns True only for exactly the three scopes in the
  refresh response; any exception, no `scope`, a non-string or an extra scope all mean the
  eight tools. A plain sign-in still refuses and revokes a grant holding `gmail.modify`.
- The wiring is tested: `serving` in tests/test_server.py runs `cli.main` for `serve` and
  `serve-http` against a fake token endpoint. Mutations (pass `True` in either command, drop
  `manage` in `remote.build_http_app`) each failed a test on 2026-12-10.
- No POST path takes an id except `/{threads|messages}/<id>/{modify,trash,untrash}`, and
  DELETE is used only on `/labels/<id>` and `/drafts/<id>`, so no id (even `send`) reaches
  drafts.send or messages.delete. Every id passes `gmail._id`.
- All seventeen tools go through `labelled(call(...))`.
- `Session.request` returns `{}` for an empty body only when the method is DELETE.
- `_label_ids` refuses TRASH and SPAM in any case; `unlabel_*` are DESTRUCTIVE.

Weak spots still open after the fixes:
- **`update_draft` refusal is narrower than its docstring** ("refused, not stripped"). It
  refuses only a part with a `filename` and a From that parses to another address. Probed
  2026-12-10: an inline image with no filename (only `body.attachmentId`), a `text/calendar`
  part, a `Reply-To` header and a From that `parseaddr` can't read (two addresses) are all
  dropped or replaced without a refusal.
- **"A token of its own" in docs/remote.md and ADR 0005**: the route given ends with the
  mailbox unlinked from Claude Code, and two tokens under one OAuth client aren't independent
  if a revoke ends the client's whole grant, which `cli.retire_stored_token`'s docstring says
  can happen. Whether a plain sign-in beside an opted-in token reports two scopes or three is
  unverified; three would make `complete_sign_in` refuse and revoke.
- **Start-up**: one failed refresh at a cold start leaves that instance on eight tools, so
  Cloud Run instances can differ. A retry was declined (plan Deviations), as were a fallback
  id in `_changed`, the mode in `status`, and renaming `server.addresses`: don't raise these
  again without new evidence.
- ADR 0003's amendment by ADR 0005 is an HTML comment, invisible when rendered, and its
  Consequences still say "the same eight tools, the same two scopes".

Unverified against real Gmail (plan Stage 6, owner): threads.modify response shape, spam via
labels, drafts.update with the draft's own `threadId` (standalone and reply), whether Gmail
accepts a lower-case `trash` label id, and whether claude.ai shows new tools without
re-adding the connector.

**Why:** the invariant rests on one boolean read at start-up and on which HTTP verbs and
paths `gmail.py` builds.
**How to apply:** start any review touching `grant_manages`, `_add_manage_tools` or the
"Changing mail" part of `gmail.py` here. Mutating the wiring in a scratch copy and running
the suite with the repo's `.venv` python and `PYTHONPATH=<copy>/src` takes about 2 s a run.
