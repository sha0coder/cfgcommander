"""JSON via the stdlib parser, with a writer that imitates the source layout.

JSON has no comments, but files still have a shape worth keeping: the indent
width, and which objects/arrays were written on a single line. Those are
detected from the source text and reproduced on save, so an edit shows up as a
one-line diff instead of a reformatted file.
"""

from __future__ import annotations

import json
import re
from typing import Any

from .base import Backend, FormatError

_STRING_RE = re.compile(r'"(?:\\.|[^"\\])*"')
_WILDCARD = "*"  # stands for "any index" in a layout pattern


class JsonDocument(dict):
    """Root object that remembers how the source text was laid out."""

    style: dict


class JsonArrayDocument(list):
    style: dict


def _inline_patterns(text: str) -> set[tuple]:
    """Paths (array indexes generalised) of non-empty containers written on one line."""
    seen: dict[tuple, bool] = {}
    stack: list[dict] = []
    line = 0
    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if char == "\n":
            line += 1
        elif char == '"':
            match = _STRING_RE.match(text, i)
            end = match.end() if match else n
            rest = text[end:end + 64].lstrip()
            if stack and stack[-1]["object"] and rest.startswith(":"):
                stack[-1]["key"] = json.loads(text[i:end])
            i = end
            continue
        elif char in "{[":
            if stack:
                parent = stack[-1]
                pattern = (*parent["pattern"], parent["key"] if parent["object"] else _WILDCARD)
            else:
                pattern = ()
            stack.append({"pattern": pattern, "line": line, "object": char == "{", "key": None, "start": i})
        elif char in "}]" and stack:
            frame = stack.pop()
            if text[frame["start"] + 1:i].strip():
                seen.setdefault(frame["pattern"], frame["line"] == line)
        i += 1
    return {pattern for pattern, inline in seen.items() if inline}


def _detect_style(text: str) -> dict:
    bare = _STRING_RE.sub('""', text)
    indent_match = re.search(r"\n([ \t]+)\S", text)
    return {
        "indent": indent_match.group(1) if indent_match else "  ",
        "inline": _inline_patterns(text),
        "key_separator": ":" if re.search(r'":\S', bare) and '": ' not in bare else ": ",
        "item_separator": "," if re.search(r",\S", bare) and ", " not in bare else ", ",
        "ensure_ascii": text.isascii(),
        # `{ "a": 1 }` instead of `{"a": 1}` for objects kept on one line
        "brace_padding": bool(re.search(r'\{ +"', bare)) and not re.search(r'\{"', bare),
        "trailing_newline": text.endswith("\n"),
    }


def _emit_inline(value: Any, style: dict) -> str:
    if isinstance(value, dict) and value:
        body = style["item_separator"].join(
            json.dumps(str(key), ensure_ascii=style["ensure_ascii"])
            + style["key_separator"]
            + _emit_inline(item, style)
            for key, item in value.items()
        )
        return "{ " + body + " }" if style.get("brace_padding") else "{" + body + "}"
    if isinstance(value, list) and value:
        return "[" + style["item_separator"].join(_emit_inline(item, style) for item in value) + "]"
    return json.dumps(value, ensure_ascii=style["ensure_ascii"])


def _emit(value: Any, pattern: tuple, level: int, style: dict) -> str:
    multiline = isinstance(value, (dict, list)) and len(value) > 0 and pattern not in style["inline"]
    if not multiline:
        return _emit_inline(value, style)
    pad = style["indent"] * (level + 1)
    if isinstance(value, dict):
        parts = [
            pad
            + json.dumps(str(key), ensure_ascii=style["ensure_ascii"])
            + style["key_separator"]
            + _emit(item, (*pattern, key), level + 1, style)
            for key, item in value.items()
        ]
        open_, close = "{", "}"
    else:
        parts = [pad + _emit(item, (*pattern, _WILDCARD), level + 1, style) for item in value]
        open_, close = "[", "]"
    return open_ + "\n" + ",\n".join(parts) + "\n" + style["indent"] * level + close


class JsonBackend(Backend):
    name = "json"
    extensions = (".json",)

    def loads(self, text: str) -> Any:
        try:
            data = json.loads(text)
        except ValueError as exc:
            raise FormatError(f"JSON: {exc}") from exc
        if isinstance(data, dict):
            root: Any = JsonDocument(data)
        elif isinstance(data, list):
            root = JsonArrayDocument(data)
        else:
            raise FormatError("JSON: the top level must be an object or an array")
        root.style = _detect_style(text)
        return root

    def dumps(self, root: Any) -> str:
        style = getattr(root, "style", None) or _detect_style("{\n}\n")
        return _emit(root, (), 0, style) + ("\n" if style["trailing_newline"] else "")
