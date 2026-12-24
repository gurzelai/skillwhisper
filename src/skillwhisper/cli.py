"""Command line interface: the commands of `skillwhisper`, from scan to install."""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from skillwhisper import __version__
from skillwhisper import install as installer
from skillwhisper import suggest as suggester
from skillwhisper.scanner import Skill
from skillwhisper.store import check_editable, do_scan, find_skill, load, rescan, search
from skillwhisper.tags import TagEditError, normalize_tag, set_tags
from skillwhisper.text import clean

HOME_ENV = "SKILLWHISPER_HOME"  # tests point this at a fake home
DEFAULT_PORT = 8091
DESC_WIDTH = 80


def get_home() -> Path:
    return Path(os.environ.get(HOME_ENV) or Path.home())


def table(rows: list[list[str]]) -> None:
    if not rows:
        print("no skills found")
        return
    header = ["NAME", "SOURCE", "FROM", "TAGS", "DESCRIPTION"][: len(rows[0])]
    rows = [[clean(c) for c in r] for r in rows]
    widths = [max(len(r[i]) for r in [header, *rows]) for i in range(len(header))]
    for row in [header, *rows]:
        print("  ".join(c.ljust(w) for c, w in zip(row, widths, strict=True)).rstrip())


def origin(s: Skill) -> str:
    """The project or plugin a skill belongs to."""
    if s.plugin:
        return s.plugin if s.enabled else f"{s.plugin} (disabled)"
    return Path(s.project).name if s.project else "-"


def row(s: Skill) -> list[str]:
    return [s.name, s.source, origin(s), ", ".join(s.tags) or "-"]


def print_json(skills: list[Skill]) -> None:
    # ASCII only: skill text is untrusted and may carry terminal control characters
    print(json.dumps([asdict(s) for s in skills], indent=2))


def cmd_scan(args: argparse.Namespace, home: Path) -> int:
    roots = [Path(r).expanduser() for r in args.root] if args.root else None
    result = do_scan(home, roots)
    if args.quiet:
        return 0
    skills = result.skills
    sources = Counter(s.source for s in skills)
    print(f"{len(skills)} skills indexed")
    for source, n in sorted(sources.items()):
        print(f"  {clean(source)}: {n}")
    # Only list problems in skills the user owns; plugin/claude.ai ones can't be fixed here.
    own = [s for s in skills if s.problems and s.source in ("global", "project")]
    others = sum(1 for s in skills if s.problems) - len(own)
    print(f"{len(own)} of your skills with problems")
    if others:
        print(f"{others} plugin/claude.ai skills with problems (see: list --problems)")
    for warning in result.warnings:
        print(f"warning: {clean(warning)}")
    for skill in own:
        for problem in skill.problems:
            print(clean(f"{skill.name} ({skill.path}): {problem}"))
    return 0


def cmd_list(args: argparse.Namespace, home: Path) -> int:
    tag = normalize_tag(args.tag) if args.tag else None
    skills = [
        s
        for s in load(home)
        if (tag is None or tag in s.tags)
        and (args.source is None or s.source == args.source)
        and (not args.untagged or not s.tags)
        and (not args.problems or s.problems)
    ]
    if args.json:
        print_json(skills)
        return 0
    if args.problems:
        for s in skills:
            print(clean(f"{s.name} ({s.path}): {'; '.join(s.problems)}"))
        return 0
    table([row(s) for s in skills])
    return 0


def cmd_search(args: argparse.Namespace, home: Path) -> int:
    skills = search(load(home), " ".join(args.text))
    if args.json:
        print_json(skills)
        return 0
    rows = []
    for s in skills:
        desc = " ".join(s.description.split())
        if len(desc) > DESC_WIDTH:
            desc = desc[: DESC_WIDTH - 3] + "..."
        rows.append([*row(s), desc])
    table(rows)
    return 0


def cmd_similar(args: argparse.Namespace, home: Path) -> int:
    from skillwhisper import similar  # lazy: keeps the prompt hook fast

    findings = similar.find_similar(load(home))
    if args.json:
        print(json.dumps([asdict(f) for f in findings], indent=2))
        return 0
    if not findings:
        print("no repeated or similar skills found")
    for f in findings:
        alike = "" if f.alike is None else f"descriptions {f.alike:.0%} alike"
        title = {
            similar.COPY: "same content",
            similar.SAME_NAME: "same name, different content" + (f" ({alike})" if alike else ""),
            similar.SIMILAR: alike,
        }[f.kind]
        print(clean(f"{' / '.join(dict.fromkeys(s.name for s in f.skills))}: {title}"))
        for s in f.skills:
            print(clean(f"  {s.id}  {s.source}  {origin(s)}  {s.path}"))
    return 0


def cmd_tags(args: argparse.Namespace, home: Path) -> int:
    counts = Counter(t for s in load(home) for t in s.tags)
    for tag, n in sorted(counts.items(), key=lambda x: (-x[1], x[0])):
        print(f"{clean(tag)}  {n}")
    return 0


def edit_tags(args: argparse.Namespace, home: Path, add: bool) -> int:
    skill = find_skill(load(home), args.skill)
    check_editable(skill)
    given = [normalize_tag(t) for t in args.tag]
    if add:
        new = skill.tags + [t for t in given if t not in skill.tags]
    else:
        new = [t for t in skill.tags if t not in given]
    set_tags(Path(skill.path), new, skill.sha256)
    # Rescan so the index reflects the new file; stays quiet about unrelated problems.
    result = rescan(home)
    updated = next((s for s in result.skills if s.path == skill.path), None)
    final = updated.tags if updated else new
    print(clean(f"{skill.name}: {', '.join(final) or '(no tags)'}"))
    return 0


def cmd_dashboard(args: argparse.Namespace, home: Path) -> int:
    from skillwhisper.dashboard import serve  # lazy: keeps the prompt hook fast

    return serve(home, args.port, not args.no_browser)


def cmd_install(args: argparse.Namespace, home: Path) -> int:
    for line in installer.install(home):
        print(clean(line))
    return 0


def cmd_uninstall(args: argparse.Namespace, home: Path) -> int:
    for line in installer.uninstall(home):
        print(clean(line))
    return 0


def cmd_suggest(args: argparse.Namespace, home: Path) -> int:
    """Hook entry point: never fails, never blocks Claude."""
    try:
        if os.environ.get(installer.PLUGIN_ENV) and installer.hook_installed(home, ["suggest"]):
            return 0  # the plugin and `install` together would show two hints
        out = suggester.run(home, sys.stdin.read(), os.environ.get("SKILLWHISPER_SUGGEST"))
        if out:
            print(json.dumps(out, ensure_ascii=False))
    except Exception:
        suggester.log_error(home)
    return 0


def cmd_promote(args: argparse.Namespace, home: Path) -> int:
    skill = find_skill(load(home), args.skill)
    if skill.source != "project":
        raise ValueError(
            f"{skill.name} is a {skill.source} skill; only project skills can be promoted"
        )
    if skill.problems:
        raise ValueError(f"{skill.name} has problems, fix them first: " + "; ".join(skill.problems))
    link = home / ".claude" / "skills" / skill.name
    if link.exists() or link.is_symlink():
        raise ValueError(f"{link} already exists")
    link.parent.mkdir(parents=True, exist_ok=True)
    link.symlink_to(Path(skill.path).parent, target_is_directory=True)
    rescan(home)
    print(clean(f"{skill.name}: now global ({link} -> {Path(skill.path).parent})"))
    return 0


def port_number(text: str) -> int:
    if not text.isdigit() or not 1 <= int(text) <= 65535:
        raise argparse.ArgumentTypeError(f"{text!r} is not a valid port (1-65535)")
    return int(text)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="skillwhisper", description="Index and tag Claude skills.")
    p.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = p.add_subparsers(dest="command", required=True)
    sc = sub.add_parser("scan", help="scan disk and rebuild the index")
    sc.add_argument("--root", action="append", default=[], help="project root (replaces defaults)")
    sc.add_argument("--quiet", action="store_true", help="no output unless there is an error")
    sub.add_parser("install", help="install the skillwhisper skill and the hooks")
    sub.add_parser("uninstall", help="remove the skillwhisper skill and the hooks")
    sub.add_parser("suggest", help="hook: read prompt JSON on stdin, suggest a skill")
    sub.add_parser("promote", help="make a project skill global (symlink)").add_argument("skill")
    ls = sub.add_parser("list", help="list skills")
    ls.add_argument("--tag")
    ls.add_argument("--source", choices=["global", "project", "claudeai", "plugin"])
    ls.add_argument("--untagged", action="store_true")
    ls.add_argument("--problems", action="store_true")
    ls.add_argument("--json", action="store_true", help="print full records as JSON")
    se = sub.add_parser("search", help="find skills containing every word, in any order")
    se.add_argument("text", nargs="+")
    se.add_argument("--json", action="store_true", help="print full records as JSON")
    si = sub.add_parser("similar", help="report copied or very similar skills (read-only)")
    si.add_argument("--json", action="store_true", help="print the findings as JSON")
    sub.add_parser("tags", help="list tags with counts")
    dash = sub.add_parser("dashboard", help="open the local web dashboard")
    dash.add_argument("--port", type=port_number, default=DEFAULT_PORT)
    dash.add_argument("--no-browser", action="store_true")
    for name in ("tag", "untag"):
        sp = sub.add_parser(name, help=f"{name} a skill (name or id)")
        sp.add_argument("skill")
        sp.add_argument("tag", nargs="+")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    home = get_home()
    handlers: dict[str, Callable[[argparse.Namespace, Path], int]] = {
        "scan": cmd_scan,
        "list": cmd_list,
        "search": cmd_search,
        "similar": cmd_similar,
        "tags": cmd_tags,
        "dashboard": cmd_dashboard,
        "install": cmd_install,
        "uninstall": cmd_uninstall,
        "suggest": cmd_suggest,
        "promote": cmd_promote,
        "tag": lambda a, h: edit_tags(a, h, add=True),
        "untag": lambda a, h: edit_tags(a, h, add=False),
    }
    try:
        return handlers[args.command](args, home)
    except (ValueError, TagEditError, OSError) as exc:
        print(f"error: {clean(exc)}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
