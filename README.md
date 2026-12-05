# cfgcommander

```sh
pipx install cfgcommander
cfgcommander config.toml
```

A Norton Commander style TUI that edits a config file. The interface is not
written per file: it is generated at runtime from the parsed tree, for **TOML,
JSON, YAML and INI**, and saves back in the original format keeping comments
and key order.

```
 cfgcommander │ examples/demo.toml │ TOML │ schema │ ● modified
  General    server    database    users
╔══════════════════════════════ server ═══════════════════════════════╗
║ host            127.0.0.1                                           ║
║ port            8080                    1..65535  TCP port          ║
║ log_level       info                 ▼                              ║
║ mode            ( ) development  ( ) staging  (•) production        ║
║ tags            ► […] web, edge, blue                               ║
║ tls             ► {…} 3 keys                                        ║
╚═════════════════════════════════════════════════════════════════════╝
 F2 Save  F9 Menu  F10 Quit  Esc Back
```

## Install

`pipx install cfgcommander` (above) puts the `cfgcommander` command on your
`PATH` in its own isolated environment. Alternatives:

```sh
uv tool install cfgcommander
pip install --user cfgcommander   # the command may land outside your PATH
```

From a checkout: `pipx install .` and try
`cfgcommander examples/demo.toml --schema examples/demo.schema.json`.

For development:

```sh
python -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
```

## Single file, no venv

```sh
python3 scripts/build_pyz.py          # writes release/cfgcommander.pyz (~3 MB)
python3 release/cfgcommander.pyz config.toml
```

`cfgcommander.pyz` is one file with the app and every dependency inside. It needs
only Python 3.9+ (the `python3` that ships with macOS is enough), no venv and no
install: copy it anywhere, `chmod +x` it and put it on your `PATH` if you like.
All bundled code is pure Python, so the same file runs on macOS, Linux and
Windows.

### Standalone executable

```sh
pip install pyinstaller
python3 scripts/build_binary.py       # writes release/cfgcommander-<os>-<arch> (~15 MB)
```

Runs on machines without Python, but only on the operating system and CPU
architecture it was built on.

## Usage

```
cfgcommander FILE [--schema SCHEMA.json] [--format toml|json|yaml|ini]
```

The format is detected from the extension (`.toml`, `.json`, `.yaml`/`.yml`,
`.ini`/`.cfg`/`.conf`). If the extension is unknown, or the content does not
parse as that format, the content is tried as JSON, TOML, INI and YAML in that
order. `--format` skips detection.

### How the tree becomes a UI

| In the file                         | In the UI                                              |
|-------------------------------------|--------------------------------------------------------|
| top-level table                     | a tab in the menu bar                                  |
| top-level scalars                   | the `General` tab                                      |
| nested table                        | a `► {…}` link that opens a window                     |
| bool                                | checkbox `[x]`                                         |
| integer / float                     | input with a numeric validator                         |
| string                              | input (text area if it contains line breaks)           |
| date / time (TOML, YAML)            | input validated as ISO 8601, saved as a date again     |
| array                               | editable list: add, delete, reorder                    |
| array of tables (`[[x]]` in TOML)   | list (one row per table) → detail window               |
| schema `enum`, up to 4 short options| radio buttons                                          |
| schema `enum`, more options         | drop-down                                              |
| schema `minimum` / `maximum` / exclusive bounds | range check, shown next to the field       |

### Keys

| Key            | Action                                                  |
|----------------|---------------------------------------------------------|
| `F2`, `Ctrl+S` | save                                                    |
| `F9`           | menu bar (then `←` `→`, `Enter`/`↓` to go into the tab) |
| `F10`          | quit (asks if there are unsaved changes)                |
| `Esc`          | back: close the window / dialog, or go to the menu bar  |
| `↑` `↓`, `Tab` | move between fields                                     |
| `Enter`        | open a nested table, a list item, or a drop-down        |
| `F4`           | edit the selected list item                             |
| `F5` / `F6`    | move the selected list item up / down                   |
| `F7` / `F8`    | add / delete a list item                                |

A field whose text is not valid turns red, shows why, and keeps its previous
value in the document until the text is valid again.

## What is preserved on save

* **TOML** (tomlkit): comments, blank lines, key order, table layout.
* **YAML** (ruamel.yaml): comments, key order, quoting style, indentation
  (detected from the file). ruamel keeps an end-of-line comment at its column
  when the new value fits, and one space after the value when it does not.
* **INI** (configparser): `configparser` discards comments when it writes, so it
  is used to parse and to verify, and saving rewrites only the value part of
  the lines that changed. Comments, blank lines, `=` vs `:` and the spelling of
  booleans (`yes`/`no`, `On`/`Off`, …) stay as they were. Values are shown as
  bool / int / float when they look like one.
* **JSON** (stdlib): key order, indent width, and which objects/arrays were
  written on a single line. JSON has no comments.

A file that is opened and saved without edits is byte-for-byte identical, and
CRLF line endings are kept. Saving is atomic (temp file + rename).

Limits worth knowing: keys cannot be added to or removed from tables (only
array items can); in TOML and YAML a comment written on the line *above* an
array item stays at that position when items are reordered; and once a JSON
file has been edited, saving normalises its number literals (`1e3` is written
back as `1000.0`).

## JSON Schema (`--schema`)

Optional. Only the parts that affect editing are used: `enum`/`const`,
`minimum`, `maximum`, `exclusiveMinimum`, `exclusiveMaximum` (number and
draft-04 boolean forms), `type`, `default`, `description`/`title`, navigated
through `properties`, `patternProperties`, `additionalProperties`, `items`,
`prefixItems`, local `$ref`, `allOf` and "X or null" `anyOf`/`oneOf`. Remote
`$ref`s are ignored. `default` and the first `enum` option are used to fill new
list items.

## Layout

```
src/cfgcommander/
  fields.py        value kinds, parsing and validation of one field
  schema.py        JSON Schema navigation
  model.py         ConfigModel: the editable tree (get/set/append/delete/move/save)
  formats/         one backend per format + detection
  ui/              Textual front end (app, panes, screens, editors)
  ui/commander.tcss   every colour, border and shadow
tests/             round trips per format, detection, schema, and the TUI via pilot
```

The model has no Textual imports; the UI only talks to `ConfigModel`.
