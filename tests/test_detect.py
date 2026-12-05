"""Format detection: extension first, content as the fallback."""

import pytest

from cfgcommander import ConfigModel, FormatError, detect
from cfgcommander.cli import main

TOML = '# c\n[a]\nk = "v"\n'
JSON = '{"a": {"k": "v"}}\n'
YAML = "a:\n  k: v\n"
INI = "[a]\nk = v\n"


@pytest.mark.parametrize(
    "filename, text, expected",
    [
        ("x.toml", TOML, "toml"),
        ("x.json", JSON, "json"),
        ("x.yaml", YAML, "yaml"),
        ("x.yml", YAML, "yaml"),
        ("x.ini", INI, "ini"),
        ("x.cfg", INI, "ini"),
    ],
)
def test_by_extension(filename, text, expected):
    backend, _ = detect(filename, text)
    assert backend.name == expected


@pytest.mark.parametrize("text, expected", [(TOML, "toml"), (JSON, "json"), (YAML, "yaml"), (INI, "ini")])
def test_by_content_when_extension_is_unknown(text, expected):
    backend, _ = detect("settings.txt", text)
    assert backend.name == expected
    backend, _ = detect("settingsrc", text)
    assert backend.name == expected


@pytest.mark.parametrize(
    "filename, text, expected",
    [
        ("x.toml", YAML, "yaml"),
        ("x.json", TOML, "toml"),
        ("x.yaml", "[a]\nk = v ] {\n", "ini"),
        ("x.ini", JSON, "json"),
    ],
)
def test_by_content_when_extension_lies(filename, text, expected):
    backend, _ = detect(filename, text)
    assert backend.name == expected


def test_garbage_is_an_error():
    with pytest.raises(FormatError):
        detect("x.conf", "just some words\n")


def test_forced_format(tmp_path):
    path = tmp_path / "x.txt"
    path.write_text(INI)
    assert ConfigModel.load(path).format == "ini"
    path.write_text("[a]\nk = 1\n")  # valid TOML and INI: TOML wins unless forced
    assert ConfigModel.load(path).format == "toml"
    assert ConfigModel.load(path, fmt="ini").format == "ini"


def test_cli_reports_errors(tmp_path, capsys):
    bad = tmp_path / "bad.txt"
    bad.write_text("just some words\n")
    assert main([str(bad)]) == 2
    assert "could not parse" in capsys.readouterr().err
    assert main([str(tmp_path / "missing.toml")]) == 2
