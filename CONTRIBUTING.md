# Contributing

gmail-mcp is a one-person project, and its development has stopped: see the
[README](README.md). Reports of vulnerabilities are still welcome until the repository is
archived, with no promised response time.

## Before you open anything

- **A vulnerability** goes through private reporting, not an issue: see
  [SECURITY.md](SECURITY.md).
- **Never paste mail, tokens or client secrets** into an issue or a pull request. Describe a
  message's shape instead: its headers, its parts and their sizes.
- **A new tool, scope or opt-in** changes what the server can do with someone's mailbox.
  Open an issue to discuss it first. The rules the server keeps are listed under
  "Invariants" in [CLAUDE.md](CLAUDE.md), and the reasoning behind them is in
  [docs/design/](docs/design/).

## Making a change

You need [uv](https://docs.astral.sh/uv/), which installs Python 3.15 for the project.

```bash
uv sync --locked
```

```bash
uv run pytest
```

```bash
uv run ruff check . && uv run ruff format --check .
```

```bash
uv run ty check src
```

The tests use a fake Google endpoint and an in-memory keyring, so they need no network, no
Google account and no Keychain.

- **Tests come with the change.** New behaviour has a test, and a bug fix has one that failed
  before it.
- **Dependencies are pinned to exact versions.** Adding or moving one follows
  [Updating the pinned dependencies](#updating-the-pinned-dependencies) below,
  including reading its licence.
- **Commits follow [Conventional Commits](https://www.conventionalcommits.org/)**, in the
  imperative, one concern each: `fix(send): refuse an empty subject`.
- **User-facing changes get a line under Unreleased** in [CHANGELOG.md](CHANGELOG.md), in
  the same commit.
- **Docs and messages are in British English**, with dates as `YYYY-MM-DD`.

## Updating the pinned dependencies

Every dependency is pinned to an exact version in `pyproject.toml`, including the build
backend `uv_build`, and `uv.lock` pins the rest with hashes. To move one:

1. Read the new version's release notes, and its licence from its own metadata or LICENSE
   file.
2. Change its pin in `pyproject.toml`. For a package that is only in `uv.lock`, skip this
   step and pass `--upgrade-package <name>` to `uv lock` instead.
3. Update the lockfile, then run the tests and checks:

```bash
cd /path/to/gmail-mcp && uv lock && uv sync --locked && uv run pytest && uv run ruff check . && uv run ruff format --check . && uv run ty check src
```

uv itself is pinned in the `Dockerfile` and in `.github/workflows/ci.yml`: move both with
`uv_build`, and replace the workflow's checksum with the new release's. The workflow also pins
each action's commit.

`uv tree --outdated` lists the packages with newer releases. After the update, run
`gmail-mcp remote deploy` again for each deployed mailbox, and restart Claude Code sessions in
the mail folder, so each server runs the new code.

## How a pull request is reviewed

CI runs the tests, the lint, format and type checks and an image build on every pull request, and
`main` requires both jobs to pass. The maintainer reviews each pull request and merges it.
