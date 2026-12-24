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
| Plugin | `<installPath>/skills/*/SKILL.md` (or only the skills its marketplace entry declares) for each entry of `~/.claude/plugins/installed_plugins.json`, and `~/.claude/plugins/synced/*/*/skills/*/SKILL.md` | no, updates overwrite it |

Ignored: `.trash`, git and Claude Code worktrees, `node_modules`, `.venv` and symlinked directories, except direct entries of `~/.claude/skills`, where promoted skills live. `plugins/marketplaces` is never read: it holds the whole catalog of each marketplace, mostly plugins the user has not installed. Plugins switched off in `settings.json` are listed as disabled.

A global skill counts as installed from elsewhere, not made by you, when it has a `metadata.origin`, appears in the `npx skills` lock file or was saved in the same minute as two others. The last rule does not apply to project skills, because cloning a repository writes them all at once.

## Index

`~/.claude/skillwhisper/index.json` is rebuilt from scratch on every scan and written atomically (temp file, then rename), so it cannot go stale and a reader never sees a half-written file. It stores a hash of each `SKILL.md`. A `SessionStart` hook refreshes it.

## Tags

Tags are stored as a comma-separated string in `metadata.tags`, because the standard only allows string values. They are lowercased, stripped of accents and validated (`^[a-z0-9][a-z0-9-]*$`, at most 30 characters, at most 10 per skill). Tags on disk that break those rules are ignored when reading and dropped on the next edit.

Edits change only the `tags` line; the rest of the file is preserved byte for byte. An edit is refused when:

- the file changed since the scan (hash mismatch, HTTP 409);
- the frontmatter is broken or has a layout that cannot be edited safely;
- the skill comes from a plugin or claude.ai (HTTP 403).

Writes go through a temp file and a rename, and a symlinked `SKILL.md` stays a symlink.

## Repeated skills

`similar` reads the index and the `SKILL.md` files that share a name, and reports three things:

| Finding | Rule |
|---|---|
| `copy` | Same name and same content. Tags, line endings and outer blank lines do not count. |
| `same-name` | Same name, different content: a copy that drifted, or two unrelated skills. The share of common description words tells which; it is left out when a description is too short to compare. |
| `similar` | Different names whose descriptions share at least 60% of their words, compared by stem like the prompt hook does. |

Only the `SKILL.md` is compared, not the scripts next to it. A finding must include a global or project skill, because nothing can be done about two plugins that look alike. Descriptions of fewer than 5 meaningful words are not compared, and neither are two languages: a translated skill is not found. The 60% comes from 377 real skills, mostly from plugin catalogs: 19 of 70,876 pairs reach it, all of them variants of one skill (Android and iOS) or skills with the same job, while pairs that only share a template start to appear just above 50%.

## Dashboard

Binds to `127.0.0.1`. It checks the `Host` and `Origin` headers and requires a per-session token on every write, so another website cannot edit your tags. Repeated `Host`, `Origin` or token headers are refused, and a client that stalls is cut off after 10 seconds. The API accepts index IDs, never paths, and only the four files of `static/` are served, from a fixed list.

The page is plain HTML, CSS and JavaScript modules, with no build step and no external resources. The Content-Security-Policy forbids inline code, and `markdown.js` renders a `SKILL.md` by creating DOM nodes, never by parsing HTML, because the file may come from a third party. Tested in Chromium and Firefox; not tested in Safari.

## Hooks

- `SessionStart` refreshes the index. The hook is `async`, so it never delays the session; the first prompt may still use the previous index.
- `UserPromptSubmit` scores the prompt against skill names, descriptions and tags with plain keyword matching (no LLM, no network; see [Matching](#matching)) and suggests at most one skill that Claude cannot already see, once per session. It never blocks: failures are logged to `~/.claude/skillwhisper/errors.log` and the hook exits cleanly. Set `SKILLWHISPER_SUGGEST=0` to turn it off.
- Both run with `env -u PYTHONPATH`. Python imports from that variable first, so if it includes the current folder, a cloned repository could run code through the hook. `install` adds the prefix to hooks written by versions before 1.2.0.

### Matching

Every skill gets points from its own words, compared by stem so that plurals and verb forms match:

| Evidence | Points |
|---|---|
| A word of the name or a tag | 3 |
| A description word, unless it is an everyday word or appears in 5 or more skills | 1, up to 3 |
| The leading action of the name (`find-`, `analizar-`), in short prompts | 1 |
| A whole phrase that the description quotes ("settle up"), in short prompts | enough on its own |

A short prompt (up to 12 meaningful words) needs 4 points. Without a name word it needs three supporting words, or two that make up 40% of the prompt. A longer prompt mentions many things in passing, so it needs 6 points and, when the name has several words, two of them. Text inside `<tag>` blocks is ignored and prompts of more than 80 words never get a hint.

### Evaluation

`evals/` holds invented skills and labelled prompts in English and Spanish: direct requests, paraphrases, dictated messages, requests in the other language and many prompts that deserve no hint. The skills of `tune.yaml` and `validation.yaml` do not overlap, so the second file shows how the rules work on skills whose misses nobody looked at. It is still used to decide which changes to keep, so read its figures as a comparison between versions, not as an estimate for your own skills.

| | Precision | Recall |
|---|---|---|
| 1.0.1, validation | 97.6% | 45.6% |
| 1.1.0, validation | 91.7% | 73.3% |

Most of what is still missed is written in a different language from the skill (2 of 16 found), which keyword matching cannot solve. `tests/test_evals.py` fails if the numbers drop.

`install` and `uninstall` back up `~/.claude/settings.json` first and only add or remove their own entries.

## Claude Code plugin

The repository is also a plugin and the marketplace that lists it (`.claude-plugin/`). `hooks/hooks.json` declares the same two hooks as `install`, and a test keeps them equal.

- **Dependencies.** Claude Code does not install Python packages, so `vendor/` holds an unmodified copy of the pure Python part of PyYAML. Only `bin/skillwhisper` uses it; the package on PyPI does not include it.
- **Launcher.** `bin/skillwhisper` is a script, not `python -m`, which would import modules from the folder of the session: a cloned repository could then run code through the hook. It runs with `-I`, so `PYTHONPATH` cannot add that folder either.
- **With `install`.** Claude Code runs a plugin hook and a settings hook even when they are the same. `install` refuses to run while the plugin is enabled, and the plugin gives no hint while `settings.json` has a working hook of ours.
- **Releases.** `version` in `plugin.json` must match the package, and users get an update only when it changes.

## Code map

| Module | Role |
|---|---|
| `scanner.py` | Find and parse `SKILL.md` files, read and write the index |
| `store.py` | Load, refresh and search the index |
| `similar.py` | Find copied and very similar skills |
| `tags.py` | Validate tags and edit the frontmatter |
| `suggest.py`, `wordlists.py` | The prompt hook and the words it ignores |
| `dashboard.py`, `static/` | Local web UI |
| `install.py` | Hooks and bundled skill |
| `bin/`, `hooks/`, `vendor/`, `.claude-plugin/` | The Claude Code plugin |
| `cli.py` | Commands |

## Failure model

A broken skill never breaks the rest: it is listed as a problem, with the reason, and left untouched. Errors are shown in the scan output and the dashboard, never swallowed. Every edge case above has a test.
