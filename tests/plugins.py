"""Fake an installed plugin the way Claude Code records it."""

import json
from pathlib import Path


def install_plugin(home: Path, name: str = "plugkit", enabled: bool | None = None) -> Path:
    """Register a plugin and return its `skills` folder."""
    base = home / ".claude" / "plugins"
    root = base / "cache" / "market" / name / "1.0.0"
    (root / "skills").mkdir(parents=True, exist_ok=True)
    record = base / "installed_plugins.json"
    data = json.loads(record.read_text()) if record.exists() else {"version": 2, "plugins": {}}
    data["plugins"][f"{name}@market"] = [{"scope": "user", "installPath": str(root)}]
    record.write_text(json.dumps(data))
    if enabled is not None:
        settings = {"enabledPlugins": {f"{name}@market": enabled}}
        (home / ".claude" / "settings.json").write_text(json.dumps(settings))
    return root / "skills"
