#!/usr/bin/env python3
"""Build release/cfgcommander.pyz: the app and all its dependencies in one file.

    python3 scripts/build_pyz.py

The result runs with any Python >= 3.9 and needs no venv and no install:

    python3 cfgcommander.pyz config.toml      (or chmod +x and ./cfgcommander.pyz)

Everything bundled is pure Python, so the same file works on macOS, Linux and
Windows. Needs pip and network access at build time only.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
import zipapp
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "release" / "cfgcommander.pyz"
# Oldest interpreter the bundle must run on; pip picks dependency versions for it.
TARGET_PYTHON = "3.9"

MAIN = '''\
import sys

if sys.version_info < (3, 9):
    sys.exit("cfgcommander needs Python 3.9 or newer (this is %s)" % sys.version.split()[0])

from cfgcommander.cli import main

sys.exit(main())
'''


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / "stage"
        subprocess.run(
            [
                sys.executable, "-m", "pip", "install",
                "--quiet", "--disable-pip-version-check",
                "--target", str(stage),
                "--python-version", TARGET_PYTHON,
                "--only-binary", ":all:",
                "--no-compile",
                str(ROOT),
            ],
            check=True,
        )
        shutil.rmtree(stage / "bin", ignore_errors=True)
        for cache in stage.rglob("__pycache__"):
            shutil.rmtree(cache, ignore_errors=True)
        compiled = [p.name for p in stage.rglob("*") if p.suffix in {".so", ".pyd", ".dylib"}]
        if compiled:
            print(f"warning: native modules bundled, the file is not portable: {compiled}")
        (stage / "__main__.py").write_text(MAIN, encoding="utf-8")

        OUTPUT.parent.mkdir(exist_ok=True)
        zipapp.create_archive(stage, OUTPUT, interpreter="/usr/bin/env python3", compressed=True)
    print(f"{OUTPUT.relative_to(ROOT)}  ({OUTPUT.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
