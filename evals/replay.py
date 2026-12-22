"""Count how often the hint would have appeared in your own Claude Code history.

Local only: it reads ~/.claude/projects and prints totals. Pass --show to see the prompts.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from collections.abc import Iterator
from functools import partial
from multiprocessing import Pool
from pathlib import Path

from skillwhisper.scanner import Skill, index_path, read_index
from skillwhisper.suggest import best_match
from skillwhisper.text import clean

PREVIEW = 160
CHUNK = 100


def prompts(home: Path) -> Iterator[tuple[str, Path]]:
    """Prompts typed in main sessions (no tool results, no subagents), with their folder."""
    for file in sorted((home / ".claude" / "projects").glob("*/*.jsonl")):
        with file.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                if '"type":"user"' not in line:
                    continue
                try:
                    entry = json.loads(line)
                except ValueError:
                    continue  # a session still being written may end in half a line
                if entry.get("type") != "user" or entry.get("isMeta") or entry.get("isSidechain"):
                    continue
                content = (entry.get("message") or {}).get("content")
                if isinstance(content, list):
                    content = " ".join(
                        c.get("text") or "" for c in content if c.get("type") == "text"
                    )
                if isinstance(content, str) and content.strip():
                    yield content, Path(entry.get("cwd") or "/")


def hint(skills: list[Skill], item: tuple[str, Path]) -> str | None:
    match = best_match(skills, item[0], item[1], set())
    return match.name if match else None


def main() -> None:
    parser = argparse.ArgumentParser(description="Replay your own prompts through the hint.")
    parser.add_argument("--show", action="store_true", help="print each prompt that gets a hint")
    args = parser.parse_args()
    home = Path.home()
    try:
        skills = read_index(index_path(home))
    except (FileNotFoundError, ValueError) as exc:
        parser.error(f"no usable index, run `skillwhisper scan` first ({exc})")
    found = list(prompts(home))
    with Pool() as pool:
        names = pool.map(partial(hint, skills), found, chunksize=CHUNK)
    hints = Counter(n for n in names if n)
    if args.show:
        for name, (prompt, cwd) in zip(names, found, strict=True):
            if name:
                print(clean(f"{name} | {cwd.name} | {' '.join(prompt.split())[:PREVIEW]}"))
    print(f"{hints.total()} hints in {len(found)} prompts")
    for name, n in hints.most_common():
        print(f"  {n:>4}  {name}")


if __name__ == "__main__":
    main()
