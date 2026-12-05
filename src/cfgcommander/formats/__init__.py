"""Format registry and detection (by extension first, then by content)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .base import Backend, FormatError
from .inifmt import IniBackend
from .jsonfmt import JsonBackend
from .tomlfmt import TomlBackend
from .yamlfmt import YamlBackend

# Sniffing order matters: strictest grammar first, YAML (which accepts almost
# anything, including JSON) last.
BACKENDS: dict[str, Backend] = {
    backend.name: backend
    for backend in (JsonBackend(), TomlBackend(), IniBackend(), YamlBackend())
}

_EXTENSIONS = {ext: backend for backend in BACKENDS.values() for ext in backend.extensions}


def get_backend(name: str) -> Backend:
    try:
        return BACKENDS[name.lower()]
    except KeyError:
        raise FormatError(f"unknown format {name!r} (choose from {', '.join(BACKENDS)})") from None


def backend_for_extension(path: str | Path) -> Backend | None:
    return _EXTENSIONS.get(Path(path).suffix.lower())


def detect(path: str | Path | None, text: str) -> tuple[Backend, Any]:
    """Pick a backend and parse ``text`` with it.

    The file extension is tried first. If it is unknown, or the content does not
    parse as that format, every format is tried against the content.
    """
    errors: list[str] = []
    preferred = backend_for_extension(path) if path is not None else None
    if preferred is not None:
        try:
            return preferred, preferred.loads(text)
        except FormatError as exc:
            errors.append(str(exc))
    for backend in BACKENDS.values():
        if backend is preferred:
            continue
        try:
            root = backend.loads(text)
        except FormatError as exc:
            errors.append(str(exc))
            continue
        if backend.sniffable(root):
            return backend, root
    raise FormatError("could not parse the file as TOML, JSON, YAML or INI:\n  " + "\n  ".join(errors))


__all__ = ["BACKENDS", "Backend", "FormatError", "backend_for_extension", "detect", "get_backend"]
