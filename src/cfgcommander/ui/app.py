"""The application shell: title bar, top-level menu (tabs), F-key footer."""

from __future__ import annotations

from importlib import resources
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.content import Content
from textual.widget import Widget
from textual.widgets import Footer, Input, Static, TabbedContent, TabPane, Tabs

from ..fields import Kind
from ..model import ConfigModel
from .panes import ArrayPane, TablePane, first_focusable, pane_for
from .screens import QuitDialog

GENERAL_TAB = "General"


def top_level_sections(model: ConfigModel) -> list[tuple[str, Widget]]:
    """Tabs of the menu bar: root scalars under "General", then one tab per
    top-level table or array."""
    if model.kind(()) is not Kind.TABLE:
        return [("Items", ArrayPane(model, ()))]
    keys = model.keys(())
    containers = [key for key in keys if model.kind((key,)).is_container]
    sections: list[tuple[str, Widget]] = []
    if len(containers) < len(keys) or not containers:
        sections.append((GENERAL_TAB, TablePane(model, (), scalars_only=True)))
    sections.extend((str(key), pane_for(model, (key,))) for key in containers)
    return sections


def _display_path(path: Path) -> str:
    """Path as the user would type it: relative to the cwd or to ~ when possible."""
    resolved = path.resolve()
    for base, prefix in ((Path.cwd(), ""), (Path.home(), "~/")):
        try:
            return prefix + str(resolved.relative_to(base))
        except ValueError:
            continue
    return str(resolved)


class CommanderApp(App):
    # Read through importlib so the stylesheet is also found when the package
    # runs from inside a zip (the single-file cfgcommander.pyz).
    CSS = resources.files("cfgcommander.ui").joinpath("commander.tcss").read_text(encoding="utf-8")
    TITLE = "cfgcommander"
    ENABLE_COMMAND_PALETTE = False
    AUTO_FOCUS = "TabPane *"  # start in the first field of the first section, not on the menu

    BINDINGS = [
        Binding("f2", "save", "Save", key_display="F2"),
        Binding("f9", "menu", "Menu", key_display="F9"),
        Binding("f10", "request_quit", "Quit", key_display="F10"),
        Binding("escape", "back", "Back", key_display="Esc"),
        Binding("ctrl+s", "save", "Save", show=False),
        Binding("down", "enter_pane", show=False),
        Binding("enter", "enter_pane", show=False),
    ]

    def __init__(self, model: ConfigModel):
        super().__init__()
        self.model = model

    def compose(self) -> ComposeResult:
        yield Static(id="titlebar", markup=False)
        with TabbedContent(id="menu"):
            for index, (title, pane) in enumerate(top_level_sections(self.model)):
                tab = TabPane(Content(title), pane, id=f"section-{index}")
                tab.border_title = f" {title} "
                yield tab
        yield Footer()

    def on_mount(self) -> None:
        self.model.subscribe(self._refresh_title)
        self._refresh_title()

    # ------------------------------------------------------------------ title

    def _refresh_title(self) -> None:
        model = self.model
        name = _display_path(model.path) if model.path else "(unnamed)"
        parts = [f" cfgcommander │ {name} │ {model.format.upper()}"]
        if model.schema is not None:
            parts.append("schema")
        if model.dirty:
            parts.append("● modified")
        try:
            self.query_one("#titlebar", Static).update(" │ ".join(parts))
        except Exception:  # the title bar is not mounted yet / app is closing
            pass

    # ---------------------------------------------------------------- actions

    def _tabs(self) -> Tabs:
        return self.query_one("#menu", TabbedContent).query_one(Tabs)

    def check_action(self, action: str, parameters: tuple) -> bool | None:
        if action == "enter_pane":
            return isinstance(self.focused, Tabs)
        return True

    def action_menu(self) -> None:
        self._tabs().focus()

    def action_back(self) -> None:
        """Esc on the main screen steps back from a field to the menu bar."""
        self._tabs().focus()

    def action_enter_pane(self) -> None:
        pane = self.query_one("#menu", TabbedContent).active_pane
        target = first_focusable(pane) if pane is not None else None
        if target is not None:
            target.focus()

    def action_save(self) -> None:
        try:
            target = self.model.save()
        except Exception as exc:  # disk errors, serialisation errors: never crash the editor
            self.notify(str(exc), title="Save failed", severity="error", timeout=8)
            return
        pending = sum(len(screen.query("Input.-invalid")) for screen in self.screen_stack)
        if pending:
            self.notify(
                f"Saved {target.name}, but {pending} invalid field(s) were left unchanged.",
                title="Saved with warnings",
                severity="warning",
            )
        else:
            self.notify(f"Saved {target.name}", title="Saved")

    def action_request_quit(self) -> None:
        if not self.model.dirty:
            self.exit()
            return
        if isinstance(self.screen, QuitDialog):
            return

        def done(choice: str | None) -> None:
            if choice == "save":
                try:
                    self.model.save()
                except Exception as exc:
                    self.notify(str(exc), title="Save failed", severity="error", timeout=8)
                    return
                self.exit()
            elif choice == "discard":
                self.exit()

        name = self.model.path.name if self.model.path else "The file"
        self.push_screen(QuitDialog(name), done)
