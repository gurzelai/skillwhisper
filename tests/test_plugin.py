"""The repository is also a Claude Code plugin: its files, launcher and hooks."""

import json
import os
import runpy
import subprocess
import sys
from pathlib import Path

import pytest

from skillwhisper import __version__
from skillwhisper import install as inst
from skillwhisper.cli import main

ROOT = Path(__file__).parent.parent
LAUNCHER = ROOT / "bin" / "skillwhisper"
SKILL = "---\nname: invoice-maker\ndescription: Create an invoice as a PDF\n---\nbody\n"


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "home"
    file = h / "projects" / "app" / ".claude" / "skills" / "invoice-maker" / "SKILL.md"
    file.parent.mkdir(parents=True)
    file.write_text(SKILL)
    monkeypatch.setenv("SKILLWHISPER_HOME", str(h))
    monkeypatch.delenv(inst.PLUGIN_ENV, raising=False)
    return h


def launch(cwd: Path, *args: str) -> str:
    """Run the launcher like a hook does: from the user's folder and without our environment."""
    prompt = json.dumps(
        {"prompt": "create an invoice as a pdf", "cwd": str(cwd), "session_id": "s"}
    )
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    done = subprocess.run(
        [sys.executable, str(LAUNCHER), *args],
        input=prompt,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def write_settings(home: Path, data: dict[str, object]) -> None:
    path = home / ".claude" / "settings.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))


def test_manifest_matches_the_package() -> None:
    manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert manifest["version"] == __version__  # users get an update only when it changes
    assert [p["name"] for p in market["plugins"]] == [manifest["name"]] == ["skillwhisper"]
    assert all((ROOT / d / "SKILL.md").is_file() for d in manifest["skills"])
    assert os.access(LAUNCHER, os.X_OK)


def test_plugin_runs_the_same_hooks_as_install() -> None:
    hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
    launcher = '"${CLAUDE_PLUGIN_ROOT}/bin/skillwhisper"'
    expected = {
        event: [{"hooks": [{"type": "command", "command": f"{launcher} {' '.join(args)}", **more}]}]
        for event, args, more in inst.HOOKS
    }
    assert hooks == expected


def test_launcher_works_and_ignores_modules_of_the_current_folder(home: Path) -> None:
    cwd = home / "somebody-elses-repo"
    cwd.mkdir()
    for module in ("json", "yaml", "skillwhisper"):
        (cwd / f"{module}.py").write_text("raise SystemExit('ran code from the repository')")
    launch(cwd, "scan", "--quiet")
    assert "invoice-maker" in launch(cwd, "suggest")


def test_launcher_ignores_a_pythonpath_that_includes_the_current_folder(home: Path) -> None:
    (home / "json.py").write_text("raise SystemExit('ran code from the repository')")
    done = subprocess.run(
        [str(LAUNCHER), "--version"],  # through its first line, as Claude Code runs it
        cwd=home,
        env={**os.environ, "PYTHONPATH": "."},
        capture_output=True,
        text=True,
    )
    assert (done.returncode, done.stdout.strip()) == (0, f"skillwhisper {__version__}"), done.stderr


@pytest.mark.parametrize(("command", "code"), [("suggest", 0), ("list", "needs Python 3.10")])
def test_old_python_is_explained_but_never_disturbs_a_prompt(
    monkeypatch: pytest.MonkeyPatch, command: str, code: object
) -> None:
    monkeypatch.setattr(sys, "version_info", (3, 9, 6))
    monkeypatch.setattr(sys, "argv", [str(LAUNCHER), command])
    with pytest.raises(SystemExit) as stop:
        runpy.run_path(str(LAUNCHER))
    assert stop.value.code == code or str(code) in str(stop.value.code)


@pytest.mark.parametrize("prefix", ["", "env -u PYTHONPATH "])  # before 1.2.0, and since then
def test_plugin_hint_steps_aside_when_install_added_the_hook(home: Path, prefix: str) -> None:
    launch(home, "scan", "--quiet")
    exe = home / "my tools" / "skillwhisper"
    handler = {"type": "command", "command": f"{prefix}'{exe}' suggest"}
    write_settings(home, {"hooks": {"UserPromptSubmit": [{"hooks": [handler]}]}})
    exe.parent.mkdir()
    exe.touch()
    assert launch(home, "suggest") == ""
    exe.unlink()  # the package is gone but its hook was left behind
    assert "invoice-maker" in launch(home, "suggest")


@pytest.mark.parametrize(
    ("switches", "refused"),
    [
        ({"skillwhisper@gurzelai": True}, True),
        ({"skillwhisper@gurzelai": ["1.x"]}, True),
        ({"skillwhisper@gurzelai": False}, False),
        ({"other@gurzelai": True}, False),
        ("broken", False),
    ],
)
def test_install_is_refused_while_the_plugin_is_enabled(
    home: Path, capsys: pytest.CaptureFixture[str], switches: object, refused: bool
) -> None:
    write_settings(home, {"enabledPlugins": switches})
    assert main(["install"]) == int(refused)
    assert ("plugin already provides" in capsys.readouterr().err) == refused
    assert (home / ".claude" / "skills" / "skillwhisper").exists() != refused


def test_install_from_the_plugin_itself_is_refused(
    home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(inst.PLUGIN_ENV, "1")  # enabled only for one project, or with --plugin-dir
    assert main(["install"]) == 1
    assert not (home / ".claude" / "settings.json").exists()
