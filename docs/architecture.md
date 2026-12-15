# Architecture

Skillwhisper reads `SKILL.md` files, builds a JSON index and serves it through a CLI, a local dashboard, a global skill and a prompt hook. It never moves a skill; the only thing it writes is the `metadata.tags` line of a skill's frontmatter.

```
disk ──▶ scanner ──▶ index.json ──┬──▶ CLI
                                  ├──▶ dashboard (view + edit tags)
                                  ├──▶ skillwhisper (global skill)
                                  └──▶ prompt hook (one-line nudge)
```

## Scanner

| Source | Path | Editable |
|---|---|---|
| Global | `~/.claude/skills/*/SKILL.md` | yes |
| Project | `<project>/.claude/skills/*/SKILL.md`, for projects listed in `~/.claude.json`, common roots and `--root` | yes |
| claude.ai | `~/.claude/skills/synced/**/SKILL.md` | no, sync overwrites it |
| Plugin | `~/.claude/plugins/marketplaces/**/SKILL.md` | no, updates overwrite it |

Ignored: `.trash`, git and Claude Code worktrees, `node_modules`, `.venv`, `plugins/cache` (duplicates) and symlinked directories, except direct entries of `~/.claude/skills`, where promoted skills live.

## Index

`~/.claude/skillwhisper/index.json` is rebuilt from scratch on every scan and written atomically (temp file, then rename), so it cannot go stale and a reader never sees a half-written file. It stores a hash of each `SKILL.md`. A `SessionStart` hook refreshes it.

## Tags

Tags are stored as a comma-separated string in `metadata.tags`, because the standard only allows string values. They are lowercased, stripped of accents and validated (`^[a-z0-9][a-z0-9-]*$`, at most 30 characters, at most 10 per skill). Tags on disk that break those rules are ignored when reading and dropped on the next edit.

Edits change only the `tags` line; the rest of the file is preserved byte for byte. An edit is refused when:

- the file changed since the scan (hash mismatch, HTTP 409);
- the frontmatter is broken or has a layout that cannot be edited safely;
- the skill comes from a plugin or claude.ai (HTTP 403).

Writes go through a temp file and a rename, and a symlinked `SKILL.md` stays a symlink.

## Dashboard

Binds to `127.0.0.1`. It checks the `Host` and `Origin` headers and requires a per-session token on every write, so another website cannot edit your tags. Repeated `Host`, `Origin` or token headers are refused, and a client that stalls is cut off after 10 seconds. The API accepts index IDs, never paths.

## Hooks

- `SessionStart` refreshes the index.
- `UserPromptSubmit` scores the prompt against skill names, descriptions and tags with plain keyword matching (no LLM, no network; it needs a match on the name or a tag, never on the leading action word of the name, and common words such as "error" or "test" never count as description matches; long prompts and `<tag>` blocks are ignored) and suggests at most one skill that Claude cannot already see, once per session. It never blocks: failures are logged to `~/.claude/skillwhisper/errors.log` and the hook exits cleanly. Set `SKILLWHISPER_SUGGEST=0` to turn it off.

`install` and `uninstall` back up `~/.claude/settings.json` first and only add or remove their own entries.

## Failure model

A broken skill never breaks the rest: it is listed as a problem, with the reason, and left untouched. Errors are shown in the scan output and the dashboard, never swallowed. Every edge case above has a test.
