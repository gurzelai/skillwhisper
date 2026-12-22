"""The skill index as the commands use it: load it, refresh it and look skills up."""

from __future__ import annotations

from pathlib import Path

from skillwhisper.scanner import (
    READ_ONLY_SOURCES,
    ScanResult,
    Skill,
    default_project_roots,
    index_path,
    read_index,
    read_index_extras,
    scan,
    write_index,
)
from skillwhisper.text import fold


def do_scan(home: Path, roots: list[Path] | None = None) -> ScanResult:
    explicit = roots is not None
    chosen = roots if roots is not None else default_project_roots(home)
    result = scan(home, chosen, explicit_roots=explicit)
    write_index(result, index_path(home), roots)  # only user-chosen roots are remembered
    return result


def rescan(home: Path) -> ScanResult:
    """Rescan with the roots of the last scan (defaults if the index has none)."""
    roots, _ = read_index_extras(index_path(home))
    return do_scan(home, roots or None)


def load(home: Path) -> list[Skill]:
    """Read the index, scanning first when it is missing, corrupt or from an older version."""
    try:
        return read_index(index_path(home))
    except (FileNotFoundError, ValueError):
        return rescan(home).skills


def find_skill(skills: list[Skill], ref: str) -> Skill:
    by_id = [s for s in skills if s.id == ref]
    matches = by_id or [s for s in skills if s.name == ref]
    if not matches:
        raise ValueError(f"unknown skill: {ref}")
    if len(matches) > 1:
        listing = "\n".join(f"  {s.id}  {s.source}  {s.path}" for s in matches)
        raise ValueError(f"'{ref}' matches several skills, use the id:\n{listing}")
    return matches[0]


def check_editable(s: Skill) -> None:
    if s.editable:
        return
    if s.source in READ_ONLY_SOURCES:
        raise ValueError(f"{s.name} is a {s.source} skill and is read-only")
    raise ValueError(f"{s.name} has problems, fix them first: " + "; ".join(s.problems))


def _word_rank(s: Skill, word: str) -> int | None:
    """0 if the word is in the name, 1 in a tag, 2 in the description or plugin, else None."""
    if word in fold(s.name):
        return 0
    if any(word in fold(t) for t in s.tags):
        return 1
    return 2 if word in fold(f"{s.plugin or ''} {s.description}") else None


def search(skills: list[Skill], query: str) -> list[Skill]:
    """Skills that contain every word of the query, in any order; name matches first."""
    needles = fold(query).split()
    ranked: list[tuple[int, Skill]] = []
    for s in skills:
        ranks = [_word_rank(s, w) for w in needles]
        found = [r for r in ranks if r is not None]
        if found and len(found) == len(needles):
            ranked.append((sum(found), s))
    ranked.sort(key=lambda x: x[0])  # stable: keeps name order within a rank
    return [s for _, s in ranked]
