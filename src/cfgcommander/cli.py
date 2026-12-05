"""Command line entry point."""

from __future__ import annotations

import argparse
import os
import sys

from . import __version__
from .formats import BACKENDS, FormatError
from .model import ConfigModel


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cfgcommander",
        description="Edit a TOML, JSON, YAML or INI config file in a retro DOS commander style TUI.",
    )
    parser.add_argument("file", help="config file to edit")
    parser.add_argument(
        "--schema",
        metavar="FILE",
        help="JSON Schema used for enums (drop-downs / radio buttons) and numeric ranges",
    )
    parser.add_argument(
        "--format",
        choices=sorted(BACKENDS),
        help="force the file format instead of detecting it",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        model = ConfigModel.load(args.file, schema=args.schema, fmt=args.format)
    except (OSError, ValueError) as exc:  # FormatError and bad schema JSON are ValueErrors
        print(f"cfgcommander: {exc}", file=sys.stderr)
        return 2

    # With the kitty keyboard protocol some terminals stop composing Option/AltGr
    # characters ([ ] { } | @ # on non-US layouts), so they never reach the inputs.
    # The classic encoding carries everything this UI binds. Must be set before
    # Textual is imported; TEXTUAL_DISABLE_KITTY_KEY=0 turns the protocol back on.
    os.environ.setdefault("TEXTUAL_DISABLE_KITTY_KEY", "1")

    from .ui.app import CommanderApp  # imported late so the model works without a terminal

    CommanderApp(model).run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
