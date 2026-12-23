# Skillwhisper

**Find, tag and resurface the Claude skills scattered across your machine.**

[![CI](https://github.com/gurzelai/skillwhisper/actions/workflows/ci.yml/badge.svg)](https://github.com/gurzelai/skillwhisper/actions)
[![PyPI](https://img.shields.io/pypi/v/skillwhisper)](https://pypi.org/project/skillwhisper/)
[![Python](https://img.shields.io/pypi/pyversions/skillwhisper)](https://pypi.org/project/skillwhisper/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

Skillwhisper indexes every [Claude skill](https://code.claude.com/docs/en/skills) on your machine (global, per-project, claude.ai and plugin skills), lets you tag and browse them from a CLI or a local dashboard, and suggests the relevant one inside Claude Code when your prompt matches it. Skills are never moved: the only thing Skillwhisper writes is a `tags` field in the skill's own frontmatter.

![Skillwhisper demo: search, tag and undo in the dashboard, then the hint inside a Claude session](https://raw.githubusercontent.com/gurzelai/skillwhisper/main/docs/demo.gif)

## Why

Claude Code loads project skills only when a session starts inside that project. A skill written for one repository is invisible from every other directory, so it is easy to rebuild something you already have. Existing skill managers solve discovery by moving skills into a central store, which breaks the project-local model. Skillwhisper leaves every skill where it is and builds an index on top.

## Features

| | |
|---|---|
| **Discovery** | Scans global skills, each project's `.claude/skills`, claude.ai-synced skills and the skills of your installed plugins. Nothing is copied or moved. |
| **Portable tags** | Tags are stored in the standard [`metadata`](https://agentskills.io/specification) field of `SKILL.md`, so they remain useful without Skillwhisper. |
| **Dashboard** | Local web UI to search, filter by tag, source or project, read a skill and edit its tags, with undo. No account, no network. |
| **In-session hints** | A `UserPromptSubmit` hook matches your prompt against skills from other projects and shows a one-line hint with the command to use it. |
| **Bundled skill** | A global `skillwhisper` skill lets any Claude session answer "do I already have a skill for this?". |

## Requirements

- Python 3.10 or later
- Linux or macOS
- [Claude Code](https://code.claude.com) (for the hooks and the bundled skill; the CLI and dashboard work on their own)

## Installation

**As a command**, for your terminal and for Claude:

```bash
pipx install skillwhisper
skillwhisper install
```

`install` adds the bundled skill to `~/.claude/skills/` and registers two hooks in `~/.claude/settings.json` (a backup is written first). It only touches its own entries. Run it again after upgrading to refresh them.

**As a Claude Code plugin**, only for Claude: the same skill and hooks, and the command for Claude to run ("open the Skillwhisper dashboard"). It needs `python3` 3.10 or later and Claude Code 2.1.275 or later:

```
/plugin install skillwhisper --marketplace gurzelai/skillwhisper
```

Choose one. To move from the command to the plugin, run `skillwhisper uninstall` first.

## Usage

```bash
skillwhisper dashboard                         # open http://127.0.0.1:8091
skillwhisper search invoice pdf                # skills with both words, in any order
skillwhisper list --tag finance                # filter by tag
skillwhisper similar                           # skills copied or written twice
skillwhisper tag analyze-vehicle shopping cars # add tags
skillwhisper promote analyze-vehicle           # make a project skill global (symlink)
```

| Command | Description |
|---|---|
| `scan [--root DIR] [--quiet]` | Rebuild the index. Runs automatically at session start and when the index is missing. |
| `list [--tag T] [--source S] [--untagged] [--problems] [--json]` | List skills, optionally filtered. `--problems` shows malformed `SKILL.md` files. |
| `search WORD... [--json]` | Find skills whose name, tags or description contain every word (accents and case are ignored). |
| `similar [--json]` | Report copied skills, skills that share a name and skills with almost the same description. Never changes a file. |
| `tags` | List all tags with their counts. |
| `tag SKILL TAG...` / `untag SKILL TAG...` | Add or remove tags, by skill name or index id. |
| `promote SKILL` | Make a project skill available globally through a symlink. |
| `dashboard [--port N] [--no-browser]` | Start the local dashboard (default port 8091). |
| `install` / `uninstall` | Add or remove the bundled skill and the hooks. |

### Tags

Tags are plain frontmatter, so any tool that reads `SKILL.md` can use them:

```yaml
---
name: analyze-vehicle
description: Decides whether a used vehicle is a good buy...
metadata:
  tags: "shopping, cars"
---
```

Tags are normalized to lowercase ASCII (`^[a-z0-9][a-z0-9-]*$`, up to 30 characters, up to 10 per skill). Tags on disk that break these rules are ignored when reading and dropped on the next edit, so they can never block you.

### Repeated skills

```
$ skillwhisper similar
release-notes: same content
  3f0c1b7a92de  project  mobile-app  /home/me/projects/mobile-app/.claude/skills/release-notes/SKILL.md
  a81d44e0c35b  project  web-app  /home/me/projects/web-app/.claude/skills/release-notes/SKILL.md
```

Tags do not count as a difference, and a promoted skill is not a duplicate: it is one file with a symlink. Skills of plugins and claude.ai appear only when they repeat one of yours. To keep a single copy of a skill you use in several projects, delete the others and run `skillwhisper promote`.

### Sources and read-only skills

| Source | Location | Tags |
|---|---|---|
| Global | `~/.claude/skills/` | editable |
| Project | `<project>/.claude/skills/` | editable |
| claude.ai | skills synced from claude.ai | read-only |
| Plugin | plugins you installed, including disabled ones | read-only |

Read-only skills (🔒 in the dashboard) are listed and searchable, but their files are never written, because a plugin update or a claude.ai sync would overwrite the change. A skill is also locked when its `SKILL.md` is malformed; `skillwhisper list --problems` explains why.

The **Only made by me** filter hides skills installed from elsewhere (plugins, `npx skills`, bulk copies) and keeps the ones you wrote.

### Configuration

| Setting | Effect |
|---|---|
| `SKILLWHISPER_SUGGEST=0` | Disable in-session hints without uninstalling. |
| `scan --root DIR` | Scan a custom project root instead of the defaults. |
| `~/.claude/skillwhisper/` | Index and hint error log. Safe to delete; it is rebuilt on the next scan. |

## How it works

```
disk ──▶ scanner ──▶ index.json ──┬──▶ CLI
                                  ├──▶ dashboard (view + edit tags)
                                  ├──▶ skillwhisper (global skill)
                                  └──▶ prompt hook (one-line hint)
```

1. **Scan.** Projects are discovered from `~/.claude.json` and common roots. Each `SKILL.md` frontmatter is parsed and the index is rebuilt from scratch and written atomically, so it never drifts from disk. Several hundred skills scan in under a second.
2. **Tag.** An edit rewrites only the `tags` line: the rest of the file is preserved byte for byte, the write is atomic, and it is refused if the file changed since the last scan.
3. **Hint.** A `SessionStart` hook refreshes the index in the background, so sessions start without waiting for it. A `UserPromptSubmit` hook scores the prompt against names, descriptions and tags using keyword matching, with no model call and no network, and suggests at most one skill the current session cannot already see.

See [docs/architecture.md](docs/architecture.md) for the full design.

## Design decisions

- **Skills stay where they are.** Project skills belong to their project; Skillwhisper reads them in place and edits nothing but tags.
- **Standard metadata over a sidecar database.** Tags travel with the skill and survive uninstalling the tool.
- **A rebuilt index instead of a database.** A JSON file regenerated on every scan is simpler than keeping a store in sync, and cannot go stale.
- **Hints are shown to the user.** Models often ignore hook-injected context, so the suggestion is displayed in the terminal as well as passed to Claude.
- **Keyword matching instead of an LLM.** Instant, free, offline and predictable.
- **One runtime dependency** (PyYAML).

## Security

- The dashboard binds to `127.0.0.1`, validates the `Host` and `Origin` headers, and requires a per-session token for every write. The browser never sends file paths, only index IDs.
- `SKILL.md` files from third parties are treated as untrusted input: terminal output is sanitized, YAML aliases are rejected and oversized frontmatter is refused.
- `install` and `uninstall` back up `~/.claude/settings.json` before changing it.

To report a vulnerability, see [SECURITY.md](SECURITY.md).

## Uninstall

```bash
skillwhisper uninstall
pipx uninstall skillwhisper
```

Tags remain in your `SKILL.md` files.

## Roadmap

- [ ] Support other agents that use `SKILL.md` (Codex, Gemini CLI, Cursor)
- [ ] Flag skills unused for months
- [ ] Windows support

Suggestions are welcome in [issues](https://github.com/gurzelai/skillwhisper/issues).

## Contributing

```bash
git clone https://github.com/gurzelai/skillwhisper && cd skillwhisper
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/mypy src
```

CI runs the test suite, ruff and mypy (strict) on Linux and macOS with Python 3.10 to 3.14. See [CONTRIBUTING.md](CONTRIBUTING.md) and the [changelog](CHANGELOG.md).

## License

[MIT](LICENSE). Skillwhisper is an independent project and is not affiliated with Anthropic.
