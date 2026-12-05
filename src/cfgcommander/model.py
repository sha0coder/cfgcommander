"""The editable configuration tree. Knows nothing about the UI.

A node is addressed by a path: a tuple of table keys (str) and array indexes (int).
The tree itself is whatever the format backend parsed (tomlkit document, ruamel
CommentedMap, dict, ...); the model only relies on the mapping/sequence protocols,
which is what lets each backend keep its comments and layout.
"""

from __future__ import annotations

import copy
import os
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Callable

from .fields import (
    Field,
    Kind,
    ValidationError,
    is_sequence,
    kind_of,
    plain,
    same_value,
    temporal_type,
    unwrap_scalar,
)
from .formats import Backend, FormatError, detect, get_backend
from .schema import Schema, schema_types

NodePath = tuple
_MISSING = object()

_SCHEMA_KINDS = (
    ("boolean", Kind.BOOL),
    ("integer", Kind.INT),
    ("number", Kind.FLOAT),
    ("string", Kind.STRING),
)


class ConfigModel:
    def __init__(
        self,
        root: Any,
        backend: Backend,
        schema: Schema | None = None,
        path: Path | None = None,
        newline: str = "\n",
    ):
        if not isinstance(root, Mapping) and not is_sequence(root):
            raise FormatError("the top level of the config must be a table or an array")
        self.root = root
        self.backend = backend
        self.schema = schema
        self.path = path
        self.newline = newline
        self._listeners: list[Callable[[], None]] = []
        self._touched = False
        self._saved_text = self.dumps()

    # ------------------------------------------------------------------ loading

    @classmethod
    def loads(
        cls,
        text: str,
        fmt: str | None = None,
        schema: Schema | dict | None = None,
        path: str | Path | None = None,
    ) -> "ConfigModel":
        if fmt:
            backend = get_backend(fmt)
            root = backend.loads(text)
        else:
            backend, root = detect(path, text)
        if isinstance(schema, dict):
            schema = Schema(schema)
        return cls(root, backend, schema, Path(path) if path is not None else None)

    @classmethod
    def load(
        cls,
        path: str | Path,
        schema: str | Path | Schema | dict | None = None,
        fmt: str | None = None,
    ) -> "ConfigModel":
        path = Path(path)
        data = path.read_bytes()
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise FormatError(f"{path} is not UTF-8 text: {exc}") from exc
        newline = "\r\n" if "\r\n" in text else "\n"
        text = text.replace("\r\n", "\n")
        if isinstance(schema, (str, Path)):
            schema = Schema.load(schema)
        model = cls.loads(text, fmt=fmt, schema=schema, path=path)
        model.newline = newline
        return model

    # ---------------------------------------------------------------- observing

    def subscribe(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    @property
    def dirty(self) -> bool:
        """True when saving would write something different from what is on disk.

        Compared by content, so typing a value and then typing the old one back
        leaves the document clean.
        """
        return self._touched and self.dumps() != self._saved_text

    def _changed(self) -> None:
        self._touched = True
        self._notify()

    def _notify(self) -> None:
        for listener in list(self._listeners):
            listener()

    # ------------------------------------------------------------------ reading

    @property
    def format(self) -> str:
        return self.backend.name

    def node(self, path: NodePath = ()) -> Any:
        """The native node at ``path`` (raises KeyError/IndexError if it is gone)."""
        node = self.root
        for key in path:
            node = node[key]
        return node

    def exists(self, path: NodePath) -> bool:
        try:
            self.node(path)
        except (KeyError, IndexError, TypeError):
            return False
        return True

    def kind(self, path: NodePath = ()) -> Kind:
        node = self.node(path)
        kind = kind_of(node)
        if kind is Kind.ARRAY and len(node) == 0 and self._item_is_object(path):
            return Kind.TABLE_ARRAY
        return kind

    def keys(self, path: NodePath = ()) -> list:
        """Child keys of a table (in file order) or indexes of an array."""
        node = self.node(path)
        if isinstance(node, Mapping):
            return list(node.keys())
        if is_sequence(node):
            return list(range(len(node)))
        return []

    def get(self, path: NodePath) -> Any:
        """Plain Python value of a scalar node (dates come back as ISO strings)."""
        return plain(self.node(path))

    def to_plain(self, path: NodePath = ()) -> Any:
        """Deep copy of a subtree as plain dicts/lists/scalars."""
        node = self.node(path)
        if isinstance(node, Mapping):
            return {key: self.to_plain((*path, key)) for key in node.keys()}
        if is_sequence(node):
            return [self.to_plain((*path, index)) for index in range(len(node))]
        return plain(node)

    def summary(self, path: NodePath, limit: int = 40) -> str:
        """One-line description of a node, for menus and list rows."""
        node = self.node(path)
        kind = kind_of(node)
        if kind is Kind.TABLE:
            for name in ("name", "title", "id", "key", "label", "host"):
                if name in node and not kind_of(node[name]).is_container:
                    text = str(plain(node[name]))
                    break
            else:
                text = f"{len(node)} keys" if len(node) != 1 else "1 key"
        elif kind.is_container:
            if kind is Kind.ARRAY and 0 < len(node) <= 4 and not any(
                kind_of(node[i]).is_container for i in range(len(node))
            ):
                text = ", ".join(str(plain(node[i])) for i in range(len(node)))
            else:
                text = f"{len(node)} items" if len(node) != 1 else "1 item"
        else:
            value = plain(node)
            if value is None or isinstance(value, bool):
                text = {None: "null", True: "true", False: "false"}[value]
            else:
                text = str(value).replace("\n", "⏎")
        return text if len(text) <= limit else text[: limit - 1] + "…"

    # ------------------------------------------------------------------- schema

    def _schema_at(self, path: NodePath) -> dict:
        return self.schema.at(path) if self.schema else {}

    def _item_is_object(self, path: NodePath) -> bool:
        item = self._schema_at((*path, 0))
        return "object" in schema_types(item) or "properties" in item

    def description(self, path: NodePath) -> str | None:
        schema = self._schema_at(path)
        return schema.get("description") or schema.get("title")

    def field(self, path: NodePath) -> Field:
        """How the scalar at ``path`` should be edited."""
        return self._field(self.node(path), self._schema_at(path))

    def item_field(self, path: NodePath) -> Field:
        """How a new scalar item of the array at ``path`` should be edited."""
        node = self.node(path)
        schema = self._schema_at((*path, len(node)))
        if len(node):
            return self._field(node[len(node) - 1], schema)
        return self._field(_MISSING, schema)

    def _field(self, value: Any, schema: dict) -> Field:
        types = schema_types(schema)
        value = unwrap_scalar(value)
        kind = Kind.NULL if value is _MISSING else kind_of(value)
        nullable = "null" in types or value is None
        if kind is Kind.NULL:
            kind = next((k for name, k in _SCHEMA_KINDS if name in types), Kind.STRING)
        enum = schema.get("enum")
        if "const" in schema and enum is None:
            enum = [schema["const"]]
        if isinstance(enum, list) and any(isinstance(o, (dict, list)) for o in enum):
            enum = None
        if isinstance(enum, list) and None in enum:
            nullable = True
        minimum, maximum = schema.get("minimum"), schema.get("maximum")
        exclusive_min, exclusive_max = schema.get("exclusiveMinimum"), schema.get("exclusiveMaximum")
        if exclusive_min is True:  # draft-04 boolean form
            exclusive_min, minimum = minimum, None
        if exclusive_max is True:
            exclusive_max, maximum = maximum, None
        number = lambda v: v if isinstance(v, (int, float)) and not isinstance(v, bool) else None
        return Field(
            kind=kind,
            nullable=nullable,
            allow_float=kind is Kind.INT and "number" in types and "integer" not in types,
            enum=tuple(o for o in enum if o is not None) if isinstance(enum, list) and enum else None,
            minimum=number(minimum),
            maximum=number(maximum),
            exclusive_minimum=number(exclusive_min),
            exclusive_maximum=number(exclusive_max),
            title=schema.get("title"),
            description=schema.get("description"),
            default=schema.get("default") if not isinstance(schema.get("default"), (dict, list)) else None,
            temporal=None if value is _MISSING else temporal_type(value),
        )

    # ------------------------------------------------------------------ editing

    def set(self, path: NodePath, value: Any) -> bool:
        """Set a scalar. Returns True if the tree changed; raises ValidationError."""
        if not path:
            raise ValidationError("cannot replace the document root")
        parent = self.node(path[:-1])
        key = path[-1]
        old = parent[key]
        if kind_of(old).is_container:
            raise ValidationError("cannot overwrite a table or array with a scalar")
        new = self.field(path).parse(value)
        old_plain = unwrap_scalar(old)
        if temporal_type(old_plain) is not None:
            if new == old_plain:
                return False
        elif same_value(plain(old), new):
            return False
        parent[key] = self.backend.coerce(old, new)
        self._changed()
        return True

    def new_item(self, path: NodePath) -> Any:
        """A blank value suitable for appending to the array at ``path``."""
        node = self.node(path)
        if len(node):
            last = (*path, len(node) - 1)
            if kind_of(node[len(node) - 1]).is_container:
                return self._with_schema_defaults(_blank(self.to_plain(last)), (*path, len(node)))
            return self.item_field(path).zero()
        item_schema = self._schema_at((*path, 0))
        if item_schema and self.schema:
            return self.schema.default_for(item_schema)
        return ""

    def _with_schema_defaults(self, value: Any, path: NodePath) -> Any:
        """Replace blank scalars by what the schema asks for (default, first enum option...)."""
        if self.schema is None:
            return value
        if isinstance(value, dict):
            return {key: self._with_schema_defaults(item, (*path, key)) for key, item in value.items()}
        if isinstance(value, list):
            return value
        schema = self._schema_at(path)
        if not schema:
            return value
        field = self._field(value, schema)
        try:
            field.validate(value)
            if "default" not in schema:
                return value
        except ValidationError:
            pass
        return field.zero()

    def append(self, path: NodePath, value: Any = _MISSING) -> int:
        """Append an item to an array and return its index."""
        node = self.node(path)
        if not is_sequence(node):
            raise ValidationError("not an array")
        if value is _MISSING:
            value = self.new_item(path)
        elif not isinstance(value, (dict, list)):
            value = self.item_field(path).parse(value)
        self.backend.append(node, copy.deepcopy(value))
        self._changed()
        return len(node) - 1

    def delete(self, path: NodePath) -> None:
        """Delete the array item at ``path``."""
        parent = self.node(path[:-1])
        if not path or not is_sequence(parent) or not isinstance(path[-1], int):
            raise ValidationError("only array items can be deleted")
        parent[path[-1]]  # raise IndexError rather than delete a wrapped-around index
        self.backend.delete(parent, path[-1])
        self._changed()

    def move(self, path: NodePath, index: int, new_index: int) -> int:
        """Move an item within the array at ``path``; returns where it ended up."""
        node = self.node(path)
        if not is_sequence(node):
            raise ValidationError("not an array")
        new_index = max(0, min(len(node) - 1, new_index))
        if not 0 <= index < len(node) or new_index == index:
            return index
        step = 1 if new_index > index else -1
        for position in range(index, new_index, step):
            self.backend.swap(node, position, position + step)
        self._changed()
        return new_index

    # ------------------------------------------------------------------- saving

    def dumps(self) -> str:
        return self.backend.dumps(self.root)

    def save(self, path: str | Path | None = None) -> Path:
        """Write the document atomically, in its original format and line endings."""
        target = Path(path) if path is not None else self.path
        if target is None:
            raise ValueError("no file path to save to")
        text = self.dumps()
        if self.newline != "\n":
            text = text.replace("\r\n", "\n").replace("\n", self.newline)
        target = target.resolve() if target.exists() else target
        handle, temp_name = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8", newline="") as stream:
                stream.write(text)
            if target.exists():
                os.chmod(temp_name, target.stat().st_mode & 0o7777)
            os.replace(temp_name, target)
        except BaseException:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise
        if path is None or self.path is None:
            self.path = self.path or target
        self._touched = False
        self._saved_text = self.dumps()
        self._notify()
        return target


def _blank(value: Any) -> Any:
    """Same shape as ``value`` with every scalar reset to an empty value."""
    if isinstance(value, dict):
        return {key: _blank(item) for key, item in value.items()}
    if isinstance(value, list):
        return []
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return 0
    if isinstance(value, float):
        return 0.0
    if isinstance(value, str):
        return ""
    return value
