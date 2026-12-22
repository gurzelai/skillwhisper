import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from plugins import install_plugin

from skillwhisper.scanner import (
    INDEX_VERSION,
    ScanResult,
    default_project_roots,
    index_path,
    read_index,
    scan,
    write_index,
)
from skillwhisper.tags import file_sha256, set_tags

GOOD = "---\nname: {name}\ndescription: Does {name}\n{extra}---\nbody\n"


def make_skill(base: Path, name: str, content: str | None = None, extra: str = "") -> Path:
    folder = base / name
    folder.mkdir(parents=True, exist_ok=True)
    file = folder / "SKILL.md"
    file.write_text(content if content is not None else GOOD.format(name=name, extra=extra))
    return file


@pytest.fixture
def home(tmp_path: Path) -> Path:
    h = tmp_path / "home"
    (h / ".claude" / "skills").mkdir(parents=True)
    return h


@pytest.fixture
def projects(home: Path) -> Path:
    p = home / "projects"
    p.mkdir()
    return p


def by_name(result: ScanResult) -> dict[str, list[Any]]:
    out: dict[str, list[Any]] = {}
    for s in result.skills:
        out.setdefault(s.name, []).append(s)
    return out


def test_each_source_found(home: Path, projects: Path) -> None:
    make_skill(home / ".claude/skills", "g")
    make_skill(home / ".claude/skills/synced/sub", "c")
    make_skill(install_plugin(home), "p")
    make_skill(projects / "app/.claude/skills", "pr")
    res = scan(home, [projects])
    got = {s.name: s for s in res.skills}
    assert {n: s.source for n, s in got.items()} == {
        "g": "global",
        "c": "claudeai",
        "p": "plugin",
        "pr": "project",
    }
    assert got["pr"].project == str(projects / "app")
    assert got["g"].project is None
    assert [got[n].editable for n in ("g", "pr", "c", "p")] == [True, True, False, False]
    assert got["c"].problems == []
    assert len(got["g"].id) == 12 and len(got["g"].sha256) == 64


def test_marketplace_catalog_is_not_installed(home: Path) -> None:
    make_skill(home / ".claude/plugins/marketplaces/m/some-plugin/skills", "never-installed")
    make_skill(install_plugin(home, "real", enabled=True), "mine")
    make_skill(install_plugin(home, "off", enabled=False), "sleeping")
    got = {s.name: (s.plugin, s.enabled) for s in scan(home, []).skills}
    assert got == {"mine": ("real", True), "sleeping": ("off", False)}


def test_old_plugin_versions_left_in_the_cache_are_ignored(home: Path) -> None:
    skills = install_plugin(home, "kit")
    make_skill(skills, "current")
    make_skill(skills.parent.parent / "0.9.0/skills", "current")
    assert len(scan(home, []).skills) == 1


def test_plugins_synced_from_claude_ai(home: Path) -> None:
    make_skill(home / ".claude/plugins/synced/account/notes-kit/skills", "take-notes")
    [skill] = scan(home, []).skills
    assert (skill.source, skill.plugin, skill.editable) == ("plugin", "notes-kit", False)


@pytest.mark.parametrize(
    "record",
    [
        "{not json",
        "[]",
        '{"plugins": []}',
        '{"plugins": {"a@m": null, "b@m": ["x", {}, {"installPath": 3}]}}',
        '{"plugins": {"gone@m": [{"installPath": "/does/not/exist"}]}}',
        '{"plugins": {"nul@m": [{"installPath": "/tmp/\\u0000x"}]}}',
    ],
)
def test_unexpected_plugin_record_is_ignored(home: Path, record: str) -> None:
    (home / ".claude/plugins").mkdir()
    (home / ".claude/plugins/installed_plugins.json").write_text(record)
    make_skill(home / ".claude/skills", "g")
    assert [s.name for s in scan(home, []).skills] == ["g"]


def edit_plugin_record(home: Path, name: str, installs: list[dict[str, Any]]) -> None:
    record = home / ".claude/plugins/installed_plugins.json"
    data = json.loads(record.read_text())
    data["plugins"][f"{name}@market"] = installs
    record.write_text(json.dumps(data))


def test_only_declared_skills_of_a_shared_repository(home: Path) -> None:
    skills = install_plugin(home, "kit")
    for name in ("listed", "of-another-plugin"):
        make_skill(skills, name)
    make_skill(skills.parent / "extra", "grouped")
    make_skill(home / "outside", "escaped")
    declared = ["./skills/listed", "./extra", "../../../../../../outside/escaped", "./gone", 3]
    entry = {"installPath": str(skills.parent), "entryDeclarations": {"skills": declared}}
    edit_plugin_record(home, "kit", [entry])
    assert [s.name for s in scan(home, []).skills] == ["grouped", "listed"]


def test_plugin_installed_in_two_scopes_is_listed_once(home: Path) -> None:
    skills = install_plugin(home, "kit")
    make_skill(skills, "same")
    older = skills.parent.parent / "0.9.0"
    make_skill(older / "skills", "same")
    edit_plugin_record(
        home, "kit", [{"installPath": str(skills.parent)}, {"installPath": str(older)}]
    )
    assert len(scan(home, []).skills) == 1


@pytest.mark.parametrize("path", ["", ".", "relative/dir"])
def test_relative_plugin_path_never_scans_the_current_folder(
    home: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    make_skill(tmp_path / "cwd/skills", "stray")
    make_skill(tmp_path / "cwd/relative/dir/skills", "stray2")
    monkeypatch.chdir(tmp_path / "cwd")
    install_plugin(home, "kit")
    edit_plugin_record(home, "kit", [{"installPath": path}])
    assert scan(home, []).skills == []


def test_lone_surrogate_does_not_break_the_index(home: Path) -> None:
    make_skill(home / ".claude/skills", "odd", '---\nname: odd\ndescription: "a \\uD800"\n---\n')
    res = scan(home, [])
    write_index(res, index_path(home))
    assert read_index(index_path(home)) == res.skills
    assert res.skills[0].description == "a ?"


def test_cloned_project_with_many_skills_stays_own(home: Path, projects: Path) -> None:
    for name in ("one", "two", "three", "four"):
        make_skill(projects / "cloned/.claude/skills", name)
    assert not any(s.installed for s in scan(home, [projects]).skills)


def test_ignored_dirs(home: Path, projects: Path) -> None:
    make_skill(home / ".claude/skills/.trash", "t")
    make_skill(home / ".claude/plugins/cache/x", "cached")
    make_skill(projects / "app/.claude/worktrees/w1/.claude/skills", "wt")
    make_skill(projects / "app/node_modules/pkg/.claude/skills", "nm")
    make_skill(projects / "app/.venv/lib/.claude/skills", "venv")
    assert scan(home, [projects]).skills == []


def test_promoted_symlink_listed_once(home: Path, projects: Path) -> None:
    real = make_skill(projects / "app/.claude/skills", "promo")
    (home / ".claude/skills/promo").symlink_to(real.parent)
    res = scan(home, [projects])
    assert len(res.skills) == 1
    s = res.skills[0]
    assert s.source == "global" and s.project == str(projects / "app")
    assert s.path == str(real.resolve())


def test_broken_symlink_warns(home: Path) -> None:
    (home / ".claude/skills/gone").symlink_to(home / "nowhere")
    res = scan(home, [])
    assert res.skills == []
    assert res.warnings == [f"broken symlink: {home / '.claude/skills/gone'}"]


def test_symlink_loop_does_not_hang(home: Path, projects: Path) -> None:
    (projects / "loop").mkdir()
    (projects / "loop/self").symlink_to(projects)
    make_skill(projects / "loop/.claude/skills", "ok")
    assert [s.name for s in scan(home, [projects]).skills] == ["ok"]


def test_broken_yaml(home: Path) -> None:
    make_skill(home / ".claude/skills", "bad", "---\nname: [oops\n---\n")
    s = scan(home, []).skills[0]
    assert s.name == "bad" and not s.editable
    assert "YAML" in s.problems[0]


def test_no_frontmatter_and_non_mapping(home: Path) -> None:
    make_skill(home / ".claude/skills", "plain", "just text\n")
    make_skill(home / ".claude/skills", "lst", "---\n- a\n- b\n---\n")
    skills = scan(home, []).skills
    assert all(s.problems and not s.editable for s in skills)


def test_missing_fields(home: Path) -> None:
    make_skill(home / ".claude/skills", "nodesc", "---\nname: nodesc\n---\n")
    make_skill(home / ".claude/skills", "noname", "---\ndescription: hi\n---\n")
    got = by_name(scan(home, []))
    assert got["nodesc"][0].problems == ["missing description"]
    assert got["noname"][0].problems == ["missing name"]
    assert not got["nodesc"][0].editable and not got["noname"][0].editable


def test_non_utf8(home: Path) -> None:
    f = make_skill(home / ".claude/skills", "latin")
    f.write_bytes(b"---\nname: latin\ndescription: caf\xe9\n---\n")
    s = scan(home, []).skills[0]
    assert not s.editable and s.problems and s.sha256


def test_unreadable_file(home: Path) -> None:
    f = make_skill(home / ".claude/skills", "locked")
    f.chmod(0)
    try:
        s = scan(home, []).skills[0]
    finally:
        f.chmod(0o644)
    if os.geteuid() != 0:
        assert s.sha256 == "" and not s.editable and s.problems


def test_name_mismatch_stays_editable(home: Path) -> None:
    make_skill(home / ".claude/skills", "folder", GOOD.format(name="other", extra=""))
    s = scan(home, []).skills[0]
    assert s.name == "other" and s.editable
    assert s.problems == ["name 'other' does not match folder 'folder'"]


def test_long_description_stays_editable(home: Path) -> None:
    content = f"---\nname: long\ndescription: {'x' * 1025}\n---\n"
    make_skill(home / ".claude/skills", "long", content)
    s = scan(home, []).skills[0]
    assert s.editable and len(s.problems) == 1 and "1025" in s.problems[0]


def test_tags_string_and_list(home: Path) -> None:
    make_skill(home / ".claude/skills", "a", extra='metadata:\n  tags: "Finance, Invoices"\n')
    make_skill(home / ".claude/skills", "b", extra="metadata:\n  tags: [Uno, dos]\n")
    got = by_name(scan(home, []))
    assert got["a"][0].tags == ["finance", "invoices"]
    assert got["b"][0].tags == ["uno", "dos"]


def test_same_name_two_projects(home: Path, projects: Path) -> None:
    make_skill(projects / "p1/.claude/skills", "dup")
    make_skill(projects / "p2/.claude/skills", "dup")
    skills = scan(home, [projects]).skills
    assert sorted(str(s.project) for s in skills) == [str(projects / "p1"), str(projects / "p2")]


def test_missing_root_warning_only_when_explicit(home: Path) -> None:
    missing = home / "nope"
    assert scan(home, [missing]).warnings == []
    assert scan(home, [missing], explicit_roots=True).warnings == [
        f"root does not exist: {missing}"
    ]


def test_deleted_skill_disappears(home: Path, projects: Path) -> None:
    f = make_skill(projects / "app/.claude/skills", "tmp")
    assert len(scan(home, [projects]).skills) == 1
    f.unlink()
    assert scan(home, [projects]).skills == []


def test_skills_under_home_claude_not_scanned_as_project(home: Path) -> None:
    make_skill(home / ".claude/skills", "g")
    skills = scan(home, [home]).skills
    assert [s.source for s in skills] == ["global"]


def test_default_project_roots(home: Path, projects: Path) -> None:
    assert default_project_roots(home) == [projects]


def test_index_round_trip(home: Path, projects: Path) -> None:
    make_skill(projects / "app/.claude/skills", "x", extra='metadata:\n  tags: "a, b"\n')
    res = scan(home, [projects])
    path = index_path(home)
    assert path == home / ".claude/skillwhisper/index.json"
    write_index(res, path)
    assert read_index(path) == res.skills
    assert json.loads(path.read_text())["version"] == INDEX_VERSION
    assert [p.name for p in path.parent.iterdir()] == ["index.json"]


def test_read_index_errors(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        read_index(tmp_path / "missing.json")
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    with pytest.raises(ValueError):
        read_index(bad)
    bad.write_text('{"skills": [{"x": 1}]}')
    with pytest.raises(ValueError):
        read_index(bad)


def test_scan_600_skills_under_one_second(home: Path, projects: Path) -> None:
    for i in range(60):
        for j in range(10):
            make_skill(projects / f"proj{i}/.claude/skills", f"s{i}-{j}")
        (projects / f"proj{i}/node_modules/x").mkdir(parents=True)
    start = time.perf_counter()
    res = scan(home, [projects])
    elapsed = time.perf_counter() - start
    assert len(res.skills) == 600
    assert elapsed < 1.0, elapsed


def test_alias_bomb_and_huge_frontmatter_are_problems(tmp_path: Path) -> None:
    g = tmp_path / ".claude" / "skills"
    bomb = "a: &a [x,x]\nb: [*a,*a]\n"
    make_skill(g, "bomb", f"---\nname: bomb\ndescription: d\n{bomb}---\nb\n")
    make_skill(g, "huge", "---\nname: huge\ndescription: " + "x" * 70_000 + "\n---\nb\n")
    skills = {s.name: s for s in scan(tmp_path, []).skills}
    assert skills["bomb"].problems == ["YAML aliases are not supported"]
    assert "larger" in skills["huge"].problems[0]
    assert not skills["bomb"].editable and not skills["huge"].editable


def test_installed_detection(home: Path) -> None:
    g = home / ".claude" / "skills"
    make_skill(g, "mine-one")
    make_skill(g, "with-origin", extra="metadata:\n  origin: ECC\n")
    make_skill(g, "from-lock")
    (home / ".agents").mkdir()
    (home / ".agents" / ".skill-lock.json").write_text(json.dumps({"skills": {"from-lock": {}}}))
    for i in range(3):  # a batch copied in together
        f = make_skill(g, f"batch-{i}")
        os.utime(f, (1_000_000, 1_000_000))
    os.utime(g / "mine-one" / "SKILL.md", (2_000_000, 2_000_000))
    got = {s.name: s.installed for s in scan(home, []).skills}
    assert got["mine-one"] is False
    assert got["with-origin"] and got["from-lock"]
    assert all(got[f"batch-{i}"] for i in range(3))


def test_tagging_many_own_skills_keeps_them_own(home: Path) -> None:
    g = home / ".claude" / "skills"
    for i in range(3):
        f = make_skill(g, f"own-{i}")
        os.utime(f, (1_000_000 + i * 3600, 1_000_000 + i * 3600))
    for s in scan(home, []).skills:  # a bulk rename edits them all in the same minute
        set_tags(Path(s.path), ["renamed"], file_sha256(Path(s.path)))
    after = scan(home, []).skills
    assert all(s.tags == ["renamed"] and not s.installed for s in after)
    assert int((g / "own-1" / "SKILL.md").stat().st_mtime) == 1_000_000 + 3600


def test_corrupt_lock_file_is_ignored(home: Path) -> None:
    make_skill(home / ".claude" / "skills", "solo")
    (home / ".agents").mkdir()
    (home / ".agents" / ".skill-lock.json").write_text("{nope")
    assert scan(home, []).skills[0].installed is False


def test_old_index_version_is_rejected(home: Path) -> None:
    path = index_path(home)
    write_index(scan(home, []), path)
    data = json.loads(path.read_text())
    data["version"] = 1
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="version"):
        read_index(path)


def test_projects_known_to_claude_found_in_any_folder(home: Path, tmp_path: Path) -> None:
    app = tmp_path / "somewhere-odd" / "app"
    make_skill(app / ".claude/skills", "odd")
    (home / ".claude.json").write_text(json.dumps({"projects": {str(app): {}, str(home): {}}}))
    found = scan(home, []).skills
    assert [(s.name, s.source, s.project) for s in found] == [
        ("odd", "project", str(app.resolve()))
    ]
    assert scan(home, [], explicit_roots=True).skills == []


def test_worktrees_known_to_claude_are_not_projects(home: Path, tmp_path: Path) -> None:
    app = tmp_path / "app"
    make_skill(app / ".claude/skills", "real")
    claude_wt = app / ".claude/worktrees/bold-x"
    make_skill(claude_wt / ".claude/skills", "real")
    git_wt = tmp_path / "other-wt"
    make_skill(git_wt / ".claude/skills", "real")
    (git_wt / ".git").write_text("gitdir: /somewhere")
    known: dict[str, dict[str, Any]] = {str(app): {}, str(claude_wt): {}, str(git_wt): {}}
    (home / ".claude.json").write_text(json.dumps({"projects": known}))
    found = scan(home, []).skills
    assert [s.project for s in found] == [str(app.resolve())]
