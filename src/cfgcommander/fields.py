"""Value kinds and per-field parsing/validation. No UI and no file format code here."""

from __future__ import annotations

import datetime as _dt
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Any


class ValidationError(ValueError):
    """A value does not fit its field (wrong type, out of range, not in the enum)."""


class Kind(str, Enum):
    TABLE = "table"
    TABLE_ARRAY = "table_array"  # array whose items are all tables ([[x]] in TOML)
    ARRAY = "array"
    BOOL = "bool"
    INT = "int"
    FLOAT = "float"
    STRING = "string"
    NULL = "null"

    @property
    def is_container(self) -> bool:
        return self in (Kind.TABLE, Kind.TABLE_ARRAY, Kind.ARRAY)


_TRUE = {"true", "yes", "on", "1"}
_FALSE = {"false", "no", "off", "0"}


def unwrap_scalar(value: Any) -> Any:
    """Strip format-library wrappers (e.g. tomlkit's Bool item) from a scalar."""
    if isinstance(value, (Mapping, list, tuple)):
        return value
    unwrap = getattr(value, "unwrap", None)
    return unwrap() if callable(unwrap) else value


def is_bool(value: Any) -> bool:
    return isinstance(value, bool) or type(value).__name__ == "ScalarBoolean"


def is_sequence(value: Any) -> bool:
    return isinstance(value, Sequence) and not isinstance(value, (str, bytes, bytearray))


def temporal_type(value: Any) -> type | None:
    """The stdlib date/time base class of a value, if it is one."""
    for cls in (_dt.datetime, _dt.date, _dt.time):  # datetime first: it subclasses date
        if isinstance(value, cls):
            return cls
    return None


def kind_of(value: Any) -> Kind:
    if isinstance(value, Mapping):
        return Kind.TABLE
    if is_sequence(value):
        items = [value[i] for i in range(len(value))]
        if items and all(isinstance(item, Mapping) for item in items):
            return Kind.TABLE_ARRAY
        return Kind.ARRAY
    value = unwrap_scalar(value)
    if value is None:
        return Kind.NULL
    if is_bool(value):
        return Kind.BOOL
    if isinstance(value, int):
        return Kind.INT
    if isinstance(value, float):
        return Kind.FLOAT
    return Kind.STRING


def plain(value: Any) -> Any:
    """Convert a native scalar into a plain Python value the UI can show."""
    value = unwrap_scalar(value)
    if value is None:
        return None
    if is_bool(value):
        return bool(value)
    if isinstance(value, int):
        return int(value)
    if isinstance(value, float):
        return float(value)
    if temporal_type(value) is not None:
        return value.isoformat()
    return str(value)


def same_value(a: Any, b: Any) -> bool:
    """Equality that does not confuse 1, 1.0 and True."""
    a, b = unwrap_scalar(a), unwrap_scalar(b)
    if is_bool(a) != is_bool(b):
        return False
    if isinstance(a, float) != isinstance(b, float):
        return False
    if isinstance(a, float) and math.isnan(a) and math.isnan(b):
        return True
    return bool(a == b)


@dataclass(frozen=True)
class Field:
    """Everything the UI needs to edit one scalar: its kind plus schema constraints."""

    kind: Kind
    nullable: bool = False
    allow_float: bool = False  # INT field whose schema says "number"
    enum: tuple | None = None
    minimum: float | None = None
    maximum: float | None = None
    exclusive_minimum: float | None = None
    exclusive_maximum: float | None = None
    title: str | None = None
    description: str | None = None
    default: Any = None
    temporal: type | None = None

    @property
    def is_number(self) -> bool:
        return self.kind in (Kind.INT, Kind.FLOAT)

    def parse(self, raw: Any) -> Any:
        """Turn UI input (usually text) into a typed, validated Python value."""
        value = self._convert(raw)
        self.validate(value)
        return value

    def _convert(self, raw: Any) -> Any:
        if raw is None or (self.nullable and isinstance(raw, str) and raw.strip() == ""):
            if not self.nullable:
                raise ValidationError("a value is required")
            return None
        if self.kind is Kind.BOOL:
            if is_bool(raw):
                return bool(raw)
            text = str(raw).strip().lower()
            if text in _TRUE:
                return True
            if text in _FALSE:
                return False
            raise ValidationError("expected true or false")
        if self.kind is Kind.INT:
            if is_bool(raw):
                raise ValidationError("expected an integer")
            if isinstance(raw, int):
                return int(raw)
            if isinstance(raw, float):
                if raw.is_integer():
                    return int(raw)
                if self.allow_float:
                    return raw
                raise ValidationError("expected an integer")
            text = str(raw).strip()
            try:
                return int(text)
            except ValueError:
                pass
            if self.allow_float:
                try:
                    return float(text)
                except ValueError:
                    pass
            raise ValidationError("expected an integer" if not self.allow_float else "expected a number")
        if self.kind is Kind.FLOAT:
            if is_bool(raw):
                raise ValidationError("expected a number")
            try:
                return float(raw.strip() if isinstance(raw, str) else raw)
            except (TypeError, ValueError):
                raise ValidationError("expected a number") from None
        if self.temporal is not None:
            if isinstance(raw, self.temporal):
                return raw
            try:
                return self.temporal.fromisoformat(str(raw).strip())
            except ValueError:
                raise ValidationError(f"expected an ISO {self.temporal.__name__}") from None
        return str(raw)

    def validate(self, value: Any) -> None:
        if value is None:
            return
        if self.enum is not None and not any(same_value(value, option) for option in self.enum):
            raise ValidationError("must be one of: " + ", ".join(map(str, self.enum)))
        if isinstance(value, (int, float)) and not is_bool(value):
            if self.minimum is not None and value < self.minimum:
                raise ValidationError(f"must be >= {self.minimum:g}")
            if self.maximum is not None and value > self.maximum:
                raise ValidationError(f"must be <= {self.maximum:g}")
            if self.exclusive_minimum is not None and value <= self.exclusive_minimum:
                raise ValidationError(f"must be > {self.exclusive_minimum:g}")
            if self.exclusive_maximum is not None and value >= self.exclusive_maximum:
                raise ValidationError(f"must be < {self.exclusive_maximum:g}")

    def zero(self) -> Any:
        """A sensible initial value for a brand new item of this field."""
        if self.default is not None:
            return self.default
        if self.enum:
            return self.enum[0]
        low = self.minimum if self.minimum is not None else self.exclusive_minimum
        if self.kind is Kind.BOOL:
            return False
        if self.kind is Kind.INT:
            return int(low) if low is not None and low > 0 else 0
        if self.kind is Kind.FLOAT:
            return float(low) if low is not None and low > 0 else 0.0
        return ""
