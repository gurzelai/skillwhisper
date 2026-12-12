from pathlib import Path

import pytest

from skillwhisper.tags import (
    FileChangedError,
    TagEditError,
    UnsupportedFormatError,
    file_sha256,
    normalize_tag,
    parse_tags,
    set_tags,
    validate_tags,
)

BODY = "\n# Title\n\nBody text with `code`\n"


def make(tmp_path: Path, frontmatter: str) -> Path:
    path = tmp_path / "SKILL.md"
    path.write_text(f"---\n{frontmatter}---\n{BODY}", encoding="utf-8")
    return path


def edit(path: Path, tags: list[str]) -> str:
    set_tags(path, tags, file_sha256(path))
    return path.read_text(encoding="utf-8")


def test_normalize_tag() -> None:
    assert normalize_tag("  Café Ñ_Ok ") == "cafe-n-ok"


def test_parse_tags_string_list_and_junk() -> None:
    assert parse_tags("Café, cafe, , A b") == ["cafe", "a-b"]
    assert parse_tags(["X", "x", 3]) == ["x", "3"]
    assert parse_tags(None) == []


def test_validate_tags() -> None:
    assert validate_tags(["Año", "ano", "b"]) == ["ano", "b"]
    with pytest.raises(ValueError):
        validate_tags(["bad!"])
    with pytest.raises(ValueError):
        validate_tags(["a" * 31])
    with pytest.raises(ValueError):
        validate_tags([f"t{i}" for i in range(11)])


def test_insert_when_no_metadata(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\ndescription: d\n")
    out = edit(path, ["a", "b"])
    assert out == f'---\nname: x\ndescription: d\nmetadata:\n  tags: "a, b"\n---\n{BODY}'


def test_empty_tags_without_metadata_leaves_file_untouched(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\n")
    before = path.read_bytes()
    assert edit(path, []) == before.decode()
    assert path.read_bytes() == before


def test_replace_existing_line(tmp_path: Path) -> None:
    path = make(tmp_path, 'name: x\nmetadata:\n  tags: "old"\nother: 1\n')
    out = edit(path, ["new", "tag"])
    assert out == f'---\nname: x\nmetadata:\n  tags: "new, tag"\nother: 1\n---\n{BODY}'


def test_replace_yaml_list(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\nmetadata:\n  tags:\n    - a\n    - b\n  author: me\n")
    out = edit(path, ["c"])
    assert out == f'---\nname: x\nmetadata:\n  tags: "c"\n  author: me\n---\n{BODY}'


def test_add_tags_to_metadata_with_other_keys(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\nmetadata:\n    author: me\n    version: '1'\nz: 2\n")
    out = edit(path, ["a"])
    assert out == (
        f"---\nname: x\nmetadata:\n    author: me\n    version: '1'\n"
        f'    tags: "a"\nz: 2\n---\n{BODY}'
    )


def test_remove_all_tags_keeps_other_metadata(tmp_path: Path) -> None:
    path = make(tmp_path, 'name: x\nmetadata:\n  author: me\n  tags: "a"\n')
    assert edit(path, []) == f"---\nname: x\nmetadata:\n  author: me\n---\n{BODY}"


def test_remove_all_tags_drops_empty_metadata(tmp_path: Path) -> None:
    path = make(tmp_path, 'name: x\nmetadata:\n  tags: "a"\ndescription: d\n')
    assert edit(path, []) == f"---\nname: x\ndescription: d\n---\n{BODY}"


def test_body_and_other_bytes_identical(tmp_path: Path) -> None:
    fm = "name: x\n# top comment\ndescription: 'ñ  spaced'   \n"
    path = make(tmp_path, fm)
    out = edit(path, ["a"])
    assert out.startswith(f"---\n{fm}") and out.endswith(f"---\n{BODY}")


@pytest.mark.parametrize(
    "content",
    [
        b"---\r\nname: x\r\n---\r\nbody\r\n",
        b"no frontmatter\n",
        b"---\nname: x\nmetadata: {tags: a}\n---\nbody\n",
        b"---\nname: x\nmetadata:\n  # note\n  author: me\n---\nbody\n",
        b"---\nname: x\nmetadata:\n\tauthor: me\n---\nbody\n",
        b"---\nname: x\n",
        b"---\nname: \xff\n---\n",
    ],
)
def test_unsupported_formats_leave_file_unchanged(tmp_path: Path, content: bytes) -> None:
    path = tmp_path / "SKILL.md"
    path.write_bytes(content)
    with pytest.raises(UnsupportedFormatError):
        set_tags(path, ["a"], file_sha256(path))
    assert path.read_bytes() == content


def test_file_changed(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\n")
    stale = file_sha256(path)
    path.write_text("---\nname: y\n---\n", encoding="utf-8")
    with pytest.raises(FileChangedError):
        set_tags(path, ["a"], stale)


def test_invalid_tag_raises_value_error(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\n")
    with pytest.raises(ValueError):
        set_tags(path, ["bad tag!"], file_sha256(path))


def test_atomic_write_leaves_no_temp_files_and_keeps_mode(tmp_path: Path) -> None:
    path = make(tmp_path, "name: x\n")
    path.chmod(0o640)
    edit(path, ["a"])
    assert [p.name for p in tmp_path.iterdir()] == ["SKILL.md"]
    assert path.stat().st_mode & 0o777 == 0o640


BOMB = (
    "a: &a [x,x,x,x,x,x,x,x,x]\nb: &b [*a,*a,*a,*a,*a,*a,*a,*a,*a]\n"
    "metadata:\n  tags: ops\nc: [*b,*b,*b,*b,*b,*b,*b,*b,*b]\n"
)


def test_parse_tags_ignores_odd_items_and_caps() -> None:
    assert parse_tags(["a", {"x": 1}, ["y"], None, True, 7]) == ["a", "7"]
    assert len(parse_tags([f"t{i}" for i in range(500)])) == 10


def test_aliases_rejected_by_set_tags(tmp_path: Path) -> None:
    f = tmp_path / "SKILL.md"
    f.write_text(f"---\nname: s\ndescription: d\n{BOMB}---\nb\n")
    with pytest.raises(UnsupportedFormatError, match="aliases"):
        set_tags(f, ["new"], file_sha256(f))


def test_huge_frontmatter_rejected_by_set_tags(tmp_path: Path) -> None:
    f = tmp_path / "SKILL.md"
    f.write_text("---\nname: s\ndescription: " + "x" * 70_000 + "\n---\nb\n")
    with pytest.raises(UnsupportedFormatError, match="larger"):
        set_tags(f, ["new"], file_sha256(f))


def test_tag_cannot_start_with_a_dash() -> None:
    with pytest.raises(ValueError):
        validate_tags(["-dash"])
    with pytest.raises(ValueError):
        validate_tags(["---"])


def test_invalid_or_excess_tags_on_disk_do_not_block_editing(tmp_path: Path) -> None:
    path = make(tmp_path, "name: s\ndescription: d\nmetadata:\n  tags: Finance, bad_tag!, x\n")
    assert parse_tags("Finance, bad_tag!, x") == ["finance", "x"]
    assert 'tags: "x"' in edit(path, ["x"])
    many = ", ".join(f"t{i}" for i in range(14))
    assert len(parse_tags(many)) == 10


def test_bom_file_can_be_edited_and_keeps_its_bom(tmp_path: Path) -> None:
    path = tmp_path / "SKILL.md"
    path.write_bytes(b"\xef\xbb\xbf---\nname: s\ndescription: d\n---\nbody\n")
    edit(path, ["ops"])
    raw = path.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf---\n")
    assert b'tags: "ops"' in raw


def test_unwritable_folder_gives_a_clear_error(tmp_path: Path) -> None:
    import os

    path = make(tmp_path, "name: s\ndescription: d\n")
    tmp_path.chmod(0o555)
    try:
        if os.access(tmp_path, os.W_OK):
            pytest.skip("running as a user that ignores permissions")
        with pytest.raises(TagEditError, match="permission denied"):
            edit(path, ["ops"])
    finally:
        tmp_path.chmod(0o755)
