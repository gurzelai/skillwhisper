"""UserPromptSubmit hook: suggest a skill from another project that matches the prompt."""

from __future__ import annotations

import json
import os
import re
import shlex
import time
import traceback
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from skillwhisper.scanner import Skill, index_path, read_index
from skillwhisper.text import fold
from skillwhisper.wordlists import (
    ACTION_WORDS,
    EVERYDAY_WORDS,
    GENERIC_NAME_WORDS,
    STOPWORDS,
)

NAME_WEIGHT = 3
MAX_DESC_HITS = 3  # a long prompt must not reach the threshold on description words alone
MIN_WORD = 3
MAX_PROMPT_WORDS = 80  # longer prompts are briefs or pasted text: some word always matches
# A short request is mostly its topic, so one name word plus a hint of support is enough. A long
# one mentions many things in passing: two name words, or one plus three description words.
SHORT_PROMPT_WORDS = 12
SHORT_THRESHOLD, LONG_THRESHOLD = 4, 6
# Without a name word, a short prompt needs this many supporting words, or two that are at least
# this share of what it says.
MIN_SUPPORT = 3
MIN_COVERAGE = 0.4
GENERIC_DESC_SKILLS = 5  # a description word found in this many skills identifies none of them
OPEN_TAG = re.compile(r"<([a-z][\w-]*)\b[^<>]*>")
CLOSE_TAG = re.compile(r"</([a-z][\w-]*)>")
# trigger phrases: Use when I say "settle up"
QUOTED = re.compile(r'"([^"]*)"|“([^“”]*)”|«([^«»]*)»')
SENTENCE_END = re.compile(r"[.;:!?\n]")
NEGATION = re.compile(r"\b(?:not|never|no|nunca|unless|except|salvo|excepto)\b|n't\b")
SPANISH_INFINITIVE = re.compile(r"[a-z]{3,}(?:ar|er|ir)")  # analizar, preparar, buscar...
STEM = 5  # words are compared only when their first 5 letters match...
PREFIX_SHARE = 0.6  # ...and their shared start covers 60% of the longer word
SAFE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")  # SKILL.md may come from untrusted repos
SAFE_PATH = re.compile(
    r"[\w./@+:~ -]{1,300}"
)  # project paths end up in a shell command and in LLM context
STATE_MAX_AGE = 7 * 24 * 3600

Stems = dict[str, set[str]]


def _singular(word: str) -> str:
    """photos and photo, reseñas and reseña: stems alone miss plurals of short words."""
    plural = len(word) > MIN_WORD and word.endswith("s") and not word.endswith("ss")
    return word[:-1] if plural else word


def _tokens(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", fold(text)) if len(w) >= MIN_WORD]


def words(text: str) -> set[str]:
    return {_singular(w) for w in _tokens(text) if w not in STOPWORDS}


def _by_stem(found: Iterable[str]) -> Stems:
    groups: Stems = {}
    for w in found:
        groups.setdefault(w[:STEM], set()).add(w)
    return groups


def _close(a: str, b: str) -> bool:
    """Same stem and a shared start long enough: invoice/invoices yes, install/instagram no."""
    return len(os.path.commonprefix([a, b])) >= PREFIX_SHARE * max(len(a), len(b))


def _hit(word: str, groups: Stems) -> bool:
    return any(_close(word, w) for w in groups.get(word[:STEM], ()))


EVERYDAY = _by_stem(map(_singular, EVERYDAY_WORDS))
GENERIC_NAMES = GENERIC_NAME_WORDS | frozenset(map(_singular, GENERIC_NAME_WORDS))


def _without_tag_blocks(text: str) -> str:
    """Drop <system-reminder>...</system-reminder> and pasted markup.

    One pass over the text: a regex with a back-reference takes seconds on pasted HTML with
    thousands of tags that never close."""
    closes: dict[str, list[tuple[int, int]]] = {}
    for m in CLOSE_TAG.finditer(text):
        closes.setdefault(m[1], []).append(m.span())
    kept, pos = [], 0
    for m in OPEN_TAG.finditer(text):
        ends = closes.get(m[1], [])
        i = bisect_left(ends, (m.end(), 0))
        if m.start() >= pos and i < len(ends):
            kept.append(text[pos : m.start()])
            pos = ends[i][1]
    return " ".join([*kept, text[pos:]])


def _read_description(description: str) -> tuple[str, list[str]]:
    """The description and the phrases it quotes, both without the quotes of a sentence that
    says when not to use the skill."""
    kept: list[str] = []
    phrases: list[str] = []
    before, pos = "", 0  # before: the current sentence so far, without its quotes
    for m in QUOTED.finditer(description):
        text = description[pos : m.start()]
        before = SENTENCE_END.split(before + text)[-1]
        kept.append(text)
        pos = m.end()
        if not NEGATION.search(before.lower()):
            phrases.append(m[1] or m[2] or m[3] or "")
            kept.append(phrases[-1])
    return " ".join([*kept, description[pos:]]), phrases


@dataclass(frozen=True)
class Prompt:
    words: set[str]
    stems: Stems
    all_stems: Stems  # stopwords included: "make" and "hacer" are also the action of a skill

    @classmethod
    def parse(cls, text: str) -> Prompt:
        text = _without_tag_blocks(text)
        found = words(text)
        return cls(found, _by_stem(found), _by_stem(map(_singular, _tokens(text))))


def _key_words(skill: Skill) -> tuple[set[str], str | None]:
    """Name and tag words that identify the skill, and the leading action word of its name.

    The action (analizar-bicicleta, find-grants) fits any skill of the same kind, so it only
    supports other matches."""
    parts = re.findall(r"[a-z0-9]+", fold(skill.name))
    action = None
    if len(parts) > 1 and (SPANISH_INFINITIVE.fullmatch(parts[0]) or parts[0] in ACTION_WORDS):
        action, parts = _singular(parts[0]), parts[1:]
    name = {_singular(w) for w in parts if len(w) >= MIN_WORD and w not in GENERIC_NAMES}
    tags = {w for w in words(" ".join(skill.tags)) if w not in GENERIC_NAMES}
    return name | tags, action


def generic_stems(skills: list[Skill]) -> frozenset[str]:
    """Description words (by stem) that appear in so many skills that they tell none apart."""
    count: Counter[str] = Counter()
    for s in skills:
        count.update({w[:STEM] for w in words(s.description)})
    return frozenset(stem for stem, n in count.items() if n >= GENERIC_DESC_SKILLS)


def _desc_hits(prompt: Prompt, description: str, own: Stems, generic: frozenset[str]) -> int:
    """Description words found in the prompt. Forms of one word (search, searching) count once,
    and words already in the name do not count again."""
    return len(
        {
            w[:STEM]
            for w in words(description)
            if _hit(w, prompt.stems)
            and w[:STEM] not in generic
            and not w.isdigit()
            and not _hit(w, EVERYDAY)
            and not _hit(w, own)
        }
    )


def _says_trigger(prompt: Prompt, phrases: list[str]) -> bool:
    """True if the prompt has every word of a phrase quoted in the description."""
    for phrase in phrases:
        found = words(phrase)
        if (
            len(found) > 1
            and all(_hit(w, prompt.stems) for w in found)
            and not all(_hit(w, EVERYDAY) for w in found)
        ):
            return True
    return False


def score(prompt: Prompt, skill: Skill, generic: frozenset[str] = frozenset()) -> int:
    """How well the skill fits the prompt; 0 when it is not enough for a hint."""
    key, action = _key_words(skill)
    key_hits = sum(_hit(k, prompt.stems) for k in key)
    own = _by_stem(key | {action} if action else key)
    description, phrases = _read_description(skill.description)
    desc_hits = _desc_hits(prompt, description, own, generic)
    points = NAME_WEIGHT * key_hits + min(desc_hits, MAX_DESC_HITS)
    size = len(prompt.words)
    if size > SHORT_PROMPT_WORDS:
        # a lone word of a multi-word name (perfil, cuenta) is not the topic of a long prompt
        enough = key_hits >= min(2, len(key)) and key_hits > 0
        return points if enough and points >= LONG_THRESHOLD else 0
    if _says_trigger(prompt, phrases):
        return points + LONG_THRESHOLD
    acts = action is not None and _hit(action, prompt.all_stems)
    support = desc_hits + acts
    if key_hits:
        return points + acts if points + acts >= SHORT_THRESHOLD else 0
    enough = support >= MIN_SUPPORT or (support > 1 and support >= MIN_COVERAGE * size)
    return support if desc_hits and enough else 0


def invisible(skill: Skill, cwd: Path) -> bool:
    """True for project skills that Claude does not see from `cwd`."""
    if skill.source != "project" or not skill.project:
        return False
    project = Path(skill.project).resolve()
    return project != cwd and project not in cwd.parents


def best_match(skills: list[Skill], prompt: str, cwd: Path, seen: set[str]) -> Skill | None:
    asked = Prompt.parse(prompt)
    if not asked.words or len(asked.words) > MAX_PROMPT_WORDS:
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
        ):
            continue
        points = score(asked, s, generic)
        if points > (best[0] if best else 0) and Path(s.path).is_file():
            best = (points, s)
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
