"""UserPromptSubmit hook: suggest a skill from another project that matches the prompt."""

from __future__ import annotations

import json
import os
import re
import shlex
import time
import traceback
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

from skillwhisper.scanner import Skill, index_path, read_index
from skillwhisper.text import fold

THRESHOLD = 5  # two name words, or one name word plus two description words
NAME_WEIGHT, DESC_WEIGHT = 3, 1
MAX_DESC_HITS = 2  # a long prompt must not reach the threshold on description words alone
MIN_WORD = 3
MAX_PROMPT_WORDS = 80  # longer prompts are briefs or pasted text: some word always matches
GENERIC_DESC_SKILLS = 5  # a description word found in this many skills identifies none of them
TAG_BLOCK = re.compile(r"<([a-z][\w-]*)\b[^>]*>.*?</\1>", re.DOTALL)  # <system-reminder>, pastes
SPANISH_INFINITIVE = re.compile(r"[a-z]{3,}(?:ar|er|ir)")  # analizar, preparar, buscar...
GENERIC_NAME_WORDS = frozenset(  # too common in everyday prompts to identify a skill
    """
    nueva nuevo nuevas nuevos cuenta cuentas informe informes resumen resumenes datos tema
    new account accounts report reports summary tool tools helper
    """.split()  # noqa: SIM905
)
ACTION_WORDS = frozenset(  # English verbs that start skill names (find-grants, run-tests)
    """
    analyze audit build check create find fix generate get make parse review run search send
    summarize update validate write
    """.split()  # noqa: SIM905
)
STEM = 5  # words are compared only when their first 5 letters match...
PREFIX_SHARE = 0.6  # ...and their shared start covers 60% of the longer word
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")  # SKILL.md may come from untrusted repos
SAFE_PATH = re.compile(
    r"[\w./@+:~ -]{1,300}"
)  # project paths end up in a shell command and in LLM context
STATE_MAX_AGE = 7 * 24 * 3600
# Words that show up in almost every long skill description (and in pasted logs and code
# reviews): they never count as a description match.
GENERIC_DESC_WORDS = frozenset(
    """
    error errors test tests new create data order query services service handling handle
    code file files add run set get use used based work project user users build check
    """.split()  # noqa: SIM905
)
STOPWORDS = set(
    """
    the and for with that this from have has are was you your can could would should about
    into what when where which how not but all any need want make use using please help let
    get just like some more than then them they will also que los las una uno unos unas con
    por para como pero mas del esta este esto esos esas cual cuando donde quiero necesito
    hacer puedes puedo tengo tiene sobre entre
    """.split()  # noqa: SIM905
)


def words(text: str) -> set[str]:
    found = re.findall(r"[a-z0-9]+", fold(text))
    return {w for w in found if len(w) >= MIN_WORD and w not in STOPWORDS}


def _by_stem(text: str) -> dict[str, set[str]]:
    groups: dict[str, set[str]] = {}
    for w in words(text):
        groups.setdefault(w[:STEM], set()).add(w)
    return groups


def _close(a: str, b: str) -> bool:
    """Same stem and a shared start long enough: invoice/invoices yes, install/instagram no."""
    return len(os.path.commonprefix([a, b])) >= PREFIX_SHARE * max(len(a), len(b))


def _hit(word: str, groups: dict[str, set[str]]) -> bool:
    return any(_close(word, w) for w in groups.get(word[:STEM], ()))


def _key_words(skill: Skill) -> list[str]:
    """Name and tag words that identify the skill. The leading action word of a name
    (analizar-bicicleta, find-grants) is not one: it fits any skill of the same kind."""
    parts = re.findall(r"[a-z0-9]+", fold(skill.name))
    if len(parts) > 1 and (SPANISH_INFINITIVE.fullmatch(parts[0]) or parts[0] in ACTION_WORDS):
        parts = parts[1:]
    found = parts + sorted(words(" ".join(skill.tags)))
    return [w for w in found if len(w) >= MIN_WORD and w not in GENERIC_NAME_WORDS]


def generic_stems(skills: list[Skill]) -> frozenset[str]:
    """Description words (by stem) that appear in so many skills that they tell none apart."""
    count: Counter[str] = Counter()
    for s in skills:
        count.update({w[:STEM] for w in words(s.description)})
    return frozenset(stem for stem, n in count.items() if n >= GENERIC_DESC_SKILLS)


def score(prompt: set[str], skill: Skill, generic: frozenset[str] = frozenset()) -> int:
    """0 unless a prompt word matches a key name/tag word; description words only add up to a cap.

    Each word of the skill counts once, however many prompt words resemble it."""
    prompt_groups = _by_stem(" ".join(prompt))
    key = _key_words(skill)
    name_hits = sum(1 for k in set(key) if _hit(k, prompt_groups))
    if name_hits == 0 or (name_hits == 1 and len(set(key)) > 1):
        return 0  # a lone word of a multi-word name (perfil, cuenta) is not the skill's topic
    strong = _by_stem(" ".join(key))
    desc = words(skill.description) - set(key)
    desc_hits = {
        w
        for w in desc
        if w not in GENERIC_DESC_WORDS
        and w[:STEM] not in generic
        and not _hit(w, strong)
        and _hit(w, prompt_groups)
    }
    return NAME_WEIGHT * name_hits + DESC_WEIGHT * min(len(desc_hits), MAX_DESC_HITS)


def invisible(skill: Skill, cwd: Path) -> bool:
    """True for project skills that Claude does not see from `cwd`."""
    if skill.source != "project" or not skill.project:
        return False
    project = Path(skill.project).resolve()
    return project != cwd and project not in cwd.parents


def best_match(skills: list[Skill], prompt: str, cwd: Path, seen: set[str]) -> Skill | None:
    prompt_words = words(TAG_BLOCK.sub(" ", prompt))
    if not prompt_words or len(prompt_words) > MAX_PROMPT_WORDS:
        return None
    generic = generic_stems(skills)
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
        sc = score(prompt_words, s, generic)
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
    cmd = f"claude --add-dir {shlex.quote(project)}"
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
    except (FileNotFoundError, ValueError):
        return None  # no usable index yet: the SessionStart scan rebuilds it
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
