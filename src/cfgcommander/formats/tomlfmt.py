"""TOML via tomlkit, which keeps comments, whitespace and ordering."""

from __future__ import annotations

from typing import Any

import tomlkit
from tomlkit.exceptions import TOMLKitError
from tomlkit.items import AoT, Table, Whitespace

from .base import Backend, FormatError


class TomlBackend(Backend):
    name = "toml"
    extensions = (".toml",)

    def loads(self, text: str) -> Any:
        try:
            return tomlkit.parse(text)
        except (TOMLKitError, ValueError) as exc:
            raise FormatError(f"TOML: {exc}") from exc

    def dumps(self, root: Any) -> str:
        return tomlkit.dumps(root)

    # In an array of tables the blank line separating two [[blocks]] is stored
    # as trailing whitespace of the first one. The helpers below keep those
    # separators attached to the position, not to the table that moves.

    def append(self, seq: Any, value: Any) -> None:
        if isinstance(seq, AoT) and isinstance(value, dict):
            table = tomlkit.item(value)
            if len(seq):
                last = seq[len(seq) - 1]
                separator = _take_trailing_blank(seq[0]) if len(seq) > 1 else "\n"
                if len(seq) > 1:
                    _give_trailing_blank(seq[0], separator)
                tail = _take_trailing_blank(last)
                _give_trailing_blank(last, separator or "\n")
                _give_trailing_blank(table, tail)
            seq.append(table)
        else:
            seq.append(value)

    def delete(self, seq: Any, index: int) -> None:
        if isinstance(seq, AoT) and index == len(seq) - 1 and index > 0:
            tail = _take_trailing_blank(seq[index])
            _take_trailing_blank(seq[index - 1])
            _give_trailing_blank(seq[index - 1], tail)
        del seq[index]

    def swap(self, seq: Any, i: int, j: int) -> None:
        if isinstance(seq, AoT):
            # Move the Table objects themselves so their inner comments travel with them.
            i, j = sorted((i, j))
            low, high = seq[i], seq[j]
            low_tail, high_tail = _take_trailing_blank(low), _take_trailing_blank(high)
            del seq[j]
            del seq[i]
            seq.insert(i, high)
            seq.insert(j, low)
            _give_trailing_blank(high, low_tail)
            _give_trailing_blank(low, high_tail)
        else:
            a, b = _unwrap(seq[i]), _unwrap(seq[j])
            seq[i], seq[j] = b, a


def _last_body(table: Any) -> list | None:
    """The item list that ends a table's text (descending into a final sub-table)."""
    for _ in range(32):
        if not isinstance(table, Table):
            return None
        body = table.value.body
        if body and isinstance(body[-1][1], Table):
            table = body[-1][1]
            continue
        return body
    return None


def _take_trailing_blank(table: Any) -> str:
    body = _last_body(table)
    removed = ""
    while body and body[-1][0] is None and isinstance(body[-1][1], Whitespace):
        removed = body.pop()[1].as_string() + removed
    return removed


def _give_trailing_blank(table: Any, blank: str) -> None:
    body = _last_body(table)
    if blank and body is not None:
        body.append((None, Whitespace(blank)))


def _unwrap(value: Any) -> Any:
    unwrap = getattr(value, "unwrap", None)
    return unwrap() if callable(unwrap) else value
