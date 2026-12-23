import json
from pathlib import Path

import pytest
from plugins import install_plugin

from skillwhisper.cli import main
from skillwhisper.scanner import Skill, scan
from skillwhisper.similar import COPY, SAME_NAME, SIMILAR, Finding, find_similar

INVOICE = "Create a client invoice as a PDF from a confirmed order"


def make(base: Path, name: str, desc: str = INVOICE, tags: str = "", body: str = "Do it.") -> Path:
    file = base / name / "SKILL.md"
    file.parent.mkdir(parents=True, exist_ok=True)
    extra = f"metadata:\n  tags: {tags}\n" if tags else ""
    file.write_text(f"---\nname: {name}\ndescription: {desc}\n{extra}---\n{body}\n", "utf-8")
    return file


def skills_of(home: Path, project: str) -> Path:
    return home / "projects" / project / ".claude" / "skills"


def scanned(home: Path) -> list[Skill]:
    return scan(home, [home / "projects"]).skills


def summary(findings: list[Finding]) -> list[tuple[str, list[str]]]:
    """Each finding as its kind and the skills in it, told apart by project or source."""
    return [
        (f.kind, sorted(Path(s.project).name if s.project else s.source for s in f.skills))
        for f in findings
    ]


def test_identical_copies_are_one_finding(tmp_path: Path) -> None:
    for project in ("app", "blog", "shop"):
        make(skills_of(tmp_path, project), "invoice")
    found = find_similar(scanned(tmp_path))
    assert summary(found) == [(COPY, ["app", "blog", "shop"])]
    assert found[0].alike == 1.0


def test_copies_that_differ_only_in_tags(tmp_path: Path) -> None:
    make(skills_of(tmp_path, "app"), "invoice")
    make(skills_of(tmp_path, "blog"), "invoice", tags="finance, pdf")
    assert summary(find_similar(scanned(tmp_path))) == [(COPY, ["app", "blog"])]


def test_line_endings_do_not_hide_a_copy(tmp_path: Path) -> None:
    file = make(skills_of(tmp_path, "app"), "invoice")
    make(skills_of(tmp_path, "blog"), "invoice")
    file.write_bytes(file.read_bytes().replace(b"\n", b"\r\n"))
    assert summary(find_similar(scanned(tmp_path))) == [(COPY, ["app", "blog"])]


def test_other_metadata_is_content(tmp_path: Path) -> None:
    make(skills_of(tmp_path, "app"), "invoice")
    file = make(skills_of(tmp_path, "blog"), "invoice", tags="pdf")
    file.write_text(file.read_text().replace("  tags: pdf", "  tags: pdf\n  version: '2'"))
    assert summary(find_similar(scanned(tmp_path))) == [(SAME_NAME, ["app", "blog"])]


def test_same_name_with_other_content(tmp_path: Path) -> None:
    make(
        skills_of(tmp_path, "app"),
        "deploy",
        "Build the container image, tag it and push it to the registry",
    )
    make(
        skills_of(tmp_path, "blog"),
        "deploy",
        "Publish the static pages of the blog with rsync over ssh",
    )
    found = find_similar(scanned(tmp_path))
    assert summary(found) == [(SAME_NAME, ["app", "blog"])]
    assert found[0].alike is not None and found[0].alike < 0.2


def test_two_copies_and_a_changed_one(tmp_path: Path) -> None:
    make(skills_of(tmp_path, "app"), "invoice")
    make(skills_of(tmp_path, "blog"), "invoice")
    make(skills_of(tmp_path, "shop"), "invoice", body="Do it differently.")
    found = find_similar(scanned(tmp_path))
    assert summary(found) == [(COPY, ["app", "blog"]), (SAME_NAME, ["app", "blog", "shop"])]
    assert found[1].alike == 1.0  # the text changed, the description did not


def test_promoted_skill_is_not_a_duplicate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SKILLWHISPER_HOME", str(tmp_path))
    make(skills_of(tmp_path, "app"), "invoice")
    assert main(["promote", "invoice"]) == 0
    assert (tmp_path / ".claude" / "skills" / "invoice").is_symlink()
    capsys.readouterr()
    assert main(["similar"]) == 0
    assert capsys.readouterr().out == "no repeated or similar skills found\n"


def test_renamed_copy_and_reworded_description(tmp_path: Path) -> None:
    make(skills_of(tmp_path, "app"), "invoice")
    make(skills_of(tmp_path, "blog"), "bill-maker")
    make(skills_of(tmp_path, "shop"), "receipts", "Create client invoices as PDF for an order")
    make(skills_of(tmp_path, "shop"), "tax-summary", "Add up taxes of a quarter, flag receipts")
    found = find_similar(scanned(tmp_path))
    names = [{s.name for s in f.skills} for f in found]
    assert {f.kind for f in found} == {SIMILAR}
    assert names[0] == {"invoice", "bill-maker"} and found[0].alike == 1.0
    assert {"invoice", "receipts"} in names
    assert not any("tax-summary" in n for n in names)


def test_copies_do_not_repeat_a_similar_pair(tmp_path: Path) -> None:
    for project in ("app", "blog", "shop"):
        make(skills_of(tmp_path, project), "invoice")
    make(skills_of(tmp_path, "shop"), "bill-maker")
    assert [f.kind for f in find_similar(scanned(tmp_path))] == [COPY, SIMILAR]


def test_plugin_skills_only_count_against_your_own(tmp_path: Path) -> None:
    for plugin in ("kit-a", "kit-b"):
        make(install_plugin(tmp_path, plugin), "invoice")
    make(install_plugin(tmp_path, "kit-a"), "bill-maker")
    assert find_similar(scanned(tmp_path)) == []
    make(skills_of(tmp_path, "app"), "invoice")
    found = find_similar(scanned(tmp_path))
    assert summary(found) == [(COPY, ["app", "plugin", "plugin"]), (SIMILAR, ["app", "plugin"])]


@pytest.mark.parametrize("desc", ["Deploy the app", "''", "合同审查与风险提示，生成修改建议"])
def test_short_empty_or_unreadable_descriptions_are_not_compared(tmp_path: Path, desc: str) -> None:
    make(skills_of(tmp_path, "app"), "one", desc)
    make(skills_of(tmp_path, "blog"), "two", desc)
    assert find_similar(scanned(tmp_path)) == []
    make(skills_of(tmp_path, "shop"), "one", desc)  # a copy is still a copy
    assert summary(find_similar(scanned(tmp_path))) == [(COPY, ["app", "shop"])]


def test_broken_files_are_compared_as_text(tmp_path: Path) -> None:
    for project, text in (("app", "no frontmatter"), ("blog", "no frontmatter"), ("shop", "other")):
        make(skills_of(tmp_path, project), "invoice").write_text(text)
    found = find_similar(scanned(tmp_path))
    assert summary(found) == [(COPY, ["app", "blog"]), (SAME_NAME, ["app", "blog", "shop"])]
    assert found[1].alike == 1.0  # none of them has a description


def test_files_in_another_encoding_are_compared_byte_by_byte(tmp_path: Path) -> None:
    for project, body in (("app", b"a\xf1o"), ("blog", b"a\xfao"), ("shop", b"a\xf1o")):
        file = make(skills_of(tmp_path, project), "invoice")
        file.write_bytes(file.read_bytes() + body)
    found = find_similar(scanned(tmp_path))
    assert summary(found) == [(COPY, ["app", "shop"]), (SAME_NAME, ["app", "blog", "shop"])]


@pytest.mark.parametrize(
    ("first", "second", "alike"),
    [
        ("合同审查与风险提示", "合同审查与风险提示", 1.0),
        ("合同审查与风险提示", "生成修改建议", None),
        ("Deploy the app", "Release the site", None),
    ],
)
def test_same_name_with_descriptions_that_cannot_be_compared(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    first: str,
    second: str,
    alike: float | None,
) -> None:
    make(skills_of(tmp_path, "app"), "deploy", first, body="One.")
    make(skills_of(tmp_path, "blog"), "deploy", second, body="Two.")
    (found,) = find_similar(scanned(tmp_path))
    assert (found.kind, found.alike) == (SAME_NAME, alike)
    monkeypatch.setenv("SKILLWHISPER_HOME", str(tmp_path))
    assert main(["similar"]) == 0
    assert ("alike" in capsys.readouterr().out) == (alike is not None)


def test_files_deleted_since_the_scan_are_left_out(tmp_path: Path) -> None:
    make(skills_of(tmp_path, "app"), "bill-maker")
    make(skills_of(tmp_path, "app"), "invoice")
    gone = make(skills_of(tmp_path, "blog"), "invoice")
    skills = scanned(tmp_path)
    gone.unlink()
    assert [f.kind for f in find_similar(skills)] == [SIMILAR]
    (skills_of(tmp_path, "app") / "bill-maker" / "SKILL.md").unlink()
    assert find_similar(skills) == []


def test_command_reports_and_never_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("SKILLWHISPER_HOME", str(tmp_path))
    files = [make(skills_of(tmp_path, p), "invoice", body=p) for p in ("app", "blog")]
    before = [(f.read_bytes(), f.stat().st_mtime_ns) for f in files]
    assert main(["similar"]) == 0
    out = capsys.readouterr().out
    assert "invoice: same name, different content (descriptions 100% alike)" in out
    assert "project  app  " in out and str(files[1]) in out
    assert main(["similar", "--json"]) == 0
    (finding,) = json.loads(capsys.readouterr().out)
    assert finding["kind"] == "same-name" and finding["alike"] == 1.0
    assert [s["path"] for s in finding["skills"]] == [str(f) for f in files]
    assert [(f.read_bytes(), f.stat().st_mtime_ns) for f in files] == before
