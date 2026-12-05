"""JSON Schema support: enums, ranges, types, defaults for new items."""

import pytest

from cfgcommander import ConfigModel, Kind, Schema, ValidationError


@pytest.fixture
def model(copy_example, examples):
    return ConfigModel.load(copy_example("demo.toml"), schema=examples / "demo.schema.json")


def test_enum_field(model):
    field = model.field(("server", "log_level"))
    assert field.enum == ("debug", "info", "warning", "error", "critical")
    model.set(("server", "log_level"), "error")
    with pytest.raises(ValidationError):
        model.set(("server", "log_level"), "loud")
    assert model.get(("server", "log_level")) == "error"


def test_range_field(model):
    field = model.field(("server", "port"))
    assert (field.minimum, field.maximum) == (1, 65535)
    assert field.description == "TCP port (1-65535)"
    model.set(("server", "port"), "65535")
    for bad in ("0", "65536", "-1"):
        with pytest.raises(ValidationError):
            model.set(("server", "port"), bad)
    assert model.get(("server", "port")) == 65535


def test_exclusive_bounds(model):
    assert model.field(("server", "timeout")).exclusive_minimum == 0
    with pytest.raises(ValidationError):
        model.set(("server", "timeout"), "0")
    with pytest.raises(ValidationError):
        model.set(("server", "timeout"), "60.5")
    model.set(("server", "timeout"), "0.1")


def test_ref_applies_to_array_items(model):
    ports = ("server", "allowed_ports")
    assert model.item_field(ports).maximum == 65535
    with pytest.raises(ValidationError):
        model.append(ports, "70000")
    with pytest.raises(ValidationError):
        model.set((*ports, 0), 0)
    assert model.append(ports, "8443") == 2


def test_fields_inside_array_of_tables(model):
    assert model.field(("users", 0, "role")).enum == ("admin", "editor", "viewer")
    assert model.field(("users", 2, "quota")).maximum == 1000


def test_new_item_uses_schema_defaults_when_array_is_empty():
    schema = {
        "properties": {
            "users": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string"},
                        "role": {"enum": ["admin", "viewer"], "default": "viewer"},
                        "quota": {"type": "integer", "minimum": 5},
                        "active": {"type": "boolean"},
                    },
                },
            }
        }
    }
    model = ConfigModel.loads('{"users": []}', fmt="json", schema=schema)
    assert model.kind(("users",)) is Kind.TABLE_ARRAY
    model.append(("users",))
    assert model.to_plain(("users", 0)) == {"name": "", "role": "viewer", "quota": 5, "active": False}


def test_number_type_lets_an_int_become_a_float():
    model = ConfigModel.loads("ratio = 1\ncount = 1\n", fmt="toml", schema={"properties": {"ratio": {"type": "number"}}})
    model.set(("ratio",), "1.5")
    with pytest.raises(ValidationError):
        model.set(("count",), "1.5")
    assert model.dumps() == "ratio = 1.5\ncount = 1\n"


def test_nullable_typed_field():
    schema = {"properties": {"limit": {"anyOf": [{"type": "integer", "minimum": 1}, {"type": "null"}]}}}
    model = ConfigModel.loads('{"limit": null}', fmt="json", schema=schema)
    field = model.field(("limit",))
    assert field.kind is Kind.INT and field.nullable and field.minimum == 1
    with pytest.raises(ValidationError):
        model.set(("limit",), "x")
    model.set(("limit",), "5")
    assert model.get(("limit",)) == 5
    model.set(("limit",), "")
    assert model.get(("limit",)) is None


def test_draft4_exclusive_and_all_of():
    schema = Schema(
        {
            "definitions": {"base": {"properties": {"n": {"type": "integer", "minimum": 0, "exclusiveMinimum": True}}}},
            "allOf": [{"$ref": "#/definitions/base"}, {"properties": {"m": {"enum": [1, 2]}}}],
        }
    )
    model = ConfigModel.loads("n = 1\nm = 1\n", fmt="toml", schema=schema)
    assert model.field(("n",)).exclusive_minimum == 0 and model.field(("n",)).minimum is None
    assert model.field(("m",)).enum == (1, 2)
    model.set(("m",), 2)
    with pytest.raises(ValidationError):
        model.set(("m",), 3)
