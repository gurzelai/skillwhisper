# Changelog

## 1.0.0 (2026-12-12)

- Scanner for global, project, claude.ai and plugin skills, with a JSON index.
- CLI: `scan`, `list`, `search`, `tag`, `untag`, `tags`, `promote`.
- Local dashboard on `127.0.0.1:8091` to browse skills and edit tags.
- `install` / `uninstall`: the `skillwhisper` skill and the Claude Code hooks, with a `settings.json` backup.
- Dashboard: tooltips, filters kept in the URL, sort options, empty state, inline tag rename, undo for tag edits, `/` to search.
- `--version` flag.
- `suggest`: one-line prompt hook that reminds you of a matching skill. It needs a name or tag match, so long prompts cannot trigger it on description words alone.
- Security: symlinked `SKILL.md` and `settings.json` (dotfile setups) stay symlinks when edited; `settings.json` keeps its permissions.
