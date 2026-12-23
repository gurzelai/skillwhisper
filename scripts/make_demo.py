"""Fill a folder with invented skills, to try Skillwhisper without touching your own.

python scripts/make_demo.py /tmp/demo
SKILLWHISPER_HOME=/tmp/demo skillwhisper dashboard
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

DAY = 24 * 3600
BODY = """
# {title}

{description}

## Steps

1. Read the request and check that nothing is missing.
2. Do the work following the **project conventions**.
3. Show the result and wait for confirmation.

| Input | Required |
|---|---|
| Source file | yes |
| Output folder | no |
"""
Skills = list[tuple[str, str, str]]  # name, tags, description

PROJECTS: dict[str, Skills] = {
    "billing-api": [
        ("invoice-generator", "finance, pdf", "Create a client invoice as a PDF from an order."),
        ("payment-reminder", "finance, email", "Draft a polite reminder for an overdue payment."),
        ("tax-summary", "finance", "Add up the taxes of a quarter and flag missing receipts."),
    ],
    "blog-site": [
        ("post-outline", "writing", "Turn rough notes into the outline of a blog post."),
        ("image-alt-text", "writing, a11y", "Write alternative text for the images of a post."),
    ],
    "mobile-app": [
        ("release-notes", "docs, git", "Write the release notes from the commits since a tag."),
        ("crash-triage", "", "Group crash reports by cause and propose which to fix first."),
    ],
    "data-pipeline": [
        ("csv-cleanup", "data", "Find and fix encoding, date and duplicate problems in a CSV."),
    ],
}
GLOBAL: Skills = [
    ("meeting-notes", "writing", "Summarize a meeting transcript into decisions and actions."),
    ("sql-explainer", "data", "Explain why a SQL query is slow and suggest an index."),
    ("commit-helper", "git", "Split the working tree into small commits with clear messages."),
]
PLUGINS: dict[str, tuple[bool, Skills]] = {
    "office-kit": (True, [("slide-deck", "", "Build a slide deck from a document.")]),
    "sales-kit": (False, [("lead-research", "", "Collect public facts about a company.")]),
}


def write_skills(folder: Path, skills: Skills, first_age: int) -> None:
    """Each file gets its own date: skills saved together would count as a bulk copy."""
    for i, (name, tags, description) in enumerate(skills):
        meta = f'metadata:\n  tags: "{tags}"\n' if tags else ""
        body = BODY.format(title=name.replace("-", " ").capitalize(), description=description)
        file = folder / name / "SKILL.md"
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(
            f"---\nname: {name}\ndescription: {description}\n{meta}---\n{body}", "utf-8"
        )
        modified = time.time() - (first_age + i * 9) * DAY
        os.utime(file, (modified, modified))


def make_demo(home: Path) -> None:
    claude = home / ".claude"
    for i, (project, skills) in enumerate(PROJECTS.items()):
        write_skills(home / "projects" / project / ".claude" / "skills", skills, 2 + i * 5)
    write_skills(claude / "skills", GLOBAL, 4)
    broken = claude / "skills" / "old-template" / "SKILL.md"
    broken.parent.mkdir(parents=True, exist_ok=True)
    broken.write_text("---\nname: old-template\n---\nNo description yet.\n", "utf-8")
    record: dict[str, list[dict[str, str]]] = {}
    for plugin, (_, skills) in PLUGINS.items():
        root = claude / "plugins" / "cache" / "demo" / plugin / "1.0.0"
        write_skills(root / "skills", skills, 30)
        record[f"{plugin}@demo"] = [{"scope": "user", "installPath": str(root.resolve())}]
    installed = {"version": 2, "plugins": record}
    (claude / "plugins" / "installed_plugins.json").write_text(json.dumps(installed), "utf-8")
    enabled = {f"{plugin}@demo": on for plugin, (on, _) in PLUGINS.items()}
    (claude / "settings.json").write_text(json.dumps({"enabledPlugins": enabled}), "utf-8")


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: python scripts/make_demo.py FOLDER", file=sys.stderr)
        return 2
    home = Path(sys.argv[1]).expanduser()
    if home.exists() and any(home.iterdir()):  # never write into a real home
        print(f"error: {home} is not empty", file=sys.stderr)
        return 1
    make_demo(home)
    print(f"Demo ready: SKILLWHISPER_HOME={home} skillwhisper dashboard")
    return 0


if __name__ == "__main__":
    sys.exit(main())
