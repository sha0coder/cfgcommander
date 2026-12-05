"""cfgcommander: a Norton Commander style TUI generated from a config file."""

from .fields import Field, Kind, ValidationError
from .formats import FormatError, detect, get_backend
from .model import ConfigModel
from .schema import Schema

__version__ = "0.1.0"

__all__ = [
    "ConfigModel",
    "Field",
    "FormatError",
    "Kind",
    "Schema",
    "ValidationError",
    "detect",
    "get_backend",
]
