"""YAML via ruamel.yaml round-trip mode, which keeps comments, order and quoting."""

from __future__ import annotations

import io
import re
from typing import Any

from ruamel.yaml import YAML
from ruamel.yaml.comments import CommentedMap, CommentedSeq
from ruamel.yaml.error import YAMLError
from ruamel.yaml.scalarstring import ScalarString

from .base import Backend, FormatError


def _detect_indent(text: str) -> tuple[int, int, int]:
    """Guess (mapping, sequence, offset) indentation so re-dumping matches the source."""
    mapping = 0
    offset: int | None = None
    parent_indent: int | None = None  # indent of the last "key:" line with no inline value
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        is_item = stripped == "-" or stripped.startswith("- ")
        if parent_indent is not None and indent >= parent_indent:
            if is_item and offset is None:
                offset = indent - parent_indent
            elif not is_item and not mapping and indent > parent_indent:
                mapping = indent - parent_indent
        parent_indent = indent if re.search(r":\s*(#.*)?$", stripped) and not is_item else None
        if mapping and offset is not None:
            break
    mapping = mapping or 2
    offset = offset or 0
    return mapping, offset + 2, offset


class YamlBackend(Backend):
    name = "yaml"
    extensions = (".yaml", ".yml")

    def _yaml(self, text: str = "") -> YAML:
        yaml = YAML(typ="rt")
        yaml.preserve_quotes = True
        yaml.width = 1_000_000  # never re-wrap long lines
        mapping, sequence, offset = _detect_indent(text)
        yaml.indent(mapping=mapping, sequence=sequence, offset=offset)
        yaml.explicit_start = bool(re.match(r"(?:\s*#[^\n]*\n|\s*\n)*---", text))
        return yaml

    def loads(self, text: str) -> Any:
        yaml = self._yaml(text)
        try:
            root = yaml.load(text)
        except YAMLError as exc:
            raise FormatError(f"YAML: {exc}") from exc
        if root is None:
            root = CommentedMap()
        if not isinstance(root, (CommentedMap, CommentedSeq)):
            raise FormatError("YAML: the top level must be a mapping or a sequence")
        root._cfgcommander_yaml = yaml  # reuse the detected style when dumping
        return root

    def dumps(self, root: Any) -> str:
        yaml = getattr(root, "_cfgcommander_yaml", None) or self._yaml()
        buffer = io.StringIO()
        yaml.dump(root, buffer)
        return buffer.getvalue()

    def coerce(self, old: Any, new: Any) -> Any:
        if isinstance(old, ScalarString) and isinstance(new, str) and "\n" not in new:
            return type(old)(new)  # keep 'single' / "double" quoting
        return new

    def wrap(self, value: Any) -> Any:
        if isinstance(value, dict):
            wrapped = CommentedMap()
            for key, item in value.items():
                wrapped[key] = self.wrap(item)
            return wrapped
        if isinstance(value, list):
            wrapped_seq = CommentedSeq()
            wrapped_seq.extend(self.wrap(item) for item in value)
            return wrapped_seq
        return value

    def swap(self, seq: Any, i: int, j: int) -> None:
        a, b = seq[i], seq[j]
        list.__setitem__(seq, i, b)
        list.__setitem__(seq, j, a)
        comments = getattr(getattr(seq, "ca", None), "items", None)
        if isinstance(comments, dict):  # end-of-line comments are stored per index
            ci, cj = comments.pop(i, None), comments.pop(j, None)
            if ci is not None:
                comments[j] = ci
            if cj is not None:
                comments[i] = cj
