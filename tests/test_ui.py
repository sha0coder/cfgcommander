"""The TUI, driven headlessly through Textual's pilot."""

import pytest

from cfgcommander import ConfigModel
from cfgcommander.ui.app import CommanderApp, top_level_sections
from cfgcommander.ui.editors import BoolEditor, EnumRadio, EnumSelect, MultilineEditor, TextEditor
from cfgcommander.ui.panes import ArrayPane, FieldRow, NavItem, TablePane
from cfgcommander.ui.screens import ConfirmDialog, EditDialog, QuitDialog, WindowScreen
from textual.widgets import DataTable, Input, TabbedContent, Tabs

SIZE = (100, 30)


def make_app(copy_example, examples, name="demo.toml", schema=True):
    path = copy_example(name)
    model = ConfigModel.load(path, schema=examples / "demo.schema.json" if schema else None)
    return CommanderApp(model), model, path


def editor(app, path):
    for row in app.screen.query(FieldRow):
        if row.path == path:
            return row.children[1]
    raise AssertionError(f"no field for {path}")


async def goto_tab(app, pilot, title):
    """Menu bar -> the tab called ``title`` -> first widget of its pane."""
    tabbed = app.query_one("#menu", TabbedContent)
    titles = [str(tab.label) for tab in tabbed.query("Tab")]
    await pilot.press("f9")
    assert isinstance(app.focused, Tabs)
    current = titles.index(str(tabbed.query_one("Tab.-active").label))
    steps = titles.index(title) - current
    await pilot.press(*(["right"] * steps if steps > 0 else ["left"] * -steps))
    await pilot.press("enter")
    await pilot.pause()


async def clear_and_type(pilot, text):
    await pilot.press("end", *["backspace"] * 40, *text)
    await pilot.pause()


def test_sections_follow_the_tree(examples):
    model = ConfigModel.load(examples / "demo.toml")
    sections = top_level_sections(model)
    assert [title for title, _ in sections] == ["General", "server", "database", "users"]
    assert [type(pane) for _, pane in sections] == [TablePane, TablePane, TablePane, ArrayPane]
    array_root = ConfigModel.loads('[{"a": 1}]', fmt="json")
    assert [title for title, _ in top_level_sections(array_root)] == ["Items"]


@pytest.mark.parametrize("name", ["demo.toml", "demo.yaml", "demo.json", "demo.ini"])
async def test_browsing_everything_changes_nothing(name, copy_example, examples):
    """Mounting every widget for every node must not mark the document as modified."""
    app, model, path = make_app(copy_example, examples, name)
    original = path.read_bytes()
    async with app.run_test(size=SIZE) as pilot:
        tabbed = app.query_one("#menu", TabbedContent)
        for index in range(len(tabbed.query("Tab"))):
            tabbed.active = f"section-{index}"
            await pilot.pause()

            async def visit(depth=0):
                for position in range(len(app.screen.query(NavItem))):
                    app.screen.query(NavItem)[position].action_open()
                    await pilot.pause()
                    assert isinstance(app.screen, WindowScreen)
                    await visit(depth + 1)
                    await pilot.press("escape")
                    await pilot.pause()
                for pane in app.screen.query(ArrayPane):
                    for row in range(pane.table.row_count):
                        pane.table.move_cursor(row=row)
                        pane.action_edit()
                        await pilot.pause()
                        assert isinstance(app.screen, (WindowScreen, EditDialog))
                        await pilot.press("escape")
                        await pilot.pause()

            await visit()
        assert not model.dirty
        await pilot.press("f2")
    assert path.read_bytes() == original


async def test_widget_per_kind(copy_example, examples):
    app, model, _ = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        assert isinstance(editor(app, ("title",)), TextEditor)
        assert isinstance(editor(app, ("debug",)), BoolEditor)
        await goto_tab(app, pilot, "server")
        port = editor(app, ("server", "port"))
        assert isinstance(port, TextEditor) and port.type == "integer"
        assert editor(app, ("server", "timeout")).type == "number"
        assert isinstance(editor(app, ("server", "log_level")), EnumSelect)  # 5 options
        assert isinstance(editor(app, ("server", "mode")), EnumRadio)  # 3 options
        pane = app.query_one("#menu", TabbedContent).active_pane
        assert [item.path for item in pane.query(NavItem)] == [
            ("server", "tags"),
            ("server", "allowed_ports"),
            ("server", "tls"),
        ]
        assert not model.dirty


async def test_multiline_strings_get_a_text_area(tmp_path):
    path = tmp_path / "m.toml"
    path.write_text('text = """a\nb"""\n')
    model = ConfigModel.load(path)
    app = CommanderApp(model)
    async with app.run_test(size=SIZE) as pilot:
        area = editor(app, ("text",))
        assert isinstance(area, MultilineEditor)
        area.focus()
        await pilot.press("x")
        await pilot.pause()
        assert model.get(("text",)).count("\n") == 1 and "x" in model.get(("text",))


async def test_edit_string_bool_number_and_save(copy_example, examples):
    app, model, path = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        assert app.focused is editor(app, ("title",))
        await clear_and_type(pilot, "Hello")
        await pilot.press("down", "space")  # the debug checkbox
        await goto_tab(app, pilot, "server")
        await pilot.press("down")
        assert app.focused is editor(app, ("server", "port"))
        await clear_and_type(pilot, "9090")
        assert model.dirty and "modified" in str(app.query_one("#titlebar").render())
        await pilot.press("f2")
        await pilot.pause()
        assert not model.dirty
    text = path.read_text()
    assert 'title = "Hello"   # shown in the banner' in text
    assert "debug = true" in text
    assert "port = 9090          # 1-65535" in text


async def test_invalid_number_is_flagged_and_not_applied(copy_example, examples):
    app, model, _ = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "server")
        await pilot.press("down")
        port = editor(app, ("server", "port"))
        await clear_and_type(pilot, "70000")  # schema maximum is 65535
        assert port.has_class("-invalid")
        hint = port.parent.query_one(".field-hint")
        assert hint.has_class("-error") and "65535" in str(hint.render())
        assert model.get(("server", "port")) == 8080 and not model.dirty
        await pilot.press("a")  # letters are not accepted in an integer field
        assert port.value == "70000"
        await clear_and_type(pilot, "443")
        assert not port.has_class("-invalid") and not hint.has_class("-error")
        assert model.get(("server", "port")) == 443
        await clear_and_type(pilot, "0")  # invalid again: falls back to the value before this edit
        assert model.get(("server", "port")) == 8080


async def test_enums_select_and_radio(copy_example, examples):
    app, model, _ = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "server")
        select = editor(app, ("server", "log_level"))
        select.focus()
        await pilot.press("down")  # arrows move between fields, they never change a Select
        assert app.focused is editor(app, ("server", "mode")) and not model.dirty
        select.focus()
        await pilot.press("enter", "down", "down", "enter")
        await pilot.pause()
        assert model.get(("server", "log_level")) == "error"
        editor(app, ("server", "mode")).focus()
        await pilot.press("left", "space")
        await pilot.pause()
        assert model.get(("server", "mode")) == "staging"


async def test_nested_table_opens_as_window_and_esc_goes_back(copy_example, examples):
    app, model, _ = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "server")
        tls = next(item for item in app.screen.query(NavItem) if item.path == ("server", "tls"))
        tls.focus()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, WindowScreen) and app.screen.path == ("server", "tls")
        assert app.focused is editor(app, ("server", "tls", "enabled"))
        await pilot.press("space")
        assert model.get(("server", "tls", "enabled")) is False
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, WindowScreen)
        assert app.focused is tls
        await pilot.press("escape")  # on the main screen Esc steps back to the menu bar
        assert isinstance(app.focused, Tabs)


async def test_scalar_array_add_edit_reorder_delete(copy_example, examples):
    app, model, _ = make_app(copy_example, examples)
    tags = ("server", "tags")
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "server")
        next(item for item in app.screen.query(NavItem) if item.path == tags).focus()
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.focused, DataTable)
        await pilot.press("f7")
        await pilot.pause()
        assert isinstance(app.screen, EditDialog)
        await pilot.press(*"green", "enter")
        await pilot.pause()
        assert model.to_plain(tags) == ["web", "edge", "blue", "green"]
        await pilot.press("f5", "f5")  # move "green" up twice
        assert model.to_plain(tags) == ["web", "green", "edge", "blue"]
        await pilot.press("f6")
        assert model.to_plain(tags) == ["web", "edge", "green", "blue"]
        await pilot.press("enter")  # edit in place
        await pilot.pause()
        await pilot.press(*"er", "enter")
        await pilot.pause()
        assert model.to_plain(tags) == ["web", "edge", "greener", "blue"]
        await pilot.press("up", "up", "f8")
        await pilot.pause()
        assert isinstance(app.screen, ConfirmDialog)
        await pilot.press("right", "enter")  # "No"
        await pilot.pause()
        assert len(model.to_plain(tags)) == 4
        await pilot.press("f8", "enter")  # "Yes"
        await pilot.pause()
        assert model.to_plain(tags) == ["edge", "greener", "blue"]
        assert app.screen.query_one(DataTable).row_count == 3


async def test_array_item_dialog_enforces_schema(copy_example, examples):
    app, model, _ = make_app(copy_example, examples)
    ports = ("server", "allowed_ports")
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "server")
        next(item for item in app.screen.query(NavItem) if item.path == ports).focus()
        await pilot.press("enter", "f7")
        await pilot.pause()
        await clear_and_type(pilot, "99999")
        await pilot.press("enter")
        await pilot.pause()
        assert isinstance(app.screen, EditDialog)  # refused: stays open
        await clear_and_type(pilot, "8443")
        await pilot.press("enter")
        await pilot.pause()
        assert model.to_plain(ports) == [80, 443, 8443]


async def test_array_of_tables_list_to_detail(copy_example, examples):
    app, model, path = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "users")
        table = app.screen.query_one(DataTable)
        assert app.focused is table and table.row_count == 3
        assert [str(column.label) for column in table.columns.values()] == ["#", "name", "role", "active", "quota"]
        await pilot.press("down", "enter")  # detail of bob
        await pilot.pause()
        assert isinstance(app.screen, WindowScreen) and app.screen.path == ("users", 1)
        await clear_and_type(pilot, "robert")
        await pilot.press("escape")
        await pilot.pause()
        assert str(table.get_row_at(1)[1]) == "robert"
        await pilot.press("f7")  # new table: opens its detail straight away
        await pilot.pause()
        assert isinstance(app.screen, WindowScreen) and app.screen.path == ("users", 3)
        assert model.to_plain(("users", 3)) == {"name": "", "role": "viewer", "active": True, "quota": 0}
        await pilot.press(*"dave", "escape")
        await pilot.pause()
        await pilot.press("f5", "f5", "f5")
        assert [u["name"] for u in model.to_plain(("users",))] == ["dave", "alice", "robert", "carol"]
        await pilot.press("f2")
        await pilot.pause()
    again = ConfigModel.load(path)
    assert [u["name"] for u in again.to_plain(("users",))] == ["dave", "alice", "robert", "carol"]
    assert "# the builder" in path.read_text()


async def test_quit_asks_when_modified(copy_example, examples):
    app, model, path = make_app(copy_example, examples)
    before = path.read_text()
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("x", "f10")
        await pilot.pause()
        assert isinstance(app.screen, QuitDialog)
        await pilot.press("escape")
        await pilot.pause()
        assert not isinstance(app.screen, QuitDialog) and app.is_running
        await pilot.press("f10", "right", "enter")  # Discard
        await pilot.pause()
    assert app.return_code == 0 and path.read_text() == before


async def test_quit_and_save(copy_example, examples):
    app, model, path = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("x", "f10", "enter")  # Save is the default button
        await pilot.pause()
    assert 'title = "Demo serverx"' in path.read_text()


async def test_quit_immediately_when_clean(copy_example, examples):
    app, _, _ = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await pilot.press("f10")
        await pilot.pause()
        assert not isinstance(app.screen, QuitDialog)
    assert app.return_code == 0


async def test_f_keys_work_inside_windows(copy_example, examples):
    app, model, path = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        await goto_tab(app, pilot, "database")
        app.query_one("#menu", TabbedContent).active_pane.query_one(NavItem).focus()
        await pilot.press("enter")
        await pilot.pause()
        await clear_and_type(pilot, "postgres://other/demo")
        await pilot.press("f2")
        await pilot.pause()
        assert not model.dirty and isinstance(app.screen, WindowScreen)
        assert app.screen.path == ("database", "replica")
    assert '[database.replica]\nurl = "postgres://other/demo"' in path.read_text()


async def test_footer_shows_the_f_keys(copy_example, examples):
    app, _, _ = make_app(copy_example, examples)
    async with app.run_test(size=SIZE) as pilot:
        keys = lambda: {(k.key_display, k.description) for k in app.screen.query("FooterKey")}
        await pilot.pause()
        assert {("F2", "Save"), ("F10", "Quit"), ("Esc", "Back")} <= keys()
        await goto_tab(app, pilot, "users")
        assert {("F4", "Edit"), ("F5", "Up"), ("F6", "Down"), ("F7", "Add"), ("F8", "Delete")} <= keys()
        await pilot.press("enter")
        await pilot.pause()
        assert {("F2", "Save"), ("F10", "Quit"), ("Esc", "Back")} <= keys()
