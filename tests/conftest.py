from pathlib import Path

import pytest

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


@pytest.fixture
def examples() -> Path:
    return EXAMPLES


@pytest.fixture
def copy_example(tmp_path):
    """Copy an example file into a temp dir (optionally renamed) and return its path."""

    def _copy(name: str, as_name: str | None = None) -> Path:
        target = tmp_path / (as_name or name)
        target.write_bytes((EXAMPLES / name).read_bytes())
        return target

    return _copy
