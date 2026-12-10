---
name: send-hotspots
description: Weak spots in gmail-mcp's opt-in sending tools (--send, gmail.send marker, forward, reply recipients) and download_attachment, from the 2026-12-10 review
metadata:
  type: project
---

Reviewed 2026-12-10, branch feat/send-tools at 2212363 (ADR 0006). Re-check each against the
current code before citing it. Gate history: [[manage-hotspots]]; general: [[review-hotspots]].

What held up (check it stays so):
- The gate: `oauth.capabilities` returns a value only for one of the four exact scope sets;
  `server.grant_capabilities` turns None or any exception into no capabilities. Mutations that
  failed a test: `send=True` in `cmd_serve` and `cmd_serve_http`, dropping `send` in
  `remote.build_http_app`, `if send or manage` in `build_server`, a non-exact send check, a
  plain sign-in accepting `gmail.send`, `send_draft` without `_id`.
- Only `gmail._send` and `gmail.send_draft` build a `/send` path, and only `_add_send_tools`
  reaches them. No other POST path can be steered there: ids pass `_id`, which has no slash.
- Header injection: tool arguments and the original's Subject, Message-ID and References pass
  `_clean_header`; an encoded-word or RFC 2231 line break in the original's Subject or an
  attachment's filename makes `forward` refuse, not inject.
- `get_attachment`: `PART_ID` and `ATTACHMENT_ID` checked, size refused before and after fetch.
- `BlobResourceContents` (mcp 2.3.0) accepts any alias-shaped URI and any mime type string, so
  the code after `call` in `download_attachment` didn't raise in probes.

Found open on 2026-12-10 (see whether the fixes landed):
- `mime.read_original` uses `iter_attachments`, which yields nothing when the root is
  multipart/alternative (Apple Mail's layout: alternative[plain, mixed[html, pdf]]), and
  `_attachment` keeps only the first child of a nested multipart. `forward` then sends without
  the files and reports `attachments: []`, while `get_message` lists them.
- `reply` picks recipients server-side, so the approval prompt shows none, and
  `SUMMARY_HEADERS` has no Reply-To, so neither model nor owner sees it before the send.
- `send_message(draft_id=...)`: the prompt shows only an id; the result claims
  `from: session.address` without reading the draft, and lists no recipients.
- `forwarded_html`'s `html.escape` and the attachment filename check had no test (both
  mutations passed the suite).
- A forwarded text attachment loses its charset parameter.
- Stale after the change: docs/remote.md's opening ("no tool that sends mail") and
  docs/setup.md's consent-screen paragraph ("this server has no code that sends"); ADR 0006
  says "eight read and draft tools" where there are nine.

Unverified against real Gmail (plan Stage 7, owner): `gmail.send` listed in the refresh
response, `threadId` on a forward that has no References, claude.ai's handling of image and
embedded-resource results, Always ask in Research mode and scheduled tasks.

**Why:** sending is the one action that can't be undone, and the only guard on recipients is
the owner's approval of what the prompt shows.
**How to apply:** start any review touching `_add_send_tools`, "Sending mail" in `gmail.py`,
`read_original` or `get_attachment` here. Probing `mime` with hand-written MIME bytes and
mutating a scratch copy (repo `.venv` python, `PYTHONPATH=<copy>/src`) takes about 3 s a run.
