"""Install/uninstall the skillwhisper skill and the Claude Code hooks."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Any

SKILL_NAME = "skillwhisper"
MARKER = ".skillwhisper"  # proves the folder was installed by us
PLUGIN_ENV = "SKILLWHISPER_PLUGIN"  # set by bin/skillwhisper, the launcher of the plugin
PACKAGED_SKILL = Path(__file__).parent / "data" / SKILL_NAME
# Python imports from PYTHONPATH first. If it includes the current folder, a hook would run code of
# whatever repository the session is open in.
CLEAN_ENV = ["env", "-u", "PYTHONPATH"]
# (event, subcommand args, extra hook fields; timeout in seconds)
HOOKS: list[tuple[str, list[str], dict[str, Any]]] = [
    # async: the scan must not delay the start of the session
    ("SessionStart", ["scan", "--quiet"], {"timeout": 30, "async": True}),
    ("UserPromptSubmit", ["suggest"], {"timeout": 5}),
]


def executable() -> str:
    """Absolute path of the skillwhisper command, for use inside hooks."""
    return shutil.which("skillwhisper") or str(Path(sys.argv[0]).resolve())


def _split(handler: Any) -> list[str]:
    cmd = handler.get("command") if isinstance(handler, dict) else None
    if not isinstance(cmd, str):
        return []
    try:
        return shlex.split(cmd)
    except ValueError:
        return []


def _is_clean(handler: Any) -> bool:
    return _split(handler)[: len(CLEAN_ENV)] == CLEAN_ENV


def _hook_exe(handler: Any, args: list[str]) -> Path | None:
    """The skillwhisper executable this hook runs with `args`, or None if the hook is not ours."""
    parts = _split(handler)
    if _is_clean(handler):  # hooks written before 1.2.0 have no prefix
        parts = parts[len(CLEAN_ENV) :]
    if not parts or parts[1:] != args or Path(parts[0]).name != "skillwhisper":
        return None
    return Path(parts[0])


def _is_ours(handler: Any, args: list[str]) -> bool:
    return _hook_exe(handler, args) is not None


def _load_settings(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError(f"{path} is not valid JSON, fix it first ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return data


def _event_groups(settings: dict[str, Any], event: str, create: bool) -> list[Any] | None:
    hooks = settings.get("hooks")
    if hooks is None and create:
        hooks = settings["hooks"] = {}
    if hooks is None:
        return None
    if not isinstance(hooks, dict):
        raise ValueError("settings.json: 'hooks' must be an object")
    groups = hooks.get(event)
    if groups is None and create:
        groups = hooks[event] = []
    if groups is not None and not isinstance(groups, list):
        raise ValueError(f"settings.json: hooks.{event} must be a list")
    return groups


def _save(path: Path, settings: dict[str, Any]) -> Path | None:
    """Back up the current file (if any) and write the new one atomically."""
    backup = None
    path = path.resolve()  # dotfile setups symlink settings.json: keep the link, edit the target
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        backup = path.with_name(f"{path.name}.skillwhisper-backup-{stamp}")
        shutil.copy2(path, backup)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(settings, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        if path.exists():
            os.chmod(tmp, path.stat().st_mode & 0o7777)  # keep the original permissions
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
    return backup


def plugin_enabled(settings: dict[str, Any]) -> bool:
    """True if the user has Skillwhisper as a Claude Code plugin, which brings its own hooks."""
    switches = settings.get("enabledPlugins")
    return isinstance(switches, dict) and any(
        # true, or a list of versions
        bool(on) and str(key).split("@")[0] == SKILL_NAME
        for key, on in switches.items()
    )


def hook_installed(home: Path, args: list[str]) -> bool:
    """True if settings.json runs this command too, with an executable that still exists."""
    settings = _load_settings(home / ".claude" / "settings.json")
    event = next(event for event, known, _ in HOOKS if known == args)
    return any(
        (exe := _hook_exe(handler, args)) is not None and exe.is_file()
        for group in _event_groups(settings, event, create=False) or []
        if isinstance(group, dict) and isinstance(group.get("hooks"), list)
        for handler in group["hooks"]
    )


def install(home: Path) -> list[str]:
    """Return human-readable lines describing what changed."""
    claude = home / ".claude"
    settings_path = claude / "settings.json"
    target = claude / "skills" / SKILL_NAME
    if (target.exists() or target.is_symlink()) and not (target / MARKER).is_file():
        raise ValueError(f"{target} already exists and was not installed by skillwhisper")
    settings = _load_settings(settings_path)  # validate before touching anything
    if os.environ.get(PLUGIN_ENV) or plugin_enabled(settings):
        raise ValueError("the skillwhisper plugin already provides the hooks and the skill")
    prefix = " ".join(CLEAN_ENV)
    exe = shlex.quote(executable())
    lines: list[str] = []
    for event, args, fields in HOOKS:
        groups = _event_groups(settings, event, create=True)
        assert groups is not None
        ours = [
            h
            for g in groups
            if isinstance(g, dict)
            for h in g.get("hooks", [])
            if _is_ours(h, args)
        ]
        if ours:
            # installed by an older version: add what it lacks, keep what the user set
            outdated = [h for h in ours if fields.keys() - h.keys() or not _is_clean(h)]
            for h in outdated:
                h.update({k: v for k, v in fields.items() if k not in h})
                if not _is_clean(h):
                    h["command"] = f"{prefix} {h['command']}"
            if outdated:
                lines.append(f"updated {event} hook")
            continue
        handler = {"type": "command", "command": f"{prefix} {exe} {' '.join(args)}", **fields}
        groups.append({"hooks": [handler]})
        lines.append(f"added {event} hook: {handler['command']}")
    if lines:
        backup = _save(settings_path, settings)
        lines.append(f"backup: {backup}" if backup else f"created {settings_path}")
    if (
        not (target / MARKER).is_file()
        or (target / "SKILL.md").read_bytes() != (PACKAGED_SKILL / "SKILL.md").read_bytes()
    ):
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(PACKAGED_SKILL, target)
        (target / MARKER).write_text("installed by skillwhisper\n", encoding="utf-8")
        lines.append(f"installed skill: {target}")
    return lines or ["already installed, nothing to change"]


def uninstall(home: Path) -> list[str]:
    claude = home / ".claude"
    settings_path = claude / "settings.json"
    settings = _load_settings(settings_path)
    lines: list[str] = []
    for event, args, _ in HOOKS:
        groups = _event_groups(settings, event, create=False)
        if groups is None:
            continue
        for group in list(groups):
            if not isinstance(group, dict) or not isinstance(group.get("hooks"), list):
                continue
            kept = [h for h in group["hooks"] if not _is_ours(h, args)]
            if len(kept) == len(group["hooks"]):
                continue
            lines.append(f"removed {event} hook: skillwhisper {' '.join(args)}")
            if kept:
                group["hooks"] = kept
            else:
                groups.remove(group)
        if not groups:
            del settings["hooks"][event]
    if "hooks" in settings and settings["hooks"] == {}:
        del settings["hooks"]
    if lines:
        backup = _save(settings_path, settings)
        lines.append(f"backup: {backup}")
    target = claude / "skills" / SKILL_NAME
    if (target / MARKER).is_file():
        shutil.rmtree(target)
        lines.append(f"removed skill: {target}")
    return lines or ["nothing to remove"]
