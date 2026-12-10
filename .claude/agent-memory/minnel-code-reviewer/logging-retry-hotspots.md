---
name: logging-retry-hotspots
description: Tool-call log lines, root logging set up by MCPServer, httpx2's request lines, and Session.request retries - what the 2026-12-10 pre-release review probed
metadata:
  type: project
---

Review of `feat/pre-release` (head 7734af3) on 2026-12-10. Recheck against the code first.

Logging (`server._logged`, `server.log_calls_to_stderr`):
- **MCPServer sets up root logging.** mcp 2.3.0's `MCPServer.__init__` calls
  `configure_logging` -> `logging.basicConfig(level=INFO)` with a stderr handler. So every
  library's INFO line reaches stderr (and Cloud Logging), whatever the package does.
- **httpx2 logs each request URL at INFO** (logger `httpx2`, "HTTP Request: GET <url>").
  The URL carries `q=` for `search_threads` and `list_drafts`, so a search's addresses and
  subject words land in the logs. Probed on that head and true on main too. Any doc that
  says what the logs hold ("What the server logs" in docs/remote.md, the changelog) must
  either silence `httpx2` or say so. Check this first when logging is touched.
- **Doubled lines.** `log_calls_to_stderr` adds a handler to the `gmail_mcp` logger without
  `propagate = False`, so with the root handler above each tool-call line printed twice
  (probed). Check whether a fix landed.
- **Id-shaped words pass `LOGGED_ID`.** A label's name given where an id belongs
  (`label_ids="Receipts"`) is logged on the failed line. The pattern equals `gmail.ID`; only
  the argument's name says it is an id.
- Held up: `_logged` leaves every tool's input schema, description and annotations
  identical (compared all 30 tools with the wrapper swapped for identity); errors re-raise
  unchanged; read tools aren't wrapped (`annotations is READ`, identity not equality).

Re-run on 387b48d (2026-12-10): the three logging items above are fixed in a real process
(probed outside pytest: one line per call, no `HTTP Request` lines for `search_threads` or
`list_drafts`, failed label arguments as `label_ids=1 given`). What the tests don't hold:
- **Under pytest the root logger already has handlers**, so the MCP library's
  `basicConfig` does nothing and no root handler writes to stderr. A capsys test therefore
  can't see httpx2's lines or a doubled line. Removing the `httpx2` `setLevel` line left
  all of tests/test_owner_facts.py passing; `propagate = False` is held only by the
  attribute assert. Ask for an assert on the logger's level, or a root stderr handler.
- **The serve tests in tests/test_server.py leave logger state behind** (`propagate`
  False, `httpx2` at WARNING, a stderr handler on `gmail_mcp`): `cli.main(["serve", ...])`
  calls `log_calls_to_stderr` with no restore. caplog still records. A level assert must
  reset `httpx2` to NOTSET first or it passes on the leaked state.
- A failed `update_label` / `delete_label` still shows a single-word `label_id` (singular
  is not in `LABEL_ARGUMENTS`); docs/remote.md says a single word is shown.

Retries (`gmail.Session.request`):
- The sleep is outside `_lock`; sync tools run in worker threads ([[mcp-sdk-behaviour]]), so
  a wait blocks neither the event loop nor other calls.
- 429 is retried for every method, the two send POSTs included, on the comment's word that a
  429 "wasn't acted on"; no source is named. 5xx only for `method == "GET"` (all callers pass
  upper case).
- Waits have no jitter; `search_threads` fans out GETs in a pool, which all retry together.

Type fixes (mime.py): `iter_parts()` yields the same list as `get_payload()` for a
multipart; `filename=None` is skipped by `email.contentmanager._finalize_set`
(`filename is not None`); `_clean_header` returns its value unchanged, so `name or None`
matches the old condition.

**Why:** the docs now promise what a log line can't hold; the root handler and httpx2 make
that promise depend on code outside the package.
**How to apply:** on any change to logging, the MCP SDK or httpx2 version, run a tool call
with stderr captured and read every line, not only the package's.
