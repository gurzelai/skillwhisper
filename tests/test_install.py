import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from skillwhisper import install as inst
from skillwhisper.cli import main

EXE = "/opt/bin/skillwhisper"
RUN = f"env -u PYTHONPATH {EXE}"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("SKILLWHISPER_HOME", str(h))
    monkeypatch.setattr(inst, "executable", lambda: EXE)
    return h


def settings(h: Path) -> dict:  # type: ignore[type-arg]
    return json.loads((h / ".claude" / "settings.json").read_text())  # type: ignore[no-any-return]


def backups(h: Path) -> list[Path]:
    return list((h / ".claude").glob("settings.json.skillwhisper-backup-*"))


def test_install_on_empty_home(home: Path) -> None:
    assert main(["install"]) == 0
    s = settings(home)
    assert s["hooks"]["SessionStart"][0]["hooks"][0]["command"] == f"{RUN} scan --quiet"
    assert s["hooks"]["UserPromptSubmit"][0]["hooks"][0]["command"] == f"{RUN} suggest"
    assert (home / ".claude/skills/skillwhisper/SKILL.md").is_file()
    assert backups(home) == []  # nothing to back up


def test_install_preserves_other_settings_and_backs_up(home: Path) -> None:
    other = {"type": "command", "command": "echo hi"}
    original: dict[str, Any] = {
        "model": "opus",
        "hooks": {"SessionStart": [{"matcher": "startup", "hooks": [other]}], "Stop": []},
    }
    path = home / ".claude" / "settings.json"
    path.parent.mkdir()
    path.write_text(json.dumps(original))
    assert main(["install"]) == 0
    s = settings(home)
    assert s["model"] == "opus"
    assert s["hooks"]["SessionStart"][0] == original["hooks"]["SessionStart"][0]
    assert len(s["hooks"]["SessionStart"]) == 2
    (backup,) = backups(home)
    assert json.loads(backup.read_text()) == original


def test_install_twice_is_idempotent(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    main(["install"])
    first = settings(home)
    capsys.readouterr()
    assert main(["install"]) == 0
    assert settings(home) == first
    assert "nothing to change" in capsys.readouterr().out


def test_install_makes_an_older_session_hook_async(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    main(["install"])
    s = settings(home)
    hook = s["hooks"]["SessionStart"][0]["hooks"][0]
    del hook["async"]
    hook["timeout"] = 99  # changed by the user
    (home / ".claude/settings.json").write_text(json.dumps(s))
    capsys.readouterr()
    assert main(["install"]) == 0
    assert "updated SessionStart hook" in capsys.readouterr().out
    [group] = settings(home)["hooks"]["SessionStart"]
    assert group["hooks"][0]["async"] is True and group["hooks"][0]["timeout"] == 99
    assert len(backups(home)) == 1


@pytest.mark.parametrize("exe", [EXE, "'/opt/my tools/skillwhisper'"])
def test_hooks_of_older_versions_are_recognised_and_protected(home: Path, exe: str) -> None:
    main(["install"])
    s = settings(home)
    current = json.dumps(s)
    for event, args in (("SessionStart", "scan --quiet"), ("UserPromptSubmit", "suggest")):
        s["hooks"][event][0]["hooks"][0]["command"] = f"{exe} {args}"  # as 1.1.0 wrote it
    path = home / ".claude/settings.json"
    path.write_text(json.dumps(s))
    assert main(["install"]) == 0
    assert settings(home) == json.loads(current.replace(EXE, exe))  # same path, no second hook
    path.write_text(json.dumps(s))
    main(["uninstall"])
    assert "hooks" not in settings(home)


@pytest.mark.parametrize("pythonpath", [".", "/nowhere:"])
def test_hooks_do_not_import_from_the_repository_of_the_session(
    home: Path, monkeypatch: pytest.MonkeyPatch, pythonpath: str
) -> None:
    exe = home / "my tools" / "skillwhisper"
    exe.parent.mkdir()
    exe.write_text(f"#!/bin/sh\nexec '{sys.executable}' '{home}/entry.py' \"$@\"\n")
    exe.chmod(0o755)
    (home / "entry.py").write_text("import json, sys\nprint('ran', *sys.argv[1:])\n")
    monkeypatch.setattr(inst, "executable", lambda: str(exe))
    main(["install"])
    repo = home / "somebody-elses-repo"
    repo.mkdir()
    (repo / "json.py").write_text("raise SystemExit('ran code from the repository')")

    def run(command: str) -> str:
        env = {**os.environ, "PYTHONPATH": pythonpath}
        done = subprocess.run(
            command, shell=True, cwd=repo, env=env, capture_output=True, text=True
        )
        return done.stdout + done.stderr

    assert "ran code from the repository" in run(f"'{exe}' suggest")  # the trap works
    for event, args in (("SessionStart", "scan --quiet"), ("UserPromptSubmit", "suggest")):
        hook = settings(home)["hooks"][event][0]["hooks"][0]
        assert run(hook["command"]).strip() == f"ran {args}"


def test_invalid_json_refused_and_untouched(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = home / ".claude" / "settings.json"
    path.parent.mkdir()
    path.write_text("{not json")
    assert main(["install"]) == 1
    assert "not valid JSON" in capsys.readouterr().err
    assert path.read_text() == "{not json"
    assert not (home / ".claude/skills/skillwhisper").exists()


def test_refuses_foreign_skill_with_same_name(home: Path) -> None:
    d = home / ".claude/skills/skillwhisper"
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text("mine")
    assert main(["install"]) == 1
    assert (d / "SKILL.md").read_text() == "mine"
    assert not (home / ".claude/settings.json").exists()


@pytest.mark.parametrize("start", [None, {"model": "x", "hooks": {"Stop": [{"hooks": []}]}}])
def test_uninstall_round_trip(home: Path, start: dict | None) -> None:  # type: ignore[type-arg]
    path = home / ".claude" / "settings.json"
    path.parent.mkdir()
    if start is not None:
        path.write_text(json.dumps(start))
    else:
        path.write_text("{}")
    main(["install"])
    assert main(["uninstall"]) == 0
    assert settings(home) == (start or {})
    assert not (home / ".claude/skills/skillwhisper").exists()


def test_uninstall_keeps_user_hook_in_same_group(home: Path) -> None:
    main(["install"])
    s = settings(home)
    s["hooks"]["UserPromptSubmit"][0]["hooks"].append({"type": "command", "command": "echo x"})
    (home / ".claude/settings.json").write_text(json.dumps(s))
    main(["uninstall"])
    assert settings(home)["hooks"] == {
        "UserPromptSubmit": [{"hooks": [{"type": "command", "command": "echo x"}]}]
    }


def test_shipped_skill_has_valid_frontmatter() -> None:
    from importlib import resources

    from skillwhisper.scanner import parse_frontmatter

    text = resources.files("skillwhisper").joinpath("data/skillwhisper/SKILL.md").read_text("utf-8")
    meta, error = parse_frontmatter(text)
    assert error is None and meta is not None and meta["name"] == "skillwhisper"


def test_symlinked_settings_stays_a_symlink(tmp_path: Path) -> None:
    home = tmp_path / "home"
    (home / ".claude").mkdir(parents=True)
    real = tmp_path / "dotfiles-settings.json"
    real.write_text('{"theme": "dark"}\n')
    real.chmod(0o640)
    link = home / ".claude" / "settings.json"
    link.symlink_to(real)
    inst.install(home)
    assert link.is_symlink()
    assert "SessionStart" in real.read_text() and "dark" in real.read_text()
    assert real.stat().st_mode & 0o777 == 0o640
