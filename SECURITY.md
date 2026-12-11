# Security policy

Skillwhisper runs only on your machine: the dashboard binds to `127.0.0.1`, checks the `Host` and `Origin` headers and needs a per-session token for every write. It only ever edits the `tags` line of a `SKILL.md`.

## Reporting a vulnerability

Please do **not** open a public issue. Use GitHub's private reporting instead: **Security → Report a vulnerability** on this repository. You will get an answer as soon as possible.

Things worth reporting: a way to make the dashboard write outside a skill's `tags` line, to reach it from another website, to run code through a crafted `SKILL.md`, or to make `install`/`uninstall` damage `~/.claude/settings.json`.
