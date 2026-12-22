---
name: skillwhisper
description: Use when the user asks whether they already have a skill for something ("do I have a skill for X?"), or before starting a long repetitive task that a skill from another project might cover. Also use for "tag my untagged skills" (propose tags for skills without any and run `skillwhisper tag` only after the user confirms).
---

# skillwhisper

Searches the user's skill index (built by `skillwhisper`) across all projects.

1. Run `skillwhisper search <word>`; also `skillwhisper list --untagged`, `skillwhisper tags`.
   - Every word must match, so start with one or two and add more only to narrow the results.
   - Before saying there is no such skill, try synonyms, and both English and the user's language.
2. Answer with the skill name, the project or plugin it comes from and what it does.
   A plugin marked `(disabled)` is installed but switched off: the user can enable it with `/plugin`.
3. A skill from another project is not visible in this session. Explain the options:
   - `cd <project> && claude` (work in that project);
   - `claude --add-dir <project>` (add it to this session);
   - `skillwhisper promote <skill>` (make it global; every global skill costs context in every session, so only for skills that are useful everywhere).

## Tagging mode ("tag my untagged skills")

1. Run `skillwhisper list --untagged`; read each skill's description.
2. Propose 1-3 lowercase tags per skill (`a-z`, digits, hyphens), reusing tags from `skillwhisper tags`.
3. Wait for the user to confirm. Only then run `skillwhisper tag <skill> <tag>...`.
