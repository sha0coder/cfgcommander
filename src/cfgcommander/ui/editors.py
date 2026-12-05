"""One editor widget per scalar kind. They hold a value and report changes;
they never touch the model (the pane or dialog that owns them does)."""

from __future__ import annotations

from typing import Any

from textual.binding import Binding
from textual.content import Content
from textual.message import Message
from textual.validation import Integer, Number, ValidationResult, Validator
from textual.widget import Widget
from textual.widgets import Checkbox, Input, RadioButton, RadioSet, Select, TextArea

from ..fields import Field, Kind, ValidationError, same_value

RADIO_MAX_OPTIONS = 4
RADIO_MAX_WIDTH = 60


class ValueChanged(Message):
    """An editor's content changed. ``valid`` is False while it cannot be parsed."""

    def __init__(self, editor: Widget, value: Any, valid: bool = True, error: str | None = None):
        super().__init__()
        self.editor = editor
        self.value = value
        self.valid = valid
        self.error = error

    @property
    def control(self) -> Widget:
        return self.editor


class FieldValidator(Validator):
    """Checks input with the same rules the model applies (type, enum, range)."""

    def __init__(self, field: Field):
        super().__init__()
        self.field = field

    def validate(self, value: str) -> ValidationResult:
        try:
            self.field.parse(value)
        except ValidationError as exc:
            return self.failure(str(exc))
        return self.success()


class _BracketToggle:
    """Draws a toggle as [x] / ( ) in one style instead of Textual's block glyphs."""

    BUTTON_LEFT = "["
    BUTTON_INNER = "x"
    BUTTON_RIGHT = "]"

    @property
    def _button(self) -> Content:
        style = self.get_visual_style("toggle--button")  # type: ignore[attr-defined]
        inner = self.BUTTON_INNER if self.value else " "  # type: ignore[attr-defined]
        return Content.assemble((self.BUTTON_LEFT + inner + self.BUTTON_RIGHT, style))


class BoolEditor(_BracketToggle, Checkbox):
    def render(self) -> Content:
        return self._button  # no label: the field name is already in the row

    def __init__(self, path: tuple, field: Field, value: Any):
        super().__init__("", value=bool(value), compact=True)
        self.path = path

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        event.stop()
        self.post_message(ValueChanged(self, event.value))


class TextEditor(Input):
    """Single-line input; numeric fields get a numeric validator and keypad filter."""

    def __init__(self, path: tuple, field: Field, value: Any):
        validators: list[Validator] = []
        input_type = "text"
        if field.is_number:
            integer = field.kind is Kind.INT and not field.allow_float
            input_type = "integer" if integer else "number"
            if not field.nullable:
                numeric = Integer if integer else Number
                validators.append(numeric(minimum=field.minimum, maximum=field.maximum))
        validators.append(FieldValidator(field))
        super().__init__(
            "" if value is None else str(value),
            placeholder="null" if field.nullable else "",
            type=input_type,
            validators=validators,
            valid_empty=field.nullable,
            compact=True,
            select_on_focus=False,
        )
        self.path = path

    def on_input_changed(self, event: Input.Changed) -> None:
        event.stop()
        result = event.validation_result
        if result is None or result.is_valid:
            self.post_message(ValueChanged(self, event.value))
        else:
            reasons = result.failure_descriptions
            self.post_message(ValueChanged(self, event.value, False, reasons[-1] if reasons else "invalid"))


class MultilineEditor(TextArea):
    """Strings that contain line breaks."""

    def __init__(self, path: tuple, field: Field, value: Any):
        super().__init__(str(value), soft_wrap=False, show_line_numbers=False, compact=True)
        self.path = path

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        event.stop()
        self.post_message(ValueChanged(self, self.text))


def _options(field: Field, value: Any) -> list[Any]:
    options = list(field.enum or ())
    if value is not None and not any(same_value(value, option) for option in options):
        options.insert(0, value)  # keep an out-of-schema value visible instead of silently changing it
    return options


def _option_label(option: Any) -> str:
    if isinstance(option, bool):
        return "true" if option else "false"
    return str(option) if str(option) else "(empty)"


class EnumSelect(Select, inherit_bindings=False):
    """Drop-down for schema enums with many options.

    Unlike a stock Select, Up/Down do not open the list: they stay free for
    moving between fields, so arrowing through a form cannot change a value.
    """

    BINDINGS = [Binding("enter,space", "show_overlay", "Choose", key_display="Enter")]

    def __init__(self, path: tuple, field: Field, value: Any):
        self._choices = _options(field, value)
        current = next((i for i, option in enumerate(self._choices) if same_value(value, option)), None)
        kwargs: dict[str, Any] = {"allow_blank": current is None, "compact": True}
        if current is not None:
            kwargs["value"] = current
        super().__init__([(_option_label(option), index) for index, option in enumerate(self._choices)], **kwargs)
        self.path = path

    def on_select_changed(self, event: Select.Changed) -> None:
        event.stop()
        if isinstance(event.value, int) and not isinstance(event.value, bool):
            self.post_message(ValueChanged(self, self._choices[event.value]))


class EnumRadio(RadioSet, inherit_bindings=False):
    """Radio buttons for schema enums with a handful of options (Left/Right + Space)."""

    BINDINGS = [
        Binding("right", "next_button", "Next option", show=False),
        Binding("left", "previous_button", "Previous option", show=False),
        Binding("enter,space", "toggle_button", "Choose", key_display="Space"),
    ]

    def __init__(self, path: tuple, field: Field, value: Any):
        self._choices = _options(field, value)
        buttons = [
            CommanderRadioButton(Content(_option_label(option)), value=same_value(value, option), compact=True)
            for option in self._choices
        ]
        super().__init__(*buttons, compact=True)
        self.path = path
        self._start = next((i for i, button in enumerate(buttons) if button.value), 0)

    def on_mount(self) -> None:
        # RadioSet's own mount handler runs after this one and parks the keyboard
        # cursor on the first button; move it to the current value afterwards.
        self.call_after_refresh(self._place_cursor)

    def _place_cursor(self) -> None:
        self._selected = self._start

    def on_radio_set_changed(self, event: RadioSet.Changed) -> None:
        event.stop()
        self.post_message(ValueChanged(self, self._choices[event.index]))


class CommanderRadioButton(_BracketToggle, RadioButton):
    BUTTON_LEFT = "("
    BUTTON_INNER = "•"
    BUTTON_RIGHT = ")"


def make_editor(path: tuple, field: Field, value: Any) -> Widget:
    """Pick the widget for a field: the single place where kinds map to widgets."""
    if field.enum:
        options = _options(field, value)
        width = sum(len(_option_label(option)) + 6 for option in options)
        if len(options) <= RADIO_MAX_OPTIONS and width <= RADIO_MAX_WIDTH:
            return EnumRadio(path, field, value)
        return EnumSelect(path, field, value)
    if field.kind is Kind.BOOL and value is not None:
        return BoolEditor(path, field, value)
    if isinstance(value, str) and "\n" in value:
        return MultilineEditor(path, field, value)
    return TextEditor(path, field, value)


def hint_for(field: Field) -> str:
    """Short text shown next to a field: its allowed range and schema description."""
    low = field.minimum if field.minimum is not None else field.exclusive_minimum
    high = field.maximum if field.maximum is not None else field.exclusive_maximum
    low_op = ">" if field.minimum is None else "≥"
    high_op = "<" if field.maximum is None else "≤"
    if low is not None and high is not None and field.minimum is not None and field.maximum is not None:
        bounds = f"{low:g}..{high:g}"
    else:
        parts = []
        if low is not None:
            parts.append(f"{low_op} {low:g}")
        if high is not None:
            parts.append(f"{high_op} {high:g}")
        bounds = ", ".join(parts)
    return "  ".join(part for part in (bounds, field.description or "") if part)
