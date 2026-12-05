"""Minimal JSON Schema navigation: just enough to find enums, ranges and types by path."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

_MAX_REF_DEPTH = 32


class Schema:
    def __init__(self, document: dict):
        if not isinstance(document, dict):
            raise ValueError("a JSON Schema must be an object")
        self.document = document

    @classmethod
    def load(cls, path: str | Path) -> "Schema":
        with open(path, encoding="utf-8") as handle:
            return cls(json.load(handle))

    def _pointer(self, ref: str) -> dict:
        if not ref.startswith("#"):
            return {}  # remote references are not followed
        node: Any = self.document
        for part in ref[1:].split("/"):
            if not part:
                continue
            part = part.replace("~1", "/").replace("~0", "~")
            if isinstance(node, dict) and part in node:
                node = node[part]
            elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
                node = node[int(part)]
            else:
                return {}
        return node if isinstance(node, dict) else {}

    def resolve(self, schema: Any, _depth: int = 0) -> dict:
        """Follow $ref and flatten allOf, plus anyOf/oneOf written as "X or null"."""
        if not isinstance(schema, dict) or _depth > _MAX_REF_DEPTH:
            return {}
        result = dict(schema)
        ref = result.pop("$ref", None)
        if isinstance(ref, str):
            result = {**self.resolve(self._pointer(ref), _depth + 1), **result}
        for part in result.pop("allOf", None) or []:
            result = _merge(result, self.resolve(part, _depth + 1))
        for word in ("anyOf", "oneOf"):
            options = result.get(word)
            if not isinstance(options, list):
                continue
            resolved = [self.resolve(option, _depth + 1) for option in options]
            concrete = [option for option in resolved if option.get("type") != "null"]
            if len(concrete) == 1:
                merged = _merge({k: v for k, v in result.items() if k != word}, concrete[0])
                if len(concrete) != len(resolved):
                    types = merged.get("type")
                    types = list(types) if isinstance(types, list) else ([types] if types else [])
                    merged["type"] = [*types, "null"]
                result = merged
        return result

    def _child(self, schema: dict, key: str | int) -> dict:
        if isinstance(key, int):
            prefix = schema.get("prefixItems")
            items = schema.get("items")
            if isinstance(items, list):  # draft-04 tuple form
                prefix, items = items, schema.get("additionalItems")
            if isinstance(prefix, list) and key < len(prefix):
                return self.resolve(prefix[key])
            return self.resolve(items)
        properties = schema.get("properties")
        if isinstance(properties, dict) and key in properties:
            return self.resolve(properties[key])
        patterns = schema.get("patternProperties")
        if isinstance(patterns, dict):
            for pattern, sub in patterns.items():
                try:
                    if re.search(pattern, key):
                        return self.resolve(sub)
                except re.error:
                    continue
        for word in ("anyOf", "oneOf"):
            for option in schema.get(word) or []:
                found = self._child(self.resolve(option), key)
                if found:
                    return found
        return self.resolve(schema.get("additionalProperties"))

    def at(self, path: tuple) -> dict:
        """The resolved subschema describing the node at ``path`` ({} if unknown)."""
        node = self.resolve(self.document)
        for key in path:
            if not node:
                return {}
            node = self._child(node, key)
        return node

    def default_for(self, schema: dict) -> Any:
        """Build an initial value for a new array item described by ``schema``."""
        schema = self.resolve(schema)
        if "default" in schema:
            return copy.deepcopy(schema["default"])
        if schema.get("enum"):
            return schema["enum"][0]
        types = schema_types(schema)
        if "object" in types or "properties" in schema:
            return {
                name: self.default_for(sub)
                for name, sub in (schema.get("properties") or {}).items()
            }
        if "array" in types:
            return []
        if "boolean" in types:
            return False
        low = schema.get("minimum", 0)
        if "integer" in types:
            return int(low) if isinstance(low, (int, float)) and low > 0 else 0
        if "number" in types:
            return float(low) if isinstance(low, (int, float)) and low > 0 else 0.0
        if "null" in types and "string" not in types:
            return None
        return ""


def schema_types(schema: dict) -> set[str]:
    types = schema.get("type")
    if isinstance(types, str):
        return {types}
    if isinstance(types, list):
        return {t for t in types if isinstance(t, str)}
    return set()


def _merge(base: dict, extra: dict) -> dict:
    merged = dict(base)
    for key, value in extra.items():
        if key == "properties" and isinstance(merged.get(key), dict) and isinstance(value, dict):
            merged[key] = {**merged[key], **value}
        elif key == "required" and isinstance(merged.get(key), list) and isinstance(value, list):
            merged[key] = [*merged[key], *[v for v in value if v not in merged[key]]]
        else:
            merged.setdefault(key, value)
    return merged
