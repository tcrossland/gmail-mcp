---
name: mcp-sdk-behaviour
description: Verified behaviour of mcp 2.3.0 MCPServer, httpx2 and Python 3.15 email that bears on gmail-mcp's invariants
metadata:
  type: reference
---

Read from the installed packages on 2026-12-09 (mcp 2.3.0, httpx2 2.18.1, Python 3.15.2).
Recheck after a version bump.

- `mcp/server/mcpserver/tools/base.py` `Tool.run`: a `ToolError` keeps its text after
  "Error executing tool <name>: "; any other exception becomes `UnexpectedToolError` with
  only "Error executing tool <name>", text kept server-side. So the alias survives only for
  exceptions the server wraps itself.
- `utilities/func_metadata.py`: sync tools run via `anyio.to_thread.run_sync`, so tool calls
  can run concurrently; shared state in `gmail.Session` needs its lock.
- httpx2 resolves `..` segments in a URL path built by f-string (dot segments removed),
  and merges `params=` over a query smuggled into the path.
- Python 3.15 `email` with `policy.SMTP` raises `ValueError` ("Header values may not contain
  linefeed or carriage return characters") for \x0b \x0c \x1c \x85   in a header, but
  passes \x00 through.
- `secrets.compare_digest` raises `TypeError` on non-ASCII `str` input.
- `bytes.decode("idna", errors="replace")` raises `UnicodeError`, not `LookupError`.
- Licences of the 46 locked packages were all permissive (MIT, BSD, Apache-2.0, PSF, MIT-0)
  as read from installed METADATA on that date.
- Secret scan: `betterleaks dir <path> --redact --no-banner`, one path at a time to skip `.venv`.
