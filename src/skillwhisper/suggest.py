"""UserPromptSubmit hook: suggest a skill from another project that matches the prompt."""

from __future__ import annotations

import json
import re
import shlex
import time
import traceback
from datetime import datetime
from pathlib import Path
from typing import Any

from skillwhisper.scanner import Skill, index_path, read_index

THRESHOLD = 4  # e.g. one name word plus one description word (a lone name word is not enough)
NAME_WEIGHT, DESC_WEIGHT = 3, 1
MIN_WORD = 3
STEM = 5  # shortcut: compare the first 5 letters so invoice/invoices match; upgrade if noisy
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")  # SKILL.md may come from untrusted repos
SAFE_PATH = re.compile(
    r"[\w./@+:~ -]{1,300}"
)  # project paths end up in a shell command and in LLM context
STATE_MAX_AGE = 7 * 24 * 3600
STOPWORDS = set(
    """
    the and for with that this from have has are was you your can could would should about
    into what when where which how not but all any need want make use using please help let
    get just like some more than then them they will also que los las una uno unos unas con
    por para como pero mas del esta este esto esos esas cual cuando donde quiero necesito
    hacer puedes puedo tengo tiene sobre entre
    """.split()  # noqa: SIM905
)


def _fold(text: str) -> str:
    from skillwhisper.cli import fold

    return fold(text)


def stems(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", _fold(text))
    return {w[:STEM] for w in words if len(w) >= MIN_WORD and w not in STOPWORDS}


def score(prompt: set[str], skill: Skill) -> int:
    strong = stems(skill.name) | stems(" ".join(skill.tags))
    weak = stems(skill.description)
    return sum(NAME_WEIGHT if w in strong else DESC_WEIGHT for w in prompt if w in strong | weak)


def invisible(skill: Skill, cwd: Path) -> bool:
    """True for project skills that Claude does not see from `cwd`."""
    if skill.source != "project" or not skill.project:
        return False
    project = Path(skill.project).resolve()
    return project != cwd and project not in cwd.parents


def best_match(skills: list[Skill], prompt: str, cwd: Path, seen: set[str]) -> Skill | None:
    words = stems(prompt)
    best: tuple[int, Skill] | None = None
    for s in skills:
        if (
            s.id in seen
            or s.problems
            or not SAFE_NAME.fullmatch(str(s.name))
            or (s.project and not SAFE_PATH.fullmatch(s.project))
            or not invisible(s, cwd)
            or not Path(s.path).is_file()
        ):
            continue
        sc = score(words, s)
        if sc >= THRESHOLD and (best is None or sc > best[0]):
            best = (sc, s)
    return best[1] if best else None


def _state_file(home: Path, session_id: str) -> Path:
    safe = re.sub(r"[^A-Za-z0-9_-]", "_", session_id)[:100] or "unknown"
    return home / ".claude" / "skillwhisper" / "suggested" / f"{safe}.json"


def _load_seen(path: Path) -> set[str]:
    try:
        return set(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def _save_seen(path: Path, seen: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sorted(seen)), encoding="utf-8")
    cutoff = time.time() - STATE_MAX_AGE
    for old in path.parent.glob("*.json"):
        if old.stat().st_mtime < cutoff:
            old.unlink(missing_ok=True)


def build_output(skill: Skill) -> dict[str, Any]:
    project = "".join(c for c in skill.project or "" if c.isprintable())
    name = skill.name  # validated by SAFE_NAME in best_match
    cmd = f"claude --add-dir {shlex.quote(project)} {shlex.quote('/' + name)}"
    line = f'💡 You have the skill "{name}" in {Path(project).name} — use it with: {cmd}'
    context = (
        f'The user has a skill "{name}" in another project (path: {json.dumps(project)}) '
        f"that may fit this request. Mention it briefly; it can be used with: {cmd}"
    )
    return {
        "systemMessage": line,
        "hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": context},
    }


def run(home: Path, stdin_text: str, env_flag: str | None) -> dict[str, Any] | None:
    if env_flag == "0":
        return None
    data = json.loads(stdin_text)
    prompt, cwd, session = data["prompt"], Path(data["cwd"]).resolve(), str(data["session_id"])
    try:
        skills = read_index(index_path(home))
    except FileNotFoundError:
        return None
    state = _state_file(home, session)
    seen = _load_seen(state)
    match = best_match(skills, prompt, cwd, seen)
    if match is None:
        return None
    _save_seen(state, seen | {match.id})
    return build_output(match)


def log_error(home: Path) -> None:
    try:
        log = home / ".claude" / "skillwhisper" / "errors.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as fh:
            fh.write(f"{datetime.now().isoformat(timespec='seconds')} suggest\n")
            fh.write(traceback.format_exc())
    except OSError:
        pass  # nothing more we can do; the hook must never fail
