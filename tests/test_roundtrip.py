"""parse -> edit -> save round trips, one block per format."""

import json

import pytest

from cfgcommander import ConfigModel, Kind, ValidationError

ALL = ["demo.toml", "demo.yaml", "demo.json", "demo.ini"]


def changed_lines(before: str, after: str) -> list[tuple[str, str]]:
    a, b = before.splitlines(), after.splitlines()
    assert len(a) == len(b), "line count changed"
    return [(x, y) for x, y in zip(a, b) if x != y]


@pytest.mark.parametrize("name", ALL)
def test_untouched_file_is_byte_identical(name, copy_example):
    path = copy_example(name)
    original = path.read_bytes()
    model = ConfigModel.load(path)
    assert model.dumps().encode() == original
    model.save()
    assert path.read_bytes() == original
    assert not model.dirty


@pytest.mark.parametrize("name", ALL)
def test_setting_the_same_value_is_not_a_change(name, copy_example):
    model = ConfigModel.load(copy_example(name))
    assert model.set(("server", "port"), "8080") is False
    assert model.set(("server", "timeout"), "2.50") is False
    assert not model.dirty


@pytest.mark.parametrize("name", ALL)
def test_edits_survive_reload(name, copy_example):
    path = copy_example(name)
    model = ConfigModel.load(path)
    assert model.set(("server", "port"), "9090") is True
    assert model.set(("server", "timeout"), "7.25") is True
    assert model.set(("server", "host"), "0.0.0.0") is True
    assert model.set(("database", "echo"), True) is True
    assert model.dirty
    model.save()
    again = ConfigModel.load(path)
    assert again.get(("server", "port")) == 9090
    assert again.kind(("server", "port")) is Kind.INT
    assert again.get(("server", "timeout")) == 7.25
    assert again.get(("server", "host")) == "0.0.0.0"
    assert again.get(("database", "echo")) is True
    assert again.keys() == ConfigModel.load(copy_example(name, "fresh-" + name)).keys()


@pytest.mark.parametrize("name", ALL)
def test_type_errors_are_rejected(name, copy_example):
    model = ConfigModel.load(copy_example(name))
    with pytest.raises(ValidationError):
        model.set(("server", "port"), "eighty")
    with pytest.raises(ValidationError):
        model.set(("server", "port"), "80.5")
    with pytest.raises(ValidationError):
        model.set(("server", "timeout"), "soon")
    assert not model.dirty


# ---------------------------------------------------------------------- TOML


def test_toml_keeps_comments_and_order(copy_example):
    path = copy_example("demo.toml")
    before = path.read_text()
    model = ConfigModel.load(path)
    model.set(("server", "port"), 9090)
    model.set(("server", "host"), "0.0.0.0")
    model.set(("debug",), True)
    model.set(("users", 1, "name"), "robert")
    model.save()
    assert changed_lines(before, path.read_text()) == [
        ("debug = false", "debug = true"),
        ('host = "127.0.0.1"   # bind address', 'host = "0.0.0.0"   # bind address'),
        ("port = 8080          # 1-65535", "port = 9090          # 1-65535"),
        ('name = "bob"   # the builder', 'name = "robert"   # the builder'),
    ]


def test_toml_kinds(examples):
    model = ConfigModel.load(examples / "demo.toml")
    assert model.format == "toml"
    assert model.kind(("server",)) is Kind.TABLE
    assert model.kind(("server", "tls")) is Kind.TABLE
    assert model.kind(("users",)) is Kind.TABLE_ARRAY
    assert model.kind(("server", "tags")) is Kind.ARRAY
    assert model.kind(("debug",)) is Kind.BOOL
    assert model.kind(("server", "port")) is Kind.INT
    assert model.kind(("server", "timeout")) is Kind.FLOAT
    assert model.kind(("title",)) is Kind.STRING
    assert model.get(("debug",)) is False


def test_toml_array_add_delete_reorder(copy_example):
    path = copy_example("demo.toml")
    model = ConfigModel.load(path)
    tags = ("server", "tags")
    assert model.append(tags, "green") == 3
    model.delete((*tags, 0))
    assert model.move(tags, 2, 0) == 0
    model.append(("server", "allowed_ports"), "8443")
    model.save()
    text = path.read_text()
    assert 'tags = ["green", "edge", "blue"]' in text
    assert "# http" in text and "# https" in text
    again = ConfigModel.load(path)
    assert again.to_plain(tags) == ["green", "edge", "blue"]
    assert again.to_plain(("server", "allowed_ports")) == [80, 443, 8443]


def test_toml_array_of_tables(copy_example):
    path = copy_example("demo.toml")
    model = ConfigModel.load(path)
    index = model.append(("users",))
    assert index == 3
    assert model.to_plain(("users", 3)) == {"name": "", "role": "", "active": False, "quota": 0}
    model.set(("users", 3, "name"), "dave")
    model.move(("users",), 3, 0)
    model.delete(("users", 2))  # bob
    model.save()
    text = path.read_text()
    assert text.count("\n[[users]]") == 3
    assert "\n\n\n" not in text and "quota = 0\n\n[[users]]" in text and text.endswith("quota = 5\n")
    assert "# Each [[users]] block is one account" in text
    again = ConfigModel.load(path)
    assert [u["name"] for u in again.to_plain(("users",))] == ["dave", "alice", "carol"]
    assert again.kind(("users",)) is Kind.TABLE_ARRAY


def test_toml_datetime_stays_a_datetime(copy_example):
    path = copy_example("demo.toml")
    model = ConfigModel.load(path)
    assert model.set(("release",), "2024-05-27T07:32:00+00:00") is False
    assert model.set(("release",), "2025-01-02T03:04:05+00:00") is True
    with pytest.raises(ValidationError):
        model.set(("release",), "tomorrow")
    model.save()
    assert "release = 2025-01-02T03:04:05Z" in path.read_text() or (
        "release = 2025-01-02T03:04:05+00:00" in path.read_text()
    )


# ---------------------------------------------------------------------- YAML


def test_yaml_keeps_comments_quotes_and_order(copy_example):
    path = copy_example("demo.yaml")
    before = path.read_text()
    model = ConfigModel.load(path)
    model.set(("title",), "Other")
    model.set(("server", "port"), 9090)
    model.set(("server", "mode"), "staging")
    model.set(("users", 1, "name"), "robert")
    model.set(("server", "tls", "enabled"), False)
    model.save()
    assert changed_lines(before, path.read_text()) == [
        ('title: "Demo server"   # shown in the banner', 'title: "Other"         # shown in the banner'),
        ("  port: 8080        # 1-65535", "  port: 9090        # 1-65535"),
        ("  mode: 'production'", "  mode: 'staging'"),
        ("    enabled: true", "    enabled: false"),
        ("  - name: bob   # the builder", "  - name: robert # the builder"),
    ]


def test_yaml_lists(copy_example):
    path = copy_example("demo.yaml")
    model = ConfigModel.load(path)
    tags = ("server", "tags")
    model.move(tags, 0, 1)
    model.append(tags, "green")
    model.delete((*tags, 2))
    index = model.append(("users",))
    model.set(("users", index, "name"), "carol")
    model.set(("users", index, "quota"), 7)
    model.save()
    text = path.read_text()
    assert "- web    # public" in text
    assert "# One entry per account" in text
    again = ConfigModel.load(path)
    assert again.to_plain(tags) == ["edge", "web", "green"]
    assert again.to_plain(("users", 2)) == {"name": "carol", "role": "", "active": False, "quota": 7}
    assert again.kind(("users",)) is Kind.TABLE_ARRAY


def test_yaml_unindented_sequences_round_trip(tmp_path):
    path = tmp_path / "flat.yml"
    source = "# c\nitems:\n- a  # first\n- b\nmap:\n    deep: 1\n"
    path.write_text(source)
    model = ConfigModel.load(path)
    assert model.dumps() == source
    model.set(("map", "deep"), 2)
    assert model.dumps() == source.replace("deep: 1", "deep: 2")


# ---------------------------------------------------------------------- JSON


def test_json_keeps_order_and_indent(copy_example):
    path = copy_example("demo.json")
    model = ConfigModel.load(path)
    model.set(("server", "port"), 9090)
    model.append(("server", "tags"), "green")
    model.move(("users",), 1, 0)
    model.save()
    text = path.read_text()
    data = json.loads(text)
    assert list(data) == ["title", "debug", "server", "database", "users"]
    assert list(data["server"])[:3] == ["host", "port", "workers"]
    assert data["server"]["port"] == 9090
    assert data["server"]["tags"] == ["web", "edge", "blue", "green"]
    assert [u["name"] for u in data["users"]] == ["bob", "alice"]
    assert '\n    "title"' in text and text.endswith("}\n")
    assert '        "tags": ["web", "edge", "blue", "green"],\n' in text
    assert '        {"name": "bob", "role": "editor", "active": false, "quota": 20},\n' in text


def test_json_single_edit_is_a_one_line_diff(copy_example):
    path = copy_example("demo.json")
    before = path.read_text()
    model = ConfigModel.load(path)
    model.set(("server", "tls", "min_version"), "1.3")
    model.save()
    assert changed_lines(before, path.read_text()) == [
        ('            "min_version": "1.2"', '            "min_version": "1.3"'),
    ]


@pytest.mark.parametrize("source", ['{"a":1,"b":[1,2]}', '{"a": 1, "b": [1, 2]}\n', '{\n\t"a": 1,\n\t"b": [\n\t\t1,\n\t\t2\n\t]\n}\n', '{"ñ": "é"}'])
def test_json_layout_variants_are_identical(source):
    assert ConfigModel.loads(source, fmt="json").dumps() == source


def test_json_top_level_array_and_null(tmp_path):
    path = tmp_path / "list.json"
    path.write_text('[{"name": "a", "note": null}, {"name": "b", "note": "x"}]')
    model = ConfigModel.load(path)
    assert model.kind(()) is Kind.TABLE_ARRAY
    assert model.kind((0, "note")) is Kind.NULL
    assert model.field((0, "note")).nullable
    assert model.set((0, "note"), "") is False  # empty input keeps it null
    model.set((0, "note"), "hello")
    assert json.loads(model.dumps()) == [{"name": "a", "note": "hello"}, {"name": "b", "note": "x"}]
    assert "\n" not in model.dumps()


# ----------------------------------------------------------------------- INI


def test_ini_keeps_comments_and_layout(copy_example):
    path = copy_example("demo.ini")
    before = path.read_text()
    model = ConfigModel.load(path)
    assert model.kind(("tls", "enabled")) is Kind.BOOL
    assert model.kind(("server", "port")) is Kind.INT
    assert model.kind(("server", "timeout")) is Kind.FLOAT
    assert model.kind(("server", "host")) is Kind.STRING
    model.set(("server", "port"), 9090)
    model.set(("tls", "enabled"), False)
    model.set(("tls", "cert"), "/tmp/c.pem")
    model.set(("database", "echo"), True)
    model.save()
    assert changed_lines(before, path.read_text()) == [
        ("port = 8080", "port = 9090"),
        ("enabled = yes", "enabled = no"),
        ("cert: /etc/ssl/cert.pem", "cert: /tmp/c.pem"),
        ("echo = Off", "echo = On"),
    ]


def test_ini_multiline_value(copy_example):
    path = copy_example("demo.ini")
    model = ConfigModel.load(path)
    assert model.get(("database", "motd")) == "first line\nsecond line"
    model.set(("database", "motd"), "just one")
    model.save()
    text = path.read_text()
    assert "motd = just one\n" in text and "second line" not in text
    assert ConfigModel.load(path).get(("database", "motd")) == "just one"
    model.set(("database", "motd"), "a\nb\nc")
    model.save()
    assert ConfigModel.load(path).get(("database", "motd")) == "a\nb\nc"
    assert "; database settings" in path.read_text()


# ------------------------------------------------------------------- general


def test_crlf_line_endings_are_preserved(tmp_path):
    path = tmp_path / "win.toml"
    path.write_bytes(b"# c\r\na = 1\r\n\r\n[t]\r\nb = true\r\n")
    model = ConfigModel.load(path)
    model.set(("a",), 2)
    model.save()
    assert path.read_bytes() == b"# c\r\na = 2\r\n\r\n[t]\r\nb = true\r\n"


def test_listeners_and_dirty_flag(copy_example):
    model = ConfigModel.load(copy_example("demo.toml"))
    calls = []
    model.subscribe(lambda: calls.append(model.dirty))
    model.set(("debug",), True)
    model.save()
    assert calls == [True, False]


def test_dirty_compares_content(copy_example):
    model = ConfigModel.load(copy_example("demo.toml"))
    model.set(("server", "port"), 1)
    assert model.dirty
    model.set(("server", "port"), 8080)
    assert not model.dirty


def test_delete_rejects_table_keys(copy_example):
    model = ConfigModel.load(copy_example("demo.toml"))
    with pytest.raises(ValidationError):
        model.delete(("server", "port"))
    with pytest.raises(IndexError):
        model.delete(("server", "tags", 99))
