"""Precision and recall of the prompt hint on invented skills and labelled prompts.

python evals/evaluate.py            both splits
python evals/evaluate.py --misses   also print what went wrong in the tuning split
"""

from __future__ import annotations

import argparse
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from skillwhisper.scanner import Skill, scan
from skillwhisper.suggest import best_match

HERE = Path(__file__).parent
TUNE, VALIDATION = "tune", "validation"


@dataclass(frozen=True)
class Case:
    prompt: str
    expected: str | None  # None: no hint should appear
    kind: str


@dataclass
class Result:
    correct: Counter[str] = field(default_factory=Counter)  # right skill, by kind of prompt
    positives: Counter[str] = field(default_factory=Counter)
    false_hints: Counter[str] = field(default_factory=Counter)  # on prompts that expect nothing
    negatives: Counter[str] = field(default_factory=Counter)
    wrong_skill: int = 0
    misses: list[tuple[Case, str | None]] = field(default_factory=list)

    @property
    def precision(self) -> float:
        right = self.correct.total()
        hints = right + self.wrong_skill + self.false_hints.total()
        return right / hints if hints else 1.0

    @property
    def recall(self) -> float:
        return self.correct.total() / self.positives.total()


def _load(name: str) -> Any:
    return yaml.safe_load((HERE / f"{name}.yaml").read_text(encoding="utf-8"))


def load_cases(split: str) -> list[Case]:
    data = _load(split)
    positive = [
        Case(prompt, skill, kind)
        for skill, kinds in data["positive"].items()
        for kind, prompts in kinds.items()
        for prompt in prompts
    ]
    negative = [Case(p, None, kind) for kind, prompts in data["negative"].items() for p in prompts]
    return positive + negative


def write_skills(home: Path) -> list[Skill]:
    """Create the invented skills on disk and scan them, as a real installation would."""

    def write(folder: Path, name: str, description: str) -> None:
        file = folder / name / "SKILL.md"
        file.parent.mkdir(parents=True)
        frontmatter = yaml.safe_dump({"name": name, "description": description})
        file.write_text(f"---\n{frontmatter}---\n", encoding="utf-8")

    data = _load("skills")
    for name, description in data["global"].items():
        write(home / ".claude" / "skills", name, description)
    for project, skills in data["projects"].items():
        for name, description in skills.items():
            write(home / "projects" / project / ".claude" / "skills", name, description)
    return scan(home, [home / "projects"]).skills


def evaluate(split: str) -> Result:
    result = Result()
    with tempfile.TemporaryDirectory() as tmp:
        home = Path(tmp).resolve()
        skills = write_skills(home)
        for case in load_cases(split):
            match = best_match(skills, case.prompt, home / "projects" / "elsewhere", set())
            got = match.name if match else None
            (result.positives if case.expected else result.negatives)[case.kind] += 1
            if got == case.expected:
                if case.expected:
                    result.correct[case.kind] += 1
                continue
            result.misses.append((case, got))
            if case.expected is None:
                result.false_hints[case.kind] += 1
            elif got:
                result.wrong_skill += 1
    return result


def report(split: str, result: Result, show_misses: bool) -> None:
    print(f"{split}: precision {result.precision:.1%}, recall {result.recall:.1%}")
    for kind, total in result.positives.items():
        print(f"  found        {kind:<13} {result.correct[kind]:>3} of {total}")
    for kind, total in result.negatives.items():
        print(f"  false hints  {kind:<13} {result.false_hints[kind]:>3} of {total}")
    print(f"  wrong skill  {result.wrong_skill:>17}")
    if show_misses:
        for case, got in result.misses:
            print(f"    [{case.kind}] {case.prompt[:90]!r}: expected {case.expected}, got {got}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure the prompt hint on labelled prompts.")
    parser.add_argument(
        "--misses", action="store_true", help="print the misses of the tuning split"
    )
    args = parser.parse_args()
    for split in (TUNE, VALIDATION):
        # the misses of the held-out split stay hidden: reading them would turn it into tuning data
        report(split, evaluate(split), args.misses and split == TUNE)
    return 0


if __name__ == "__main__":
    sys.exit(main())
