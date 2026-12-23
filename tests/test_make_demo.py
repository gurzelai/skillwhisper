from pathlib import Path

import pytest
from make_demo import GLOBAL, PLUGINS, PROJECTS, main

from skillwhisper.scanner import scan


def test_demo_shows_every_case(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    home = tmp_path / "demo"
    monkeypatch.setattr("sys.argv", ["make_demo.py", str(home)])
    assert main() == 0
    skills = scan(home, [home / "projects"]).skills
    invented = [*PROJECTS.values(), GLOBAL, *(s for _, s in PLUGINS.values())]
    assert len(skills) == sum(map(len, invented)) + 1  # plus the broken one
    assert [s.name for s in skills if s.problems] == ["old-template"]
    assert [s.name for s in skills if not s.enabled] == ["lead-research"]
    assert not any(s.installed for s in skills if s.source != "plugin")
    assert main() == 1  # refuses a folder that is not empty
