"""Modal screens: nested-table windows and the small dialogs."""

from __future__ import annotations

from typing import Any

from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.content import Content
from textual.containers import Horizontal, Vertical
from textual.screen import ModalScreen
from textual.widgets import Button, Footer, Input, Static

from ..fields import Field, ValidationError
from ..model import ConfigModel
from .editors import ValueChanged, hint_for, make_editor
from .panes import first_focusable, pane_for, path_label


class CommanderModal(ModalScreen):
    """Base for every pop-up: keeps the global F-keys alive (modal screens hide
    the app's own bindings) and makes Esc mean "back"."""

    BINDINGS = [
        Binding("f2", "app.save", "Save", key_display="F2"),
        Binding("f10", "app.request_quit", "Quit", key_display="F10"),
        Binding("escape", "back", "Back", key_display="Esc"),
    ]

    def action_back(self) -> None:
        self.dismiss(None)


class WindowScreen(CommanderModal):
    """A window showing the table or array at ``path`` on top of its parent."""

    def __init__(self, model: ConfigModel, path: tuple):
        super().__init__()
        self.model = model
        self.path = path

    def compose(self) -> ComposeResult:
        depth = min(len(self._windows_below()), 3)
        yield Static(classes=f"shadow window-shadow depth-{depth}")
        window = Vertical(classes=f"window depth-{depth}")
        window.border_title = f" {path_label(self.path)} "
        window.border_subtitle = " Esc back "
        with window:
            yield pane_for(self.model, self.path)
        yield Footer()

    def _windows_below(self) -> list:
        """Windows already open below this one (used to cascade their size)."""
        return [s for s in self.app.screen_stack if isinstance(s, WindowScreen) and s is not self]

    def on_mount(self) -> None:
        target = first_focusable(self.query_one(".window"))
        if target is not None:
            target.focus()


class EditDialog(CommanderModal):
    """Edit one scalar. Dismisses with ``(value,)`` on OK, ``None`` on cancel."""

    BINDINGS = [Binding("enter", "accept", "OK", show=False)]

    def __init__(self, title: str, field: Field, value: Any):
        super().__init__()
        self.title_text = title
        self.field = field
        self.value = value
        self.valid = True
        self.hint = hint_for(field)

    def compose(self) -> ComposeResult:
        size = "-tall" if isinstance(self.value, str) and "\n" in self.value else ""
        yield Static(classes=f"shadow dialog-shadow {size}")
        dialog = Vertical(classes=f"dialog {size}")
        dialog.border_title = f" {self.title_text} "
        with dialog:
            yield make_editor((), self.field, self.value)
            yield Static(self.hint, classes="dialog-hint", markup=False)
            with Horizontal(classes="dialog-buttons"):
                yield Button(Content("[ OK ]"), id="ok", compact=True)
                yield Button(Content("[ Cancel ]"), id="cancel", compact=True)
        yield Footer()

    def on_mount(self) -> None:
        target = first_focusable(self.query_one(".dialog"))
        if target is not None:
            target.focus()

    @on(ValueChanged)
    def _changed(self, event: ValueChanged) -> None:
        event.stop()
        self.valid = event.valid
        if event.valid:
            self.value = event.value
        hint = self.query_one(".dialog-hint", Static)
        hint.set_class(not event.valid, "-error")
        hint.update(f"✗ {event.error}" if not event.valid else self.hint)

    @on(Input.Submitted)
    def _submitted(self, event: Input.Submitted) -> None:
        event.stop()
        self.action_accept()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        event.stop()
        if event.button.id == "ok":
            self.action_accept()
        else:
            self.dismiss(None)

    def action_accept(self) -> None:
        if not self.valid:
            self.app.bell()
            return
        try:
            value = self.field.parse(self.value)
        except ValidationError as exc:
            hint = self.query_one(".dialog-hint", Static)
            hint.add_class("-error")
            hint.update(f"✗ {exc}")
            self.app.bell()
            return
        self.dismiss((value,))


class ChoiceDialog(CommanderModal):
    """A message plus a row of buttons; dismisses with the pressed button's id."""

    def __init__(self, title: str, message: str, buttons: list[tuple[str, str]], classes: str = ""):
        super().__init__()
        self.title_text = title
        self.message = message
        self.buttons = buttons
        self.extra_classes = classes

    def compose(self) -> ComposeResult:
        yield Static(classes=f"shadow dialog-shadow {self.extra_classes}")
        dialog = Vertical(classes=f"dialog {self.extra_classes}")
        dialog.border_title = f" {self.title_text} "
        with dialog:
            yield Static(self.message, classes="dialog-message", markup=False)
            with Horizontal(classes="dialog-buttons"):
                for button_id, label in self.buttons:
                    yield Button(Content(f"[ {label} ]"), id=button_id, compact=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query(Button).first().focus()

    def on_key(self, event) -> None:
        if event.key in ("left", "right"):
            event.stop()
            if event.key == "left":
                self.focus_previous()
            else:
                self.focus_next()

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        event.stop()
        self.dismiss(self.result_for(event.button.id))

    def result_for(self, button_id: str | None) -> Any:
        return button_id


class ConfirmDialog(ChoiceDialog):
    """Yes/No question; dismisses with True, False or None (Esc)."""

    def __init__(self, title: str, message: str):
        super().__init__(title, message, [("yes", "Yes"), ("no", "No")], classes="-danger")

    def result_for(self, button_id: str | None) -> Any:
        return button_id == "yes"


class QuitDialog(ChoiceDialog):
    """Unsaved changes: dismisses with 'save', 'discard' or None (stay)."""

    BINDINGS = [Binding("f10", "back", "Cancel", show=False)]

    def __init__(self, filename: str):
        super().__init__(
            "Quit",
            f"{filename} has unsaved changes.",
            [("save", "Save"), ("discard", "Discard"), ("cancel", "Cancel")],
        )

    def result_for(self, button_id: str | None) -> Any:
        return None if button_id == "cancel" else button_id
