# Contributing

Thanks for helping. skillwhisper is deliberately small: a bug fix or a clear improvement is welcome; a big new feature is better discussed in an issue first.

## Setup

```bash
git clone https://github.com/gurzelai/skillwhisper && cd skillwhisper
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

## Before opening a pull request

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy src
.venv/bin/pytest
```

CI runs the same checks on Linux and macOS, Python 3.10 to 3.13.

## Rules of the project

- Skills are never moved: the tool only reads them and edits `metadata.tags`.
- One runtime dependency (PyYAML). Think twice before adding another.
- Every edge case you handle gets a test.
- Commit messages: `type: description` (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`).
