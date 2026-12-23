# Contributing

Thanks for helping. Skillwhisper is deliberately small: a bug fix or a clear improvement is welcome; a big new feature is better discussed in an issue first.

## Setup

```bash
git clone https://github.com/gurzelai/skillwhisper && cd skillwhisper
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
```

## Before opening a pull request

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest
```

CI runs the same checks on Linux and macOS, Python 3.10 to 3.14.

## Changing the dashboard

```bash
.venv/bin/python scripts/make_demo.py /tmp/skillwhisper-demo   # invented skills, one of every case
SKILLWHISPER_HOME=/tmp/skillwhisper-demo .venv/bin/skillwhisper dashboard
```

There is no build step: edit `src/skillwhisper/static/` and reload. Check both colour schemes, a narrow window and the keyboard.

## Changing the prompt hint

```bash
.venv/bin/python evals/evaluate.py --misses   # precision and recall on labelled prompts
.venv/bin/python evals/replay.py              # hints in your own Claude Code history, local only
```

Adjust the rules with the misses of `evals/tune.yaml` and keep the change only if `evals/validation.yaml` improves too. The misses of the validation file are never printed, so that it stays a fair test. Add only invented prompts: never paste real ones.

## Changing the plugin

```bash
claude plugin validate . --strict
claude --plugin-dir .   # a session with the plugin of this folder
```

## Rules of the project

- Skills are never moved: the tool only reads them and edits `metadata.tags`.
- One runtime dependency (PyYAML). Think twice before adding another.
- Every edge case you handle gets a test.
- Commit messages: `type: description` (`feat`, `fix`, `docs`, `test`, `refactor`, `chore`).
