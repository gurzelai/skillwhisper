"""Tag parsing, normalization and validation.

Tags live in a skill's SKILL.md frontmatter as `metadata.tags`, a comma-separated
string (the Agent Skills spec requires metadata values to be strings).
"""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
import unicodedata
from pathlib import Path
from typing import Any

import yaml

TAG_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")
MAX_TAG_LEN = 30
MAX_TAGS = 10
MAX_PARSED_TAGS = 50  # untrusted files: never build huge lists
MAX_FRONTMATTER = 64 * 1024


def normalize_tag(raw: str) -> str:
    """Lowercase, strip accents, spaces/underscores to dashes: 'Café Ñ' -> 'cafe-n'."""
    text = unicodedata.normalize("NFKD", raw).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[\s_]+", "-", text.strip().lower())


def is_valid_tag(tag: str) -> bool:
    return bool(TAG_RE.match(tag)) and len(tag) <= MAX_TAG_LEN


def parse_tags(value: object) -> list[str]:
    """Read `metadata.tags` as found on disk (string or list), normalized and deduplicated.

    Lenient on purpose: used when reading, never raises.
    """
    if isinstance(value, str):
        items: list[object] = list(value.split(","))
    elif isinstance(value, list):
        items = [v for v in value if isinstance(v, str | int) and not isinstance(v, bool)]
    else:
        return []
    tags: list[str] = []
    for item in items[:MAX_PARSED_TAGS]:
        tag = normalize_tag(str(item))
        # tags that break the format are ignored (and dropped on the next edit), so they
        # can never block editing the valid ones
        if is_valid_tag(tag) and tag not in tags:
            tags.append(tag)
    return tags[:MAX_TAGS]


def ensure_safe_yaml(text: str) -> None:
    """Reject untrusted frontmatter that is huge or uses aliases (billion-laughs). ValueError."""
    if len(text.encode("utf-8")) > MAX_FRONTMATTER:
        raise ValueError(f"frontmatter is larger than {MAX_FRONTMATTER // 1024} KB")
    try:
        if any(isinstance(e, yaml.AliasEvent) for e in yaml.parse(text)):
            raise ValueError("YAML aliases are not supported")
    except yaml.YAMLError:
        pass  # invalid YAML is reported by the caller's own parse


def validate_tags(raw_tags: list[str]) -> list[str]:
    """Normalize and validate tags given by the user. Raises ValueError with a clear message."""
    tags: list[str] = []
    for raw in raw_tags:
        tag = normalize_tag(raw)
        if not TAG_RE.match(tag):
            raise ValueError(f"invalid tag {raw!r}: use letters, numbers and dashes")
        if len(tag) > MAX_TAG_LEN:
            raise ValueError(f"tag {raw!r} is longer than {MAX_TAG_LEN} characters")
        if tag not in tags:
            tags.append(tag)
    if len(tags) > MAX_TAGS:
        raise ValueError(f"a skill can have at most {MAX_TAGS} tags")
    return tags


class TagEditError(Exception):
    """Base class for errors editing a SKILL.md; the message is user-facing."""


class FileChangedError(TagEditError):
    """The file differs from the version that was scanned."""


class UnsupportedFormatError(TagEditError):
    """The frontmatter can't be edited safely; the user must edit it by hand."""


def file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _unsupported(reason: str) -> UnsupportedFormatError:
    return UnsupportedFormatError(
        f"cannot edit tags automatically ({reason}); edit SKILL.md by hand"
    )


def _edit_frontmatter(fm: list[str], tags: list[str]) -> list[str]:
    """Return the new frontmatter lines, touching only the lines that hold the tags."""
    value = f'tags: "{", ".join(tags)}"'
    start = next((i for i, ln in enumerate(fm) if ln.startswith("metadata:")), None)
    if start is None:
        return fm + ["metadata:", f"  {value}"] if tags else fm
    if fm[start][len("metadata:") :].strip():
        raise _unsupported("metadata is not a plain block")
    end = start + 1
    while end < len(fm) and fm[end].startswith((" ", "\t")):
        end += 1
    children = fm[start + 1 : end]
    if any(ln.startswith("\t") or ln.lstrip(" ").startswith(("#", "\t")) for ln in children):
        raise _unsupported("comment or tab indentation inside metadata")
    pad = " " * (_indent(children[0]) if children else 2)
    # shortcut: blank lines end the metadata block; the YAML check below catches the rest
    old = next(
        (i for i, ln in enumerate(children) if ln == f"{pad}tags:" or ln.startswith(f"{pad}tags:")),
        None,
    )
    if old is None:
        new_children = children + [pad + value] if tags else children
    else:
        stop = old + 1
        while stop < len(children) and (
            _indent(children[stop]) > len(pad)
            or (_indent(children[stop]) == len(pad) and children[stop].lstrip().startswith("- "))
        ):
            stop += 1
        new_children = children[:old] + ([pad + value] if tags else []) + children[stop:]
    head = [fm[start]] if new_children else []
    return fm[:start] + head + new_children + fm[end:]


def _check_unchanged(old_fm: str, new_fm: str, tags: list[str]) -> None:
    """Refuse to write unless only metadata.tags changed, as parsed by YAML."""
    try:
        old: Any = yaml.safe_load(old_fm) or {}
        new: Any = yaml.safe_load(new_fm) or {}
        old_meta = old.get("metadata") or {}
        new_meta = new.get("metadata") or {}
        rest = {k: v for k, v in old.items() if k != "metadata"}
        same_rest = rest == {k: v for k, v in new.items() if k != "metadata"}
        same_meta = {k: v for k, v in old_meta.items() if k != "tags"} == {
            k: v for k, v in new_meta.items() if k != "tags"
        }
        ok = same_rest and same_meta and parse_tags(new_meta.get("tags")) == tags
        ok = ok and (bool(tags) or "tags" not in new_meta)
    except (yaml.YAMLError, AttributeError) as exc:
        raise _unsupported("frontmatter is not a plain mapping") from exc
    if not ok:
        raise _unsupported("the edit would change other fields")


def _atomic_write(path: Path, data: bytes) -> None:
    path = path.resolve()  # a symlinked SKILL.md must stay a symlink: write to its target
    st = path.stat()
    if not os.access(path.parent, os.W_OK):
        raise TagEditError(f"cannot write in {path.parent}: permission denied")
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp_path = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.chmod(tmp_path, st.st_mode & 0o7777)
            # keep the old mtime: tagging is not authoring, and the bulk-copy heuristic in
            # the scanner would mark several skills tagged in one minute as installed
            os.utime(tmp_path, ns=(st.st_atime_ns, st.st_mtime_ns))
            os.replace(tmp_path, path)
        except BaseException:
            tmp_path.unlink(missing_ok=True)
            raise


def set_tags(skill_md: Path, tags: list[str], expected_sha256: str) -> None:
    """Set `metadata.tags` in a SKILL.md, changing nothing else. Raises TagEditError/ValueError."""
    tags = validate_tags(tags)
    raw = skill_md.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise FileChangedError("SKILL.md changed since the last scan; rescan and retry")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise _unsupported("file is not UTF-8") from exc
    bom = "\ufeff" if text.startswith("\ufeff") else ""
    text = text.removeprefix("\ufeff")
    if "\r" in text:
        raise _unsupported("CRLF line endings")
    lines = text.split("\n")
    close = next((i for i in range(1, len(lines)) if lines[i].rstrip() == "---"), None)
    if lines[0] != "---" or close is None:
        raise _unsupported("no frontmatter")
    fm = lines[1:close]
    try:
        ensure_safe_yaml("\n".join(fm))
    except ValueError as exc:
        raise UnsupportedFormatError(f"{exc}; edit SKILL.md by hand") from exc
    new_fm = _edit_frontmatter(fm, tags)
    if new_fm == fm:
        return
    _check_unchanged("\n".join(fm), "\n".join(new_fm), tags)
    new_text = "\n".join([lines[0], *new_fm, *lines[close:]])
    _atomic_write(skill_md, (bom + new_text).encode("utf-8"))
