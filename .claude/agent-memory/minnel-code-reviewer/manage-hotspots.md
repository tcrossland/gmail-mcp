---
name: manage-hotspots
description: Weak spots in gmail-mcp's opt-in mail-changing tools (--manage, gmail.modify, grant_manages), from the 2026-12-10 review
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/manage-tools at 2be45a8 (ADR 0005). Re-check each against
the current code before citing it. General weak spots: [[review-hotspots]].

What held up (check it stays so):
- The gate: `server.grant_manages` returns True only for exactly the three scopes in the
  refresh response; a failed refresh, no `scope`, a non-string or an extra scope all mean the
  eight tools. A plain sign-in still refuses and revokes a grant holding `gmail.modify`.
- No POST path takes an id except `/{threads|messages}/<id>/{modify,trash,untrash}`, and
  DELETE is used only on `/labels/<id>` and `/drafts/<id>`, so no id (even `send`) reaches
  drafts.send or messages.delete. Every id passes `gmail._id`.
- All seventeen tools go through `labelled(call(...))`.

Weak spots found:
- **Wiring untested**: nothing tests that `cli.cmd_serve` / `cmd_serve_http` pass
  `grant_manages(session)` into `build_server` / `build_http_app`, nor `build_http_app`'s
  `manage` argument. The gate's unit tests pass even if the wiring passes `True`.
- **`Session.request` empty body**: `{}` for any empty 2xx, GETs included, so an empty read
  becomes an empty result, not an error. Should be 204 or DELETE only.
- **`update_draft`** rebuilds the message as plain text from this mailbox's address: it drops
  attachments, HTML and a send-as From, and reads the old draft as metadata, so it can't tell.
  Docstring and README don't say so.
- **`_label_ids`** compares TRASH and SPAM case-sensitively; whether Gmail accepts `trash` is
  unverified.
- **Annotations**: `unlabel_*` (archive, mark read) carry `destructive_hint=False` though
  removing a label is not additive and ADR 0005 names archiving as the risk.
- **Shared token**: a mailbox linked with `login` and deployed shares one refresh token, so
  `login --relink --manage` plus `remote refresh-token` opts claude.ai in too. docs/setup.md
  didn't say so.
- **Docs**: "remove the connector and add it again" needs the bearer token, shown once;
  docs/remote.md's opening and ADR 0003 still say "the same eight tools".
- **Start-up**: `grant_manages` catches `AuthError` and `httpx2.HTTPError` only; an odd
  `expires_in` raises `ValueError` and stops the server. One failed refresh at a cold start
  leaves that instance on eight tools, so Cloud Run instances can differ.

Unverified against real Gmail (plan Stage 6, owner): threads.modify response shape, spam via
labels, drafts.update with the draft's own `threadId` (standalone and reply), and whether a
plain sign-in beside an opted-in token of the same client reports two scopes.

**Why:** the invariant now rests on one boolean read at start-up and on which HTTP verbs and
paths `gmail.py` builds.
**How to apply:** start any review touching `grant_manages`, `_add_manage_tools` or the
"Changing mail" part of `gmail.py` here.
