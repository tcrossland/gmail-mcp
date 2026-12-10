---
name: manage-hotspots
description: Weak spots in gmail-mcp's opt-in mail-changing tools (--manage, gmail.modify, grant_manages), from the two 2026-12-10 reviews
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/manage-tools: first at 2be45a8, then the fixes at 2b98693 (ADR
0005). Two more fix commits followed unreviewed. Re-check each against the current code before
citing it. General weak spots: [[review-hotspots]].

What held up (check it stays so):
- The gate: since feat/send-tools (2026-12-10) it is `server.grant_capabilities` over
  `oauth.capabilities`, see [[send-hotspots]]; `grant_manages` is gone. Manage is on only for
  an exact scope set holding `gmail.modify`; any exception, no `scope`, a non-string or an
  extra scope all mean the default tools (nine, with `download_attachment`). A plain sign-in still refuses and revokes a grant holding `gmail.modify`.
- The wiring is tested: `serving` in tests/test_server.py runs `cli.main` for `serve` and
  `serve-http` against a fake token endpoint. Mutations (pass `True` in either command, drop
  `manage` in `remote.build_http_app`) each failed a test on 2026-12-10.
- No POST path takes an id except `/{threads|messages}/<id>/{modify,trash,untrash}`, and
  DELETE is used only on `/labels/<id>` and `/drafts/<id>`, so no id (even `send`) reaches
  drafts.send or messages.delete. Every id passes `gmail._id`.
- All seventeen tools go through `labelled(call(...))`.
- `Session.request` returns `{}` for an empty body only when the method is DELETE.
- `_label_ids` refuses TRASH and SPAM in any case; `unlabel_*` are DESTRUCTIVE.

Fixed after the second review, in fb4fc06 and 4ddad1d (recorded by the main session, not
seen by the reviewer: check them on the next review):
- `update_draft` refuses a draft unless `mime.is_text_only` holds (every leaf part is
  text/plain or text/html, with no filename and no `body.attachmentId`), and refuses a
  Reply-To or a From that isn't this mailbox's address alone (`email.utils.getaddresses`).
  Tests: `test_a_draft_that_an_update_would_damage_is_left_alone`.
- docs/remote.md and ADR 0005 now say a shared token opts in both servers or neither, and
  that separate tokens for one mailbox are untried and unsupported.
- ADRs 0001 and 0003 carry a visible "Amended by" line. ADR 0003's Consequences still say
  "the same eight tools, the same two scopes", as the record of that decision.
- The deletion invariant now reads: a draft and a label are the only things a tool deletes
  permanently, never a received or sent message.

Weak spots still open:
- **Start-up**: one failed refresh at a cold start leaves that instance on the default
  tools (nine since `download_attachment`; eight when this was found), so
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
