"""INI via configparser.

configparser throws comments and blank lines away when it writes, so it is used
for what it is good at (parsing, and defining what a valid file means) while saving
patches only the changed ``key = value`` lines of the original text. The patched
text is re-parsed with configparser to prove it says what the model says; if that
ever fails, the file is rewritten with ``ConfigParser.write`` (correct, but plain).
"""

from __future__ import annotations

import configparser
import copy
import io
import re
from typing import Any

from .base import Backend, FormatError

_NO_DEFAULT = "\x00cfgcommander-no-default\x00"  # so [DEFAULT] behaves like any section
_BOOL_WORDS = {"true": "false", "yes": "no", "on": "off"}
_BOOL_FALSE = {v: k for k, v in _BOOL_WORDS.items()}
_INT_RE = re.compile(r"[+-]?(0|[1-9]\d*)\Z")
_FLOAT_RE = re.compile(r"[+-]?\d+\.\d+([eE][+-]?\d+)?\Z")
_SECTION_RE = re.compile(r"\[(?P<header>.+)\]")
_OPTION_RE = re.compile(r"(?P<indent>\s*)(?P<key>.*?)(?P<delim>\s*[=:]\s*)(?P<value>.*)\Z", re.S)


def _parser() -> configparser.ConfigParser:
    parser = configparser.ConfigParser(
        interpolation=None,
        allow_no_value=True,
        default_section=_NO_DEFAULT,
    )
    parser.optionxform = str  # keep the case of keys
    return parser


def _typed(raw: str | None) -> Any:
    if raw is None:
        return None
    lowered = raw.lower()
    if lowered in _BOOL_WORDS:
        return True
    if lowered in _BOOL_FALSE:
        return False
    if _INT_RE.match(raw):
        return int(raw)
    if _FLOAT_RE.match(raw):
        return float(raw)
    return raw


def _match_case(word: str, like: str) -> str:
    if like.isupper():
        return word.upper()
    if like[:1].isupper():
        return word.capitalize()
    return word


def _raw(value: Any, original_raw: str | None) -> str | None:
    """Format a typed value as INI text, imitating how the original was written."""
    if value is None:
        return None
    if isinstance(value, bool):
        like = (original_raw or "true").lower()
        if like in _BOOL_WORDS:
            true_word, false_word = like, _BOOL_WORDS[like]
        elif like in _BOOL_FALSE:
            true_word, false_word = _BOOL_FALSE[like], like
        else:
            true_word, false_word = "true", "false"
        return _match_case(true_word if value else false_word, original_raw or "true")
    if isinstance(value, float):
        return repr(value)
    return str(value)


class IniDocument(dict):
    """section -> {key -> typed value}, plus the source text for comment-safe saving."""

    def __init__(self, text: str, parser: configparser.ConfigParser):
        super().__init__()
        self.text = text
        self.raw: dict[str, dict[str, str | None]] = {}
        for section in parser.sections():
            self.raw[section] = dict(parser.items(section, raw=True))
            self[section] = {key: _typed(value) for key, value in self.raw[section].items()}
        self.original = copy.deepcopy(dict(self))

    def raw_values(self) -> dict[str, dict[str, str | None]]:
        """Current content as the raw strings configparser should read back."""
        result: dict[str, dict[str, str | None]] = {}
        for section, options in self.items():
            result[section] = {}
            for key, value in options.items():
                original_raw = self.raw.get(section, {}).get(key)
                unchanged = (
                    section in self.original
                    and key in self.original[section]
                    and type(self.original[section][key]) is type(value)
                    and self.original[section][key] == value
                )
                result[section][key] = original_raw if unchanged else _raw(value, original_raw)
        return result


def _patch(text: str, original: dict, wanted: dict) -> str:
    """Rewrite only the value part of lines whose value changed."""
    lines = text.splitlines(keepends=True)
    output: list[str] = []
    section: str | None = None
    skip_deeper_than: int | None = None  # dropping continuation lines of a replaced value
    key_indent: int | None = None  # indent of the option we are inside, if any
    for line in lines:
        body = line.rstrip("\r\n")
        ending = line[len(body):]
        stripped = body.strip()
        indent = len(body) - len(body.lstrip())
        if skip_deeper_than is not None:
            if stripped and indent > skip_deeper_than:
                continue
            skip_deeper_than = None
        if not stripped or stripped[0] in "#;":
            output.append(line)
            continue
        if key_indent is not None and indent > key_indent:
            output.append(line)  # continuation of an untouched multi-line value
            continue
        header = _SECTION_RE.match(stripped)
        if header:
            section, key_indent = header.group("header"), None
            output.append(line)
            continue
        key_indent = indent
        match = _OPTION_RE.match(body)
        if match:
            key, delim = match.group("key").strip(), match.group("delim")
        else:
            key, delim = stripped, ""
        new = wanted.get(section, {}).get(key, ...) if section is not None else ...
        if new is ... or new == original.get(section, {}).get(key):
            output.append(line)
            continue
        prefix = (match.group("indent") if match else body[:indent]) + key
        if new is None:
            output.append(prefix + ending)
        else:
            continuation = "\n" + " " * (indent + 4)
            output.append(prefix + (delim or " = ") + new.replace("\n", continuation) + ending)
        skip_deeper_than = indent
    return "".join(output)


class IniBackend(Backend):
    name = "ini"
    extensions = (".ini", ".cfg", ".conf")

    def loads(self, text: str) -> Any:
        parser = _parser()
        try:
            parser.read_string(text)
        except configparser.Error as exc:
            raise FormatError(f"INI: {str(exc).splitlines()[0]}") from exc
        return IniDocument(text, parser)

    def sniffable(self, root: Any) -> bool:
        return len(root) > 0

    def dumps(self, root: Any) -> str:
        wanted = root.raw_values()
        patched = _patch(root.text, root.raw, wanted)
        check = _parser()
        try:
            check.read_string(patched)
            reread = {s: dict(check.items(s, raw=True)) for s in check.sections()}
        except configparser.Error:
            reread = None
        if reread == wanted:
            return patched
        # Safety net: never write a file that disagrees with the model.
        plain = _parser()
        for section, options in wanted.items():
            plain.add_section(section)
            for key, value in options.items():
                plain.set(section, key, value)
        buffer = io.StringIO()
        plain.write(buffer)
        return buffer.getvalue()
