"""Panes are built at runtime from the model tree:

* TablePane  - a form for one table (scalars become editors, containers become links)
* ArrayPane  - an editable list (plain arrays) or a list -> detail view (arrays of tables)
"""

from __future__ import annotations

from typing import Any

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.message import Message
from textual.widget import Widget
from textual.widgets import DataTable, Label, Static

from ..fields import Kind, ValidationError
from ..model import ConfigModel
from .editors import ValueChanged, hint_for, make_editor

MAX_COLUMNS = 6
MAX_CELL = 28


def path_label(path: tuple) -> str:
    """('users', 1, 'name') -> 'users #2.name' (items are numbered from 1, as in lists)"""
    text = ""
    for key in path:
        if isinstance(key, int):
            text += f" #{key + 1}"
        else:
            text += ("." if text else "") + str(key)
    return text or "/"


def pane_for(model: ConfigModel, path: tuple) -> Widget:
    """The pane that edits the container at ``path``."""
    if model.kind(path) is Kind.TABLE:
        return TablePane(model, path)
    return ArrayPane(model, path)


def first_focusable(root: Widget) -> Widget | None:
    for widget in root.query("*"):
        if widget.focusable:
            return widget
    return None


class NavItem(Static, can_focus=True):
    """A focusable link to a nested table or array; Enter opens it in a window."""

    BINDINGS = [
        Binding("enter", "open", "Open", key_display="Enter"),
        Binding("space", "open", "Open", show=False),
    ]

    class Selected(Message):
        def __init__(self, item: "NavItem"):
            super().__init__()
            self.item = item

    def __init__(self, model: ConfigModel, path: tuple):
        super().__init__("", markup=False)
        self.model = model
        self.path = path

    def on_mount(self) -> None:
        self.refresh_text()

    def refresh_text(self) -> None:
        kind = self.model.kind(self.path)
        summary = self.model.summary(self.path)
        marker = "{…}" if kind is Kind.TABLE else "[…]"
        self.update(f"► {marker} {summary}")

    def action_open(self) -> None:
        self.post_message(self.Selected(self))

    def on_click(self) -> None:
        self.focus()
        self.action_open()


class FieldRow(Horizontal):
    """label | editor | hint (schema description, or the current validation error)."""

    def __init__(self, model: ConfigModel, path: tuple):
        super().__init__(classes="field-row")
        self.model = model
        self.path = path
        self.field = model.field(path)
        self.hint = hint_for(self.field)
        self.baseline = model.get(path)  # value to fall back to while the input is invalid

    def on_descendant_focus(self) -> None:
        try:
            self.baseline = self.model.get(self.path)
        except (KeyError, IndexError):
            pass

    def compose(self) -> ComposeResult:
        value = self.model.get(self.path)
        editor = make_editor(self.path, self.field, value)
        if getattr(editor, "show_line_numbers", None) is not None:  # multi-line editor
            self.add_class("-multiline")
        yield Label(str(self.path[-1]), classes="field-label", markup=False)
        yield editor
        yield Static(self.hint, classes="field-hint", markup=False)

    def set_error(self, error: str | None) -> None:
        hint = self.query_one(".field-hint", Static)
        hint.set_class(error is not None, "-error")
        hint.update(f"✗ {error}" if error else self.hint)


class NavRow(Horizontal):
    def __init__(self, model: ConfigModel, path: tuple):
        super().__init__(classes="field-row nav-row")
        self.model = model
        self.path = path

    def compose(self) -> ComposeResult:
        yield Label(str(self.path[-1]), classes="field-label", markup=False)
        yield NavItem(self.model, self.path)


class TablePane(VerticalScroll):
    """Form for a table. With ``scalars_only`` nested containers are left out
    (used for the root table, whose containers are the top-level tabs)."""

    can_focus = False
    BINDINGS = [
        Binding("down", "app.focus_next", show=False),
        Binding("up", "app.focus_previous", show=False),
    ]

    def __init__(self, model: ConfigModel, path: tuple, scalars_only: bool = False):
        super().__init__(classes="table-pane")
        self.model = model
        self.path = path
        self.scalars_only = scalars_only

    def compose(self) -> ComposeResult:
        rows = 0
        for key in self.model.keys(self.path):
            child = (*self.path, key)
            if self.model.kind(child).is_container:
                if self.scalars_only:
                    continue
                yield NavRow(self.model, child)
            else:
                yield FieldRow(self.model, child)
            rows += 1
        if not rows:
            yield Static("(empty table)", classes="empty-note")

    @on(ValueChanged)
    def _commit(self, event: ValueChanged) -> None:
        event.stop()
        row = next((a for a in event.editor.ancestors if isinstance(a, FieldRow)), None)
        error = event.error if not event.valid else None
        try:
            if event.valid:
                self.model.set(event.editor.path, event.value)
            elif row is not None:
                # Typing "70000" passes through the valid "7000": do not leave that
                # half-typed value behind once the text stops being valid.
                self.model.set(event.editor.path, row.baseline)
        except ValidationError as exc:
            error = error or str(exc)
        except (KeyError, IndexError):
            return
        if row is not None:
            row.set_error(error or (None if event.valid else "invalid"))

    @on(NavItem.Selected)
    def _open(self, event: NavItem.Selected) -> None:
        event.stop()
        from .screens import WindowScreen

        item = event.item
        self.app.push_screen(WindowScreen(self.model, item.path), lambda _: item.refresh_text())


class ArrayPane(Vertical):
    """Editable list. Arrays of tables show one row per table and open a detail
    window on Enter; scalar items are edited in a small dialog."""

    BINDINGS = [
        Binding("f4", "edit", "Edit", key_display="F4"),
        Binding("f5", "move(-1)", "Up", key_display="F5"),
        Binding("f6", "move(1)", "Down", key_display="F6"),
        Binding("f7", "add", "Add", key_display="F7"),
        Binding("f8", "delete", "Delete", key_display="F8"),
        Binding("insert", "add", "Add", show=False),
        Binding("delete", "delete", "Delete", show=False),
        Binding("ctrl+up", "move(-1)", "Up", show=False),
        Binding("ctrl+down", "move(1)", "Down", show=False),
    ]

    def __init__(self, model: ConfigModel, path: tuple):
        super().__init__(classes="array-pane")
        self.model = model
        self.path = path

    def compose(self) -> ComposeResult:
        yield DataTable(cursor_type="row", zebra_stripes=False)
        yield Static("", classes="array-status", markup=False)

    def on_mount(self) -> None:
        self.rebuild()

    @property
    def table(self) -> DataTable:
        return self.query_one(DataTable)

    @property
    def cursor(self) -> int | None:
        table = self.table
        return table.cursor_row if table.row_count else None

    # ------------------------------------------------------------- rendering

    def _columns(self) -> list[Any]:
        """Scalar keys shared by the tables of an array of tables (file order)."""
        columns: list[Any] = []
        for index in self.model.keys(self.path):
            item = (*self.path, index)
            if self.model.kind(item) is not Kind.TABLE:
                continue
            for key in self.model.keys(item):
                if key not in columns and not self.model.kind((*item, key)).is_container:
                    columns.append(key)
        return columns[:MAX_COLUMNS]

    def rebuild(self, cursor: int | None = None) -> None:
        table = self.table
        if cursor is None:
            cursor = self.cursor or 0
        table.clear(columns=True)
        indexes = self.model.keys(self.path)
        columns = self._columns() if self.model.kind(self.path) is Kind.TABLE_ARRAY and indexes else []
        table.add_column(Text("#"), key="#")
        if columns:
            for key in columns:
                table.add_column(Text(str(key)), key=f"k:{key}")
        else:
            table.add_column(Text("value"), key="value")
        for index in indexes:
            item = (*self.path, index)
            cells = [Text(str(index + 1), justify="right")]
            if columns:
                for key in columns:
                    child = (*item, key)
                    cells.append(Text(self.model.summary(child, MAX_CELL) if self.model.exists(child) else ""))
            elif self.model.kind(item).is_container:
                marker = "{…}" if self.model.kind(item) is Kind.TABLE else "[…]"
                cells.append(Text(f"► {marker} {self.model.summary(item, 60)}"))
            else:
                cells.append(Text(self.model.summary(item, 70)))
            table.add_row(*cells)
        if indexes:
            table.move_cursor(row=max(0, min(cursor, len(indexes) - 1)))
        count = len(indexes)
        hint = "Enter/F4 edit · F7 add · F8 delete · F5/F6 move"
        self.query_one(".array-status", Static).update(
            f" {count} item{'' if count == 1 else 's'} │ {hint}" if count else " (empty) │ F7 add"
        )

    # --------------------------------------------------------------- actions

    @on(DataTable.RowSelected)
    def _row_selected(self, event: DataTable.RowSelected) -> None:
        event.stop()
        self.action_edit()

    def action_edit(self) -> None:
        from .screens import EditDialog, WindowScreen

        index = self.cursor
        if index is None:
            return
        item = (*self.path, index)
        if self.model.kind(item).is_container:
            self.app.push_screen(WindowScreen(self.model, item), lambda _: self.rebuild(index))
            return

        def done(result: tuple | None) -> None:
            if result is not None:
                self._guarded(lambda: self.model.set(item, result[0]))
                self.rebuild(index)

        self.app.push_screen(
            EditDialog(f"Edit {path_label(item)}", self.model.field(item), self.model.get(item)), done
        )

    def action_add(self) -> None:
        from .screens import EditDialog, WindowScreen

        blank = self.model.new_item(self.path)
        if isinstance(blank, (dict, list)):
            index = self.model.append(self.path, blank)
            self.rebuild(index)
            self.app.push_screen(
                WindowScreen(self.model, (*self.path, index)), lambda _: self.rebuild(index)
            )
            return

        def done(result: tuple | None) -> None:
            if result is not None:
                index = self._guarded(lambda: self.model.append(self.path, result[0]))
                self.rebuild(index if index is not None else self.cursor)

        field = self.model.item_field(self.path)
        self.app.push_screen(EditDialog(f"New item in {path_label(self.path)}", field, blank), done)

    def action_delete(self) -> None:
        from .screens import ConfirmDialog

        index = self.cursor
        if index is None:
            return
        item = (*self.path, index)

        def done(confirmed: bool | None) -> None:
            if confirmed:
                self._guarded(lambda: self.model.delete(item))
                self.rebuild(index)

        summary = self.model.summary(item, 40)
        self.app.push_screen(ConfirmDialog("Delete", f"Delete item {index + 1}?\n{summary}"), done)

    def action_move(self, delta: int) -> None:
        index = self.cursor
        if index is None:
            return
        self.rebuild(self.model.move(self.path, index, index + delta))

    def _guarded(self, operation: Any) -> Any:
        try:
            return operation()
        except (ValidationError, KeyError, IndexError) as exc:
            self.app.notify(str(exc), title="Not applied", severity="error")
            return None
