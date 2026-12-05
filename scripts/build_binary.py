#!/usr/bin/env python3
"""Build a standalone executable with PyInstaller: no Python needed to run it.

    pip install pyinstaller
    python3 scripts/build_binary.py

Writes release/cfgcommander-<os>-<arch> (.exe on Windows). The binary only runs on
the operating system and CPU architecture it was built on.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SYSTEMS = {"Darwin": "macos", "Linux": "linux", "Windows": "windows"}

ENTRY = '''\
import sys

from cfgcommander.cli import main

sys.exit(main())
'''


def main() -> int:
    system = SYSTEMS.get(platform.system(), platform.system().lower())
    name = f"cfgcommander-{system}-{platform.machine().lower()}"
    with tempfile.TemporaryDirectory() as tmp:
        entry = Path(tmp) / "entry.py"
        entry.write_text(ENTRY, encoding="utf-8")
        subprocess.run(
            [
                sys.executable, "-m", "PyInstaller",
                "--onefile", "--clean", "--noconfirm", "--log-level", "WARN",
                "--name", name,
                "--paths", str(ROOT / "src"),
                # commander.tcss, and Textual's widgets, which are imported lazily by name
                "--collect-data", "cfgcommander",
                "--collect-submodules", "textual",
                "--collect-data", "textual",
                "--distpath", str(ROOT / "release"),
                "--workpath", str(Path(tmp) / "work"),
                "--specpath", tmp,
                str(entry),
            ],
            check=True,
        )
    shutil.rmtree(ROOT / "build", ignore_errors=True)
    output = next((ROOT / "release").glob(name + "*"))
    print(f"{output.relative_to(ROOT)}  ({output.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
