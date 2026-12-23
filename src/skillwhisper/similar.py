"""Find skills that repeat another one. It only reads: what to do about them is up to the user."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path

from skillwhisper.scanner import FRONTMATTER_RE, READ_ONLY_SOURCES, Skill, parse_frontmatter
from skillwhisper.suggest import Stems, by_stem, hit, words

COPY, SAME_NAME, SIMILAR = "copy", "same-name", "similar"
# Share of the description words that both skills must have in common. Between 0.5 and 0.6, skills
# that only follow the same template or belong to the same product start to appear.
MIN_ALIKE = 0.6
MIN_WORDS = 5  # shorter descriptions are too vague to compare: "Deploy the app"


@dataclass(frozen=True)
class Finding:
    kind: str
    # share of description words in common (the lowest pair when there are several), or None when
    # the descriptions are too short to tell or in an alphabet that is not compared
    alike: float | None
    skills: list[Skill]


def _content(skill: Skill) -> str | None:
    """What the SKILL.md says apart from its tags, or None if it cannot be read."""
    try:
        raw = Path(skill.path).read_bytes()
    except OSError:  # deleted since the last scan
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:  # replacing the bad bytes would make different files look equal
        return raw.hex()
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    data, _ = parse_frontmatter(text)
    match = FRONTMATTER_RE.match(text)
    if data is None or match is None:
        return text.strip()
    meta = data.get("metadata")
    if isinstance(meta, dict):
        meta.pop("tags", None)
        if not meta:
            del data["metadata"]
    return f"{data!r}\n{text[match.end() :].strip()}"


def _alike(a: Stems, b: Stems) -> float:
    total = _size(a) + _size(b)
    shared = [(w, b) for stem in a.keys() & b.keys() for w in a[stem]]
    shared += [(w, a) for stem in a.keys() & b.keys() for w in b[stem]]
    return sum(hit(w, other) for w, other in shared) / total if total else 0.0


def _size(stems: Stems) -> int:
    return sum(map(len, stems.values()))


def _lowest(skills: list[Skill], stems: dict[str, Stems]) -> float | None:
    """How alike the descriptions of a group are, from the pair that differs most."""
    if len({s.description for s in skills}) == 1:
        return 1.0
    if any(_size(stems[s.id]) < MIN_WORDS for s in skills):
        return None
    return min(_alike(stems[a.id], stems[b.id]) for a, b in combinations(skills, 2))


def _worth_reporting(skills: list[Skill]) -> bool:
    """Repeated skills the user can do something about: at least one is theirs to edit."""
    return len(skills) > 1 and any(s.source not in READ_ONLY_SOURCES for s in skills)


def _grouped(skills: list[Skill], keys: Iterable[str]) -> list[list[Skill]]:
    groups: dict[str, list[Skill]] = {}
    for s, key in zip(skills, keys, strict=True):
        groups.setdefault(key, []).append(s)
    return [g for g in groups.values() if _worth_reporting(g)]


def find_similar(skills: list[Skill]) -> list[Finding]:
    """Copies first, then skills that share a name, then different names that say the same."""
    stems = {s.id: by_stem(words(s.description)) for s in skills}
    copies: list[Finding] = []
    same_name: list[Finding] = []
    for group in _grouped(skills, [s.name for s in skills]):
        read = [(s, text) for s in group if (text := _content(s)) is not None]
        present, content = [s for s, _ in read], [text for _, text in read]
        copies += [Finding(COPY, 1.0, same) for same in _grouped(present, content)]
        if _worth_reporting(present) and len(set(content)) > 1:
            same_name.append(Finding(SAME_NAME, _lowest(present, stems), present))

    # one pair per two names: copies of the same skill would repeat it
    best: dict[tuple[str, str], tuple[float, Finding]] = {}
    comparable = [s for s in skills if _size(stems[s.id]) >= MIN_WORDS and Path(s.path).is_file()]
    for a, b in combinations(comparable, 2):
        if a.name == b.name or not _worth_reporting([a, b]):
            continue
        alike = _alike(stems[a.id], stems[b.id])
        names = (min(a.name, b.name), max(a.name, b.name))
        if alike >= MIN_ALIKE and (names not in best or alike > best[names][0]):
            best[names] = (alike, Finding(SIMILAR, alike, [a, b]))
    similar = [f for _, f in sorted(best.values(), key=lambda x: -x[0])]
    return [*copies, *same_name, *similar]
