---
name: claude-code-sandbox-settings
description: Claude Code settings facts read from the 2.1.334 binary's schema, for checking ADR 0002's sandboxed mail folder
metadata:
  type: reference
---

Read 2026-12-09 from the zod `describe(...)` strings in the Claude Code 2.1.334 binary
(`readlink -f ~/.local/bin/claude`; grep with Python, `grep -a -E` hits ugrep limits).
Volatile: recheck after an upgrade.

- `sandbox.network.allowedDomains`: "Merged with WebFetch(domain:…) allow rules and across
  settings sources". An empty list in one project is not an empty allowlist.
- `sandbox.network.deniedDomains`: always blocked, merged from all sources.
- `sandbox.network.strictAllowlist`: deny unlisted hosts instead of prompting; honoured only
  from user, managed or `--settings`, not project/local settings.
- `sandbox.autoAllowBashIfSandboxed`: default false in 2.1.334 (sandboxed commands still ask).
- `sandbox.allowAppleEvents`: off by default; needed for `open`/`osascript` from the sandbox,
  so those don't open URLs by default.
- Sandbox has built-in write protection for shell/tool/git config in and below the cwd
  (`.mcp.json`, `.claude.json`, rc files, `.git`). Whether `.claude/settings*.json` is in it:
  not confirmed.
- `permissions.defaultMode` only sets the starting mode. `permissions.disableAutoMode:
  "disable"` and `permissions.disableBypassPermissionsMode: "disable"` exist and turn modes off.
  Both sit in the binary's "restrictive" merge list (with `denyInsteadOfPrompting`,
  `blockReads/WritesOutsideWorkingDirectories`): "disable" from any source wins, so user
  settings can't undo a project's. Author's headless test 2026-12-09: project-scope settings
  held against `--permission-mode auto/bypassPermissions` and `--dangerously-skip-permissions`.
- Headless "This command requires approval" on a curl is the Bash permission prompt (no Bash
  allow rule), not the sandbox's per-host prompt. It can't show that a host is or isn't on
  the merged allowlist; nor can an interactive "curl still asks" check. Allow rules merge
  across sources too (a user-level `Bash(...)` allow skips the Bash prompt in the folder).
- `--strict-mcp-config` skips configured servers, but Claude in Chrome is set up on a separate
  path (`enableClaudeInChrome` into the dynamic config): don't accept "strict config replaces
  the deny list" without a tool listing.
- The desktop app adds servers the CLI doesn't (seen 2026-12-09: `easel`, from a desktop
  plugin), so a CLI tool listing doesn't clear the deny list for desktop sessions.
- `disableAllHooks`: disables hooks from settings files and plugins, and the status line.
- `disableClaudeAiConnectors` exists.
- `deniedMcpServers` / `allowedMcpServers`: described as enterprise lists; a project-file
  `deniedMcpServers` entry is mentioned as applying to non-organisation servers.
- `--restricted`: removes Bash and other code-running tools and WebFetch, ignores
  user/project/local settings files, refuses bypassPermissions; with `--strict-mcp-config`
  skips MCP servers outside `--mcp-config`.
- Subagent frontmatter can bring its own `mcpServers` (named in `allowedMcpServers`' text).

**How to apply:** when ADR 0002 or `docs/setup.md` changes, check each control it claims
against this list, then re-read the binary if the version moved.
