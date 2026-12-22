import json
from pathlib import Path

import pytest
from plugins import install_plugin

from skillwhisper.cli import main
from skillwhisper.scanner import index_path, read_index

GOOD = "---\nname: {name}\ndescription: {desc}\n{extra}---\nbody\n"


def make(base: Path, name: str, desc: str = "Does things", tags: str = "") -> Path:
    folder = base / name
    folder.mkdir(parents=True, exist_ok=True)
    extra = f"metadata:\n  tags: {tags}\n" if tags else ""
    file = folder / "SKILL.md"
    file.write_text(GOOD.format(name=name, desc=desc, extra=extra))
    return file


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    h = tmp_path / "home"
    monkeypatch.setenv("SKILLWHISPER_HOME", str(h))
    g = h / ".claude" / "skills"
    make(g, "alpha", "Café invoices", "finance, ops")
    make(g, "beta", "Mentions alpha in text", "ops")
    make(g, "gamma", "Plain one")
    make(h / "projects" / "app" / ".claude" / "skills", "proj-skill", "Project thing")
    make(install_plugin(h), "plug")
    return h


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = main(list(argv))
    out = capsys.readouterr()
    return code, out.out, out.err


def test_scan_writes_index_and_summarizes(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make(home / ".claude" / "skills", "broken", "x").write_text("no frontmatter")
    make(install_plugin(home), "badplug", "x").write_text("no frontmatter")
    code, out, _ = run(capsys, "scan")
    assert code == 0
    assert "7 skills indexed" in out
    assert "global: 4" in out and "project: 1" in out and "plugin: 2" in out
    assert "1 of your skills with problems" in out
    assert "1 plugin/claude.ai skills with problems" in out
    assert "broken (" in out and "no frontmatter" in out
    assert "badplug (" not in out
    assert len(read_index(index_path(home))) == 7


def test_scan_explicit_missing_root_warns(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "scan", "--root", str(home / "nope"))
    assert code == 0 and "root does not exist" in out
    assert "project:" not in out


def test_missing_index_autoscans(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert not index_path(home).exists()
    code, out, _ = run(capsys, "list")
    assert code == 0 and "alpha" in out and index_path(home).exists()


def test_corrupt_index_rescans(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "scan")
    index_path(home).write_text("{not json")
    code, out, _ = run(capsys, "list")
    assert code == 0 and "alpha" in out


def test_list_filters(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "scan")
    _, out, _ = run(capsys, "list", "--tag", "OPS")
    assert "alpha" in out and "beta" in out and "gamma" not in out
    _, out, _ = run(capsys, "list", "--source", "project")
    assert "proj-skill" in out and "app" in out and "alpha" not in out
    _, out, _ = run(capsys, "list", "--untagged")
    assert "gamma" in out and "alpha" not in out
    _, out, _ = run(capsys, "list", "--tag", "ops", "--source", "plugin")
    assert "alpha" not in out and "plug" not in out
    _, out, _ = run(capsys, "list", "--problems")
    assert "alpha" not in out


def test_search_ranking_and_accents(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "scan")
    _, out, _ = run(capsys, "search", "ALPHA")
    lines = out.splitlines()
    assert lines[1].startswith("alpha") and lines[2].startswith("beta")
    _, out, _ = run(capsys, "search", "cafe")
    assert "alpha" in out and "Café invoices" in out
    _, out, _ = run(capsys, "search", "finance")  # tag match
    assert "alpha" in out


def test_search_matches_every_word_in_any_order(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, out, _ = run(capsys, "search", "invoices alpha")  # tag/description word + name word
    assert out.splitlines()[1].startswith("alpha") and "beta" not in out
    _, unquoted, _ = run(capsys, "search", "invoices", "alpha")
    assert unquoted == out
    _, out, _ = run(capsys, "search", "alpha nothing-like-this")
    assert out == "no skills found\n"


def test_json_output(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = run(capsys, "search", "cafe", "--json")
    assert [(s["name"], s["tags"]) for s in json.loads(out)] == [("alpha", ["finance", "ops"])]
    _, out, _ = run(capsys, "list", "--source", "plugin", "--json")
    assert [(s["name"], s["plugin"]) for s in json.loads(out)] == [("plug", "plugkit")]
    _, out, _ = run(capsys, "list", "--tag", "nope", "--json")
    assert json.loads(out) == []


def test_list_shows_the_plugin_and_whether_it_is_disabled(
    home: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    install_plugin(home, enabled=False)
    _, out, _ = run(capsys, "list", "--source", "plugin")
    assert "plugkit (disabled)" in out


def test_tags_counts(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _, out, _ = run(capsys, "tags")
    assert out.splitlines() == ["ops  2", "finance  1"]


def test_tag_and_untag(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = home / ".claude" / "skills" / "gamma" / "SKILL.md"
    code, out, _ = run(capsys, "tag", "gamma", "New Tag", "ops")
    assert code == 0 and "new-tag, ops" in out
    assert "new-tag" in path.read_text()
    assert next(s for s in read_index(index_path(home)) if s.name == "gamma").tags == [
        "new-tag",
        "ops",
    ]
    code, out, _ = run(capsys, "untag", "gamma", "ops")
    assert code == 0 and "gamma: new-tag" in out
    assert "ops" not in path.read_text()


def test_tag_by_id(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "scan")
    sid = next(s.id for s in read_index(index_path(home)) if s.name == "gamma")
    code, out, _ = run(capsys, "tag", sid, "x1")
    assert code == 0 and "gamma: x1" in out


def test_ambiguous_name(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    other = make(home / "projects" / "app" / ".claude" / "skills", "alpha")
    before = other.read_text()
    code, _, err = run(capsys, "tag", "alpha", "x")
    assert code == 1 and "use the id" in err
    assert str(other) in err and "global" in err and "project" in err
    assert other.read_text() == before


def test_plugin_skill_is_read_only(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "tag", "plug", "x")
    assert code == 1 and "read-only" in err


def test_broken_skill_not_editable(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make(home / ".claude" / "skills", "broken").write_text("nothing")
    code, _, err = run(capsys, "tag", "broken", "x")
    assert code == 1 and "fix them first" in err


def test_invalid_tag(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = home / ".claude" / "skills" / "gamma" / "SKILL.md"
    before = path.read_text()
    code, _, err = run(capsys, "tag", "gamma", "bad!tag")
    assert code == 1 and "invalid tag" in err and "Traceback" not in err
    assert path.read_text() == before


def test_file_changed_after_scan(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run(capsys, "scan")
    path = home / ".claude" / "skills" / "gamma" / "SKILL.md"
    path.write_text(path.read_text() + "edited\n")
    before = path.read_text()
    code, _, err = run(capsys, "tag", "gamma", "x")
    assert code == 1 and "changed since the last scan" in err
    assert path.read_text() == before


def test_unknown_skill(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "tag", "nope", "x")
    assert code == 1 and "unknown skill" in err


def test_tag_keeps_roots_of_last_scan(
    home: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    extra = tmp_path / "elsewhere"
    make(extra / "p" / ".claude" / "skills", "far-skill")
    assert run(capsys, "scan", "--root", str(extra))[0] == 0
    assert run(capsys, "tag", "gamma", "new")[0] == 0
    names = {s.name for s in read_index(index_path(home))}
    assert "far-skill" in names


def test_output_strips_terminal_escapes(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    evil = '---\nname: evil\ndescription: "red \\e[31m\\x9b text"\n---\nb\n'
    (home / ".claude" / "skills" / "evil").mkdir()
    (home / ".claude" / "skills" / "evil" / "SKILL.md").write_text(evil)
    make(home / ".claude" / "skills", "x").write_text(
        '---\nname: "\\e[31mx"\ndescription: d\n---\nb\n'
    )
    for argv in (["scan"], ["list"], ["search", "red"], ["tags"]):
        _, out, err = run(capsys, *argv)
        assert "\x1b" not in out + err and "\x9b" not in out + err
    _, out, _ = run(capsys, "search", "red")
    assert "red ?[31m? text" in out


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    from skillwhisper import __version__

    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert capsys.readouterr().out.strip() == f"skillwhisper {__version__}"


def test_list_problems_explains_why(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    make(home / ".claude" / "skills", "broken", "x").write_text("no frontmatter")
    main(["scan", "--quiet"])
    capsys.readouterr()
    code, out, _ = run(capsys, "list", "--problems")
    assert code == 0 and "broken" in out and "no frontmatter" in out


def test_list_rejects_an_unknown_source(home: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["list", "--source", "bogus"])
    assert exc.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


@pytest.mark.parametrize("port", ["99999", "0", "-1", "abc"])
def test_dashboard_rejects_an_invalid_port(port: str, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc:
        main(["dashboard", "--no-browser", "--port", port])
    assert exc.value.code == 2
    assert "not a valid port" in capsys.readouterr().err
