# Contributing

gmail-mcp is a one-person project. Issues and pull requests are welcome, and there is no
promised response time.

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
  "Updating the pinned dependencies" in the [README](README.md#updating-the-pinned-dependencies),
  including reading its licence.
- **Commits follow [Conventional Commits](https://www.conventionalcommits.org/)**, in the
  imperative, one concern each: `fix(send): refuse an empty subject`.
- **User-facing changes get a line under Unreleased** in [CHANGELOG.md](CHANGELOG.md), in
  the same commit.
- **Docs and messages are in British English**, with dates as `YYYY-MM-DD`.

## How a pull request is reviewed

CI runs the tests, the lint, format and type checks and an image build on every pull request, and
`main` requires both jobs to pass. The maintainer reviews each pull request and merges it.
