"""Find SKILL.md files on disk, read their frontmatter and keep a JSON index."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
from dataclasses import asdict, dataclass, replace
from datetime import date, datetime
from pathlib import Path
from typing import Any

import yaml

from skillwhisper.tags import ensure_safe_yaml, parse_tags

DEFAULT_PROJECT_ROOTS: list[str] = [
    "~/projects",
    "~/code",
    "~/src",
    "~/dev",
    "~/repos",
    "~/workspace",
]
INDEX_VERSION = 3
MAX_DESCRIPTION = 1024
SKILL_FILE = "SKILL.md"
PRUNE_DIRS = {"node_modules", ".venv", "venv", ".git", "__pycache__", ".trash", "dist", "build"}
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\n(.*?)\n---[ \t]*(?:\n|\Z)", re.DOTALL)
READ_ONLY_SOURCES = {"claudeai", "plugin"}


@dataclass(frozen=True)
class Skill:
    id: str
    name: str
    description: str
    tags: list[str]
    source: str
    project: str | None
    path: str
    modified: str
    sha256: str
    editable: bool
    problems: list[str]
    installed: bool = False  # came from somewhere else (plugin, npx skills, bulk copy)
    plugin: str | None = None  # plugin that ships it, for the "plugin" source
    enabled: bool = True  # False when its plugin is installed but switched off


@dataclass(frozen=True)
class ScanResult:
    skills: list[Skill]
    warnings: list[str]


def default_project_roots(home: Path) -> list[Path]:
    roots = (home / r[2:] for r in DEFAULT_PROJECT_ROOTS)
    return [r for r in roots if r.is_dir()]


def index_path(home: Path) -> Path:
    return home / ".claude" / "skillwhisper" / "index.json"


def _parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str | None]:
    """Return (mapping, None) or (None, problem)."""
    match = FRONTMATTER_RE.match(text.lstrip("﻿").replace("\r\n", "\n"))
    if not match:
        return None, "no frontmatter (file must start with a --- block)"
    try:
        ensure_safe_yaml(match.group(1))
    except ValueError as exc:
        return None, str(exc)
    try:
        data = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        detail = " ".join(str(exc).split())
        return None, f"invalid YAML in frontmatter: {detail}"
    if not isinstance(data, dict):
        return None, "frontmatter is not a mapping"
    return data, None


def _encodable(text: str) -> str:
    """Trim, and replace lone surrogates (YAML allows "\\uD800"), which UTF-8 cannot write."""
    return text.strip().encode("utf-8", "replace").decode("utf-8")


def _build_skill(path: Path, real: Path, source: str, project: str | None) -> Skill:
    folder = real.parent.name
    problems: list[str] = []
    name, description, tags, sha = folder, "", [], ""
    valid = False
    has_origin = False
    try:
        raw = real.read_bytes()
        sha = hashlib.sha256(raw).hexdigest()
        data, problem = _parse_frontmatter(raw.decode("utf-8"))
    except UnicodeDecodeError:
        data, problem = None, "file is not valid UTF-8"
    except OSError as exc:
        data, problem = None, f"cannot read file: {exc.strerror or exc}"
    if problem:
        problems.append(problem)
    if data is not None:
        raw_name, raw_desc = data.get("name"), data.get("description")
        for field, value in (("name", raw_name), ("description", raw_desc)):
            if not isinstance(value, str) or not value.strip():
                problems.append(f"missing {field}")
        valid = not problems
        name = _encodable(raw_name) if isinstance(raw_name, str) and raw_name.strip() else folder
        description = _encodable(raw_desc) if isinstance(raw_desc, str) else ""
        meta = data.get("metadata")
        tags = parse_tags(meta.get("tags")) if isinstance(meta, dict) else []
        has_origin = isinstance(meta, dict) and bool(meta.get("origin"))
        if valid and name != folder:
            problems.append(f"name '{name}' does not match folder '{folder}'")
        if len(description) > MAX_DESCRIPTION:
            problems.append(f"description is {len(description)} chars (max {MAX_DESCRIPTION})")
    try:
        modified = date.fromtimestamp(real.stat().st_mtime).isoformat()
    except OSError:
        modified = ""
    return Skill(
        id=hashlib.sha1(str(real).encode()).hexdigest()[:12],
        name=name,
        description=description,
        tags=tags,
        source=source,
        project=project,
        path=str(real),
        modified=modified,
        sha256=sha,
        editable=valid and source not in READ_ONLY_SOURCES,
        problems=problems,
        installed=has_origin or source in READ_ONLY_SOURCES,
    )


def _walk(root: Path, skip: set[Path]) -> list[Path]:
    """Yield dirs while pruning noise. Returns every directory visited (as paths)."""
    found: list[Path] = []
    for dirpath, dirnames, _ in os.walk(root, followlinks=False):
        here = Path(dirpath)
        dirnames[:] = [d for d in dirnames if d not in PRUNE_DIRS and here / d not in skip]
        found.append(here)
        if ".claude" in dirnames:
            # .claude holds skills but never nested projects; worktrees are copies
            dirnames.remove(".claude")
            found.append(here / ".claude")
    return found


def _project_skill_files(root: Path, home: Path) -> list[Path]:
    files: list[Path] = []
    for d in _walk(root, {home / ".claude"}):
        if d.name != ".claude":
            continue
        skills = d / "skills"
        if skills.is_dir():
            files.extend(sorted(p / SKILL_FILE for p in skills.iterdir() if p.is_dir()))
    return [f for f in files if f.is_file()]


def _is_worktree(d: Path) -> bool:
    """A git worktree (its `.git` is a file) or one made by Claude Code: a copy, not a project."""
    in_claude_worktrees = any(
        a == ".claude" and b == "worktrees" for a, b in zip(d.parts, d.parts[1:], strict=False)
    )
    return in_claude_worktrees or (d / ".git").is_file()


def _known_project_skill_files(home: Path) -> list[Path]:
    """Skills of every project Claude Code has been opened in (keys of ~/.claude.json)."""
    try:
        data = json.loads((home / ".claude.json").read_text(encoding="utf-8"))
        dirs = [Path(k) for k in data["projects"]]
    except (OSError, ValueError, KeyError, TypeError):
        return []
    files: list[Path] = []
    for d in dirs:
        skills = d / ".claude" / "skills"
        if d == home or not skills.is_dir() or _is_worktree(d):
            continue
        files.extend(sorted(p / SKILL_FILE for p in skills.iterdir() if p.is_dir()))
    return [f for f in files if f.is_file()]


def _read_json_object(path: Path) -> dict[str, Any]:
    """A JSON object written by another tool, or {} when missing or not what we expect."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


@dataclass(frozen=True)
class Plugin:
    name: str
    root: Path
    enabled: bool = True
    declared: tuple[str, ...] | None = None  # its skill folders, when the marketplace lists them

    def skill_files(self) -> list[Path]:
        """Several plugins can share one repository: a declared list says which skills are its."""
        if self.declared is None:
            return sorted(self.root.glob(f"skills/*/{SKILL_FILE}"))
        base = self.root.resolve()
        folders = [f for d in self.declared if (f := (base / d).resolve()).is_relative_to(base)]
        files = [f / SKILL_FILE for f in folders]
        for folder in folders:  # an entry may also be a folder of skills
            files += sorted(folder.glob(f"*/{SKILL_FILE}"))
        return [f for f in files if f.is_file()]


def _declared_skills(entry: dict[str, Any]) -> tuple[str, ...] | None:
    declarations = entry.get("entryDeclarations")
    listed = declarations.get("skills") if isinstance(declarations, dict) else None
    if not isinstance(listed, list):
        return None
    return tuple(d for d in listed if isinstance(d, str) and "\0" not in d)


def _installed_plugins(home: Path) -> list[Plugin]:
    """Plugins the user installed. `plugins/marketplaces` is not read: it holds the whole
    catalog of every marketplace, mostly plugins the user never installed."""
    base = home / ".claude" / "plugins"
    listed = _read_json_object(base / "installed_plugins.json").get("plugins")
    switches = _read_json_object(home / ".claude" / "settings.json").get("enabledPlugins")
    found: list[Plugin] = []
    for key, installs in listed.items() if isinstance(listed, dict) else ():
        enabled = not (isinstance(switches, dict) and switches.get(key) is False)
        for entry in installs if isinstance(installs, list) else [installs]:
            root = entry.get("installPath") if isinstance(entry, dict) else None
            if isinstance(root, str) and os.path.isabs(root) and "\0" not in root:
                name = str(key).split("@")[0]
                found.append(Plugin(name, Path(root), enabled, _declared_skills(entry)))
    # plugins synced from claude.ai: synced/<account>/<plugin>
    found += [Plugin(d.name, d) for d in sorted(base.glob("synced/[!.]*/[!.]*")) if d.is_dir()]
    return found


def _tree_skill_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    return [d / SKILL_FILE for d in _walk(root, set()) if (d / SKILL_FILE).is_file()]


def _project_of(real: Path, home: Path) -> str | None:
    """Project folder if `real` is <project>/.claude/skills/<dir>/SKILL.md (outside ~/.claude)."""
    p = real.parents
    if len(p) < 5 or p[1].name != "skills" or p[2].name != ".claude":
        return None
    return None if p[3] == home else str(p[3])


def _global_skill_files(home: Path, warnings: list[str]) -> list[Path]:
    base = home / ".claude" / "skills"
    if not base.is_dir():
        return []
    files: list[Path] = []
    for entry in sorted(base.iterdir()):
        if entry.name.startswith(".") or entry.name == "synced":
            continue
        if entry.is_symlink() and not entry.exists():
            warnings.append(f"broken symlink: {entry}")
        elif (entry / SKILL_FILE).is_file():
            files.append(entry / SKILL_FILE)
    return files


BULK_MIN = 3  # this many skills saved in the same minute were copied in together


def _lock_names(home: Path) -> set[str]:
    """Names of skills installed with `npx skills` (its lock file), or empty."""
    try:
        data = json.loads((home / ".agents" / ".skill-lock.json").read_text(encoding="utf-8"))
        return {str(n) for n in data["skills"]}
    except (OSError, ValueError, KeyError, TypeError):
        return set()


def _mark_installed(skills: list[Skill], home: Path) -> list[Skill]:
    """Guess which of your own-looking skills you did not write: lock file, `origin`, bulk copy.

    Only global skills count as a bulk copy: cloning your own repository also writes all its
    project skills in the same minute."""
    locked = _lock_names(home)
    minutes: dict[int, int] = {}
    stamp: dict[str, int] = {}
    for s in skills:
        if s.source != "global":
            continue
        try:
            stamp[s.id] = int(Path(s.path).stat().st_mtime // 60)
        except OSError:
            continue
        minutes[stamp[s.id]] = minutes.get(stamp[s.id], 0) + 1
    return [
        replace(s, installed=True)
        if not s.installed and (s.name in locked or minutes.get(stamp.get(s.id, -1), 0) >= BULK_MIN)
        else s
        for s in skills
    ]


def scan(home: Path, project_roots: list[Path], *, explicit_roots: bool = False) -> ScanResult:
    home_real = home.resolve()
    warnings: list[str] = []
    candidates: list[tuple[Path, str]] = [
        (p, "global") for p in _global_skill_files(home, warnings)
    ]
    claude = home / ".claude"
    plugin_of: dict[Path, Plugin] = {}
    shipped: set[tuple[str, str]] = set()
    candidates += [(p, "claudeai") for p in _tree_skill_files(claude / "skills" / "synced")]
    for plugin in _installed_plugins(home):
        for file in plugin.skill_files():
            # the same plugin installed for the user and for a project is still one skill
            if (plugin.name, file.parent.name) not in shipped:
                shipped.add((plugin.name, file.parent.name))
                plugin_of.setdefault(file, plugin)
    candidates += [(p, "plugin") for p in plugin_of]
    if not explicit_roots:
        candidates += [(p, "project") for p in _known_project_skill_files(home)]
    for root in project_roots:
        if not root.is_dir():
            if explicit_roots:
                warnings.append(f"root does not exist: {root}")
            continue
        candidates += [(p, "project") for p in _project_skill_files(root, home)]

    skills: list[Skill] = []
    seen: set[Path] = set()
    for path, source in candidates:
        real = path.resolve()
        if real in seen:
            continue
        seen.add(real)
        project = None if source in READ_ONLY_SOURCES else _project_of(real, home_real)
        skill = _build_skill(path, real, source, project)
        if origin := plugin_of.get(path):
            skill = replace(skill, plugin=origin.name, enabled=origin.enabled)
        skills.append(skill)
    skills = _mark_installed(skills, home)
    skills.sort(key=lambda s: (s.name, s.path))
    return ScanResult(skills, warnings)


def write_index(result: ScanResult, path: Path, roots: list[Path] | None = None) -> None:
    payload = {
        "version": INDEX_VERSION,
        "generated": datetime.now().isoformat(timespec="seconds"),
        "skills": [asdict(s) for s in result.skills],
        "warnings": result.warnings,
        "roots": [str(r) for r in roots or []],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".index-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_index(path: Path) -> list[Skill]:
    text = path.read_text(encoding="utf-8")  # FileNotFoundError if missing
    try:
        data = json.loads(text)
        if data["version"] != INDEX_VERSION:  # older format: callers rescan on ValueError
            raise ValueError(f"index version {data['version']}, expected {INDEX_VERSION}")
        return [Skill(**item) for item in data["skills"]]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"corrupt index {path}: {exc}") from exc


def read_index_extras(path: Path) -> tuple[list[Path] | None, list[str]]:
    """Return (roots used by the last scan or None, warnings); tolerant of old/corrupt files."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        roots = data.get("roots")
        warnings = data.get("warnings") or []
        return ([Path(r) for r in roots] if isinstance(roots, list) else None), list(warnings)
    except (OSError, ValueError, AttributeError, TypeError):
        return None, []
