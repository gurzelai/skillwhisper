# Skillwhisper

**Find the Claude skills you forgot you wrote.**

[![CI](https://github.com/gurzelai/skillwhisper/actions/workflows/ci.yml/badge.svg)](https://github.com/gurzelai/skillwhisper/actions)
[![PyPI](https://img.shields.io/pypi/v/skillwhisper)](https://pypi.org/project/skillwhisper/)
[![Python](https://img.shields.io/pypi/pyversions/skillwhisper)](https://pypi.org/project/skillwhisper/)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

![Skillwhisper demo: search, tag and undo in the dashboard, then the hint inside a Claude session](https://raw.githubusercontent.com/gurzelai/skillwhisper/main/docs/demo.gif)

You write a [Claude skill](https://code.claude.com/docs/en/skills) because a task took you two hours and forty prompts, and you know you'll need it again. Three months later you need it again, and you do it all by hand. You forgot the skill existed.

Claude forgot too. **Project skills only load when Claude starts inside that project**, so from anywhere else they're invisible.

Skillwhisper finds every skill on your machine, lets you tag and browse them in a local dashboard, and whispers the right one to you right when you're about to need it.

## Features

- **Finds everything.** Scans your global skills, every project's `.claude/skills`, skills synced from claude.ai and plugin skills. Nothing is moved or copied.
- **Tags that travel with the skill.** Tags live in the skill's own `SKILL.md`, in the standard [`metadata`](https://agentskills.io/specification) field, so they work without skillwhisper.
- **Local dashboard.** Search, filter by tag or source, read any skill, add and remove tags. Runs on `127.0.0.1`, no account, no cloud.
- **Reminds you in Claude.** A `UserPromptSubmit` hook spots when your prompt matches a skill from another project and tells you in one line how to use it.
- **Ask Claude.** A global `skillwhisper` skill lets any session answer "do I have a skill for this?".

## Quick start

```bash
pipx install skillwhisper
skillwhisper install      # adds the skillwhisper skill and the hooks (backs up settings.json first)
skillwhisper dashboard    # opens http://127.0.0.1:8091
```

```bash
skillwhisper list --tag finance
skillwhisper search "invoice"
skillwhisper tag analyze-vehicle shopping cars
skillwhisper promote analyze-vehicle   # make a project skill global (symlink)
```

Tags are plain frontmatter:

```yaml
---
name: analyze-vehicle
description: Decides whether a used vehicle is a good buy...
metadata:
  tags: "shopping, cars"
---
```

## Sources, tags and the 🔒

Skillwhisper sorts skills by where they live:

| Source | Where | Tags |
|---|---|---|
| **Global** | `~/.claude/skills/` | editable |
| **Project** | `<project>/.claude/skills/` | editable |
| **claude.ai** | skills synced from claude.ai | 🔒 read-only |
| **Plugin** | installed by a Claude Code plugin | 🔒 read-only |

**What a tag is.** A tag is a word you choose (`finance`, `video`…) to group skills. It is *not* a Skillwhisper database entry and not a Claude feature: it is written into the skill's own `SKILL.md`, in the standard `metadata.tags` field. If you uninstall Skillwhisper, the tags stay with the skill, and anything that reads `SKILL.md` can use them.

**What the 🔒 means.** The skill is listed and searchable, but Skillwhisper won't write to its file. That happens in two cases:

- **It is managed elsewhere** (plugin and claude.ai skills). The next plugin update or sync would overwrite your tag, so editing is pointless. To tag one, copy it into your own skills first.
- **Its `SKILL.md` is broken** (invalid YAML, missing `name` or `description`). Fix the file and rescan; the lock goes away. `skillwhisper list --problems` shows what is wrong.

The ★ **Only made by me** filter hides skills you installed from others (plugins, `npx skills`…) and keeps the ones you wrote.

## How it works

```
disk ──▶ scanner ──▶ index.json ──┬──▶ CLI
                                  ├──▶ dashboard (view + edit tags)
                                  ├──▶ skillwhisper (global skill)
                                  └──▶ prompt hook (one-line nudge)
```

1. **Scan.** Walks known roots, parses each `SKILL.md` frontmatter and writes an index. It's rebuilt from scratch every time, so it never goes stale. Hundreds of skills scan in under a second.
2. **Tag.** Edits only the `tags` line of a skill. The rest of the file stays byte-for-byte identical, writes are atomic, and edits are refused if the file changed since the scan.
3. **Remind.** A `SessionStart` hook refreshes the index. A `UserPromptSubmit` hook scores your prompt against names, descriptions and tags, with plain keyword matching, no LLM call and no network, and suggests at most one skill Claude can't already see.

## Design decisions

- **Skills stay where they are.** Other managers move skills into a central store. Project skills belong to their project, so Skillwhisper only reads them, and edits nothing but tags.
- **Tags in the standard `metadata` field.** No new format and no sidecar database to lose.
- **No database, no server process.** A JSON index rebuilt in under a second is simpler and can't drift.
- **The nudge is for you, not just for Claude.** Models often ignore hook-injected context, so the suggestion is shown to the user.
- **One runtime dependency** (PyYAML).

## Safety

- Plugin and claude.ai skills are read-only (the 🔒 in the dashboard), since updates overwrite them.
- The dashboard binds to `127.0.0.1`, checks `Host` and `Origin`, and requires a per-session token for writes. The browser never sends file paths, only index IDs.
- `install` and `uninstall` back up `~/.claude/settings.json` and only touch their own entries.

## Roadmap

- [ ] Other agents that use `SKILL.md` (Codex, Gemini CLI, Cursor…)
- [ ] Spot duplicate and similar skills
- [ ] Flag skills you haven't used in months
- [ ] Windows support

Ideas and votes welcome in [issues](https://github.com/gurzelai/skillwhisper/issues).

## Development

```bash
git clone https://github.com/gurzelai/skillwhisper && cd skillwhisper
python3 -m venv .venv && .venv/bin/pip install -e ".[dev]"
.venv/bin/pytest        # 100+ tests, ~93% line coverage
.venv/bin/ruff check . && .venv/bin/mypy src
```

CI runs tests, ruff and mypy on Linux and macOS, Python 3.10–3.13.

## License

MIT

Skillwhisper is an independent project and is not affiliated with Anthropic.
