"""Backend interface: each file format parses into a mutable tree and writes it back."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any


class FormatError(ValueError):
    """The text could not be parsed (or written) in a given format."""


class Backend(ABC):
    name: str = ""
    extensions: tuple[str, ...] = ()

    @abstractmethod
    def loads(self, text: str) -> Any:
        """Parse text into a tree of mutable mappings/sequences. Raises FormatError."""

    @abstractmethod
    def dumps(self, root: Any) -> str:
        """Serialise the tree, keeping comments and key order where the format has them."""

    def sniffable(self, root: Any) -> bool:
        """Whether a successful parse is convincing enough when guessing by content."""
        return True

    def coerce(self, old: Any, new: Any) -> Any:
        """Give a new scalar the presentation style of the one it replaces."""
        return new

    def wrap(self, value: Any) -> Any:
        """Convert a plain Python value into something insertable into the tree."""
        return value

    def append(self, seq: Any, value: Any) -> None:
        seq.append(self.wrap(value))

    def delete(self, seq: Any, index: int) -> None:
        del seq[index]

    def swap(self, seq: Any, i: int, j: int) -> None:
        """Exchange two items of a sequence."""
        seq[i], seq[j] = seq[j], seq[i]
