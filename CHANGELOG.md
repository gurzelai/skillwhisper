# Changelog

## 1.2.0 (2026-12-24)

- New: Skillwhisper can be installed as a Claude Code plugin, with one command and nothing else to set up but Python 3.10. `pipx` is still the way to have the command in your own terminal.
- `install` stops with an explanation when the plugin is enabled, and the plugin gives no hints while the hooks of `install` are in place, so that no hint appears twice.
- Security: with a `PYTHONPATH` that includes the current folder (`.`, or a trailing `:`), the hooks could run a Python file from the repository open in Claude Code. The hooks now ignore `PYTHONPATH`. Run `skillwhisper install` again to update an existing installation.

## 1.1.0 (2026-12-24)

- Fixed: plugin skills came from the whole marketplace catalog, so skills of plugins you never installed were listed as yours. Only installed plugins are scanned now, and the plugin name is shown, with `(disabled)` when it is switched off.
- Fixed: `search` with several words only matched the exact phrase. Now every word must appear, in any order, in the CLI and in the dashboard.
- Fixed: a cloned repository with three or more skills lost its "made by me" mark.
- Fixed: opening two skills quickly in the dashboard could show the text of the first one.
- Dashboard redesign: skills are grouped by the place where they work, with a summary of how many Claude cannot see from other projects. Arrow keys move through the list, and it works on narrow windows.
- Dashboard: the page no longer allows any inline script or style (stricter Content-Security-Policy).
- New: `scripts/make_demo.py` fills a folder with invented skills, to try Skillwhisper without touching your own.
- The session hook runs in the background and no longer delays the start of Claude Code. Run `skillwhisper install` again to update an existing installation.
- `suggest`: finds many more skills in short prompts. On a new evaluation set, recall on held-out skills goes from 46% to 73%, with precision going from 98% to 92%. One name word plus a supporting word is now enough, plurals of short words match, trigger phrases quoted in the description count, and a short prompt can match on the description alone. Long prompts need more evidence than before, and everyday words never count.
- New: `evals/`, labelled prompts with precision and recall, and a script to replay your own history locally. See CONTRIBUTING.
- New: `similar` reports skills copied into several places, skills that share a name with different content and skills whose descriptions say almost the same. It only informs: no file is changed.
- New: `--json` for `list` and `search`. An empty result says so instead of printing a bare header.

## 1.0.1 (2026-12-16)

- `suggest`: fewer false positives. The leading action word of a skill name (`analizar-`, `find-`) and a few everyday words (`nueva`, `cuenta`, `informe`...) no longer count as a name match; a skill word counts once however many prompt words resemble it; a multi-word name needs two matching words; the threshold is 5 (two name words, or one plus two description words); text inside `<tag>...</tag>` blocks is ignored and prompts of more than 80 distinct words (briefs, pasted text) never trigger a hint. Replaying 5,775 real prompts, hits dropped from about 1,800 to 30.

## 1.0.0 (2026-12-12)

- Scanner for global, project, claude.ai and plugin skills, with a JSON index.
- CLI: `scan`, `list`, `search`, `tag`, `untag`, `tags`, `promote`.
- Local dashboard on `127.0.0.1:8091` to browse skills and edit tags.
- `install` / `uninstall`: the `skillwhisper` skill and the Claude Code hooks, with a `settings.json` backup.
- Dashboard: tooltips, filters kept in the URL, sort options, empty state, inline tag rename, undo for tag edits, `/` to search.
- `--version` flag.
- `suggest`: one-line prompt hook that reminds you of a matching skill. It needs a name or tag match, so long prompts cannot trigger it on description words alone.
- Security: symlinked `SKILL.md` and `settings.json` (dotfile setups) stay symlinks when edited; `settings.json` keeps its permissions.
