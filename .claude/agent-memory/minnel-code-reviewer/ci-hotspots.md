---
name: ci-hotspots
description: What to recheck when .github/workflows/ci.yml or its pins change - action SHAs, uv's checksum in setup-uv, Linux wheels, no container to rehearse in
metadata:
  type: project
---

First review of `.github/workflows/ci.yml` on 2026-12-10 (commit 0b87c08, unpushed, never run on
GitHub). Recheck each against the current file.

- **Action pins**: verify a SHA against its tag with
  `gh api repos/OWNER/REPO/git/ref/tags/TAG --jq '.object | "\(.type) \(.sha)"'`. A type of
  `tag` is an annotated tag: dereference it before comparing. On 2026-12-10 checkout v7.0.1 and
  setup-uv v10.4.2 were both lightweight and matched. Read `action.yml` at the SHA
  (`contents/action.yml?ref=<sha>`) for the inputs; both run on node24.
- **uv's checksum**: setup-uv bundles `src/download/checksum/known-checksums.json`. A uv version
  newer than the action's newest bundled entry is checked only against the manifest fetched at
  run time from the same mirror as the archive (`validateChecksum` in `checksum.ts`). v10.4.2
  bundles up to 0.13.12, so 0.13.13 was not bundled (grep with `-F`: the dots match
  `0.13.1x` otherwise). Since 974218c (2026-12-10) ci.yml sets `checksum:` and
  `require-checksums: true`. With both, `getIntrinsicChecksum` in `download-version.ts` takes
  the input over the bundled table, requires `^[a-f0-9]{64}$` (lowercase, no `sha256:`
  prefix) and `validateChecksum` compares the archive to it alone; the manifest's value is
  ignored. The same code is in `dist/setup/index.cjs`, which is what runs. When the uv pin
  moves, compare `checksum:` with the `digest` of `uv-x86_64-unknown-linux-gnu.tar.gz` from
  `gh api repos/astral-sh/uv/releases/tags/<version>`; a stale value fails the run rather
  than passing unchecked. The Dockerfile pins the same uv by image digest.
- **uv version in three places**: Dockerfile, `uv_build` in pyproject.toml, ci.yml. README's
  "Updating the pinned dependencies" names all three since 974218c, but not where the
  checksum comes from; the comment in ci.yml names the asset.
- **Concurrency**: `cancel-in-progress` takes an expression and the `github` context is
  available in `concurrency`. With it false on `main`, a newer queued run still replaces an
  older queued one in the same group; only the running one is spared.
- **Linux**: no code in `src/gmail_mcp/` or `tests/` branches on platform; `keyring` is only a
  default argument in `store.py` and conftest's `no_real_keychain` patches its three
  functions, so no backend is resolved. uv.lock is universal and holds cp315 manylinux x86_64
  wheels for cffi, cryptography, pydantic-core, rpds-py and ruff; uv 0.13.13 lists
  cpython-3.15.2-linux-x86_64-gnu. If a test starts calling `keyring.get_keyring()` or a real
  backend, Linux fails where macOS passes.
- **No rehearsal**: Docker and Podman are installed but their daemons were not running, and
  actionlint and zizmor are not installed, so the Linux run was reasoned, not executed. Say so
  in the report until the workflow has a green run to cite.

**Why:** the invariant "Third-party code and dependencies are pinned to a reviewed version or
commit" now covers actions and the uv binary CI downloads, not only Python packages.
**How to apply:** start any review touching `.github/`, the Dockerfile's uv line or `uv_build`
here. Related: [[review-hotspots]].
