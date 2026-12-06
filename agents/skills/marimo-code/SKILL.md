---
name: marimo-code
description: Marimo-specific code style and conventions for writing or editing marimo notebook code — .py notebook files or live notebooks driven via marimo pair / marimo._code_mode. Use whenever creating, refactoring, or reviewing marimo cells (mo.vstack/mo.hstack layout calls, mo.ui.* elements, mo.md headings, plot cells), and load it alongside the marimo-pair skill whenever pairing on a live notebook. Marimo cells are Python, so load the python-code skill too (it loads code-style). All three apply together and these rules win on any overlap.
---

# Marimo Code Style

> **REQUIRED FIRST:** If not already in context, read
> `~/.pi/agent/skills/python-code/SKILL.md` before writing or editing marimo
> cells (it in turn requires `code-style`). These rules layer on top and win
> on any overlap.

Conventions for marimo notebook cells. Python rules (single quotes,
annotations, docstrings) come from `python-code` — do not duplicate them here.
Notebook semantics and the Code Mode API come from `marimo-pair` — this skill
adds only the conventions on top.

The one quote exception: markdown in `mo.md` raw triple-quoted strings uses
`r"""..."""`, the form marimo itself generates for markdown cells.

The examples use two project helpers: `uplt` (plotting, `uplt.figure(...)`
chains ending in `.show()`) and `ui` (the shared UI module, e.g.
`ui.placeholder`). Use them when the notebook imports them, otherwise follow
the same shapes with the notebook's own plotting library.

## Layout Call Formatting

`mo.vstack` / `mo.hstack` and similar layout calls use **inline-list style**:
the `[` opens on the call's line, one item per line, and the trailing kwargs
plus closing `])` sit on the same line as the `]`.

```python
mo.vstack([
    ui_spectral_smoothing,
    mo.hstack([
        ui_center_k,
        mo.md(f' -> {ui_center_k.value}x{ui_center_k.value} Blocks Average'),
    ], justify='start'),
])
```

Never this "stacked" form (one extra line per bracket level is noise):

```python
mo.vstack(
    [
        ui_spectral_smoothing,
        mo.hstack(
            [
                ui_center_k,
                mo.md(
                    f' -> {ui_center_k.value}x{ui_center_k.value} Blocks Average'
                ),
            ],
            justify='start',
        ),
    ]
)
```

Rules:

- Do not split a call from its list: `mo.vstack(` newline `[` is wrong.
- Keep a short item on one line — never give a single short argument its own
  line (`mo.md(f'...')` fits).
- The last list item keeps its trailing comma.
- Trailing kwargs stay on the closing-bracket line: `], align='center')`.
- A long item breaks at its natural point — typically a figure: `uplt.figure(...)`
  stays on the item line, then the chain follows.

## Breaking Long Lines

Keep lines at 120 characters or fewer. A line at or under 120 chars stays on
one line. One that exceeds it breaks right after the opening paren — one
argument per line indented 4, closing paren on its own line aligned with the
statement start, no trailing comma after the last argument:

```python
ui_selected_light = mo.ui.radio(
    options={light.name: light for light in PROBE_ILLUMINANTS},
    value=PROBE_ILLUMINANTS[4].name,
    inline=True
)
```

## Method Chains

Chains use leading dots, one call per line, indented 4 from the item:

```python
mo.hstack([
    ui_ref_map,
    uplt.figure(width=500)
        .imshow(mark_pixels(MACROBLOCK_RGB_VIS, REF_PIXELS_MAP, cell_size=DEFAULT_CELL_SIZE))
        .show(),
], align='center')
```

The same applies to plot chains (`.plot(...)`, `.legend()`, `.show()` — one
per line).

## Repeated Names in a Cell

A name the cell mentions more than once — a column, a stub, a label, a data key
— becomes a cell constant, referenced everywhere after. A table that spells its
column name in five places drifts out of sync the moment one of them changes.

```python
_stub_column = 'Illuminant Name'
_lab_column = 'GT Color (Lab)'

_table_data[_stub_column] = ...
_table_data[_lab_column] = ...
GT(STAT_TABLE).tab_stub(rowname_col=_stub_column)
```

This applies as soon as one occurrence is a key and another is displayed, so
two is already "more than once". Derive the second use from the first instead
of retyping it: `[_stat_column_key(_stat_components[0], label) for label, _ in _stat_groups]`
rather than a literal component name. Layout kwargs (`align='center'`), one-off
`mo.md(...)` text and single-use keywords stay literal. A name that other
cells also need is exported as an uppercase constant from its own cell instead.

## UI Elements

A cell that creates a `mo.ui.*` element **cannot read its `.value`** (marimo
raises `RuntimeError`). Split across cells:

```python
ui_x = mo.ui.number(start=0, step=1, value=0, label='X:', debounce=True)
ui_x  # final expression — what the cell renders
```

```python
X = ui_x.value  # next cell, uppercase constant
```

Name every `mo.ui.*` element variable with a `ui_` prefix — `ui_x`,
`ui_grid`, `ui_config_dropdown`, `ui_apply_rggb`. It marks the variable as a
widget so it is never confused with a computed constant (`X = ui_x.value`)
or a helper function. Applies to every element type: `mo.ui.dropdown`,
`mo.ui.button`, `mo.ui.array`, `mo.ui.anywidget`, `mo.ui.file_browser`.

- Numeric inputs that feed computation get `debounce=True`.
- A cell renders whatever its **final expression** is: the element itself, a
  `mo.vstack` of elements, or `mo.as_html(...)`.
- Radio/dropdown `options` may be `{label: value}` dicts. `value=` must be the
  option **label**, not the mapped object.

## Standard Cell Shapes

- Section heading (hide_code): `mo.md(r"""# **Title**""")`, then a divider
  cell (hide_code): `mo.md(r"""---""")`.
- Display cell: centered title, a `mo.md('<br>')` spacer, then an `hstack` of
  the control and a 500-px figure, `align='center'` on both the hstack and the
  outer vstack (hide_code):

  ```python
  mo.vstack([
      mo.md('**Title**').center(),
      mo.md('<br>'),
      mo.hstack([
          ui_x,
          uplt.figure(width=500)
              .imshow(...)
              .show(),
      ], align='center'),
  ], align='center')
  ```

- Plot cell (hide_code):

  ```python
  mo.as_html(
      uplt.figure(...)
          .plot(...)
          .legend()
          .show()
  ).center()
  ```

### Placeholder Figures

A plot that only appears when data exists makes the cell jump in height every
time that data comes or goes. Create the figure first, add plots inside the
branch, and call `.show()` once at the end — an empty figure still renders a
blank placeholder of the same size:

```python
_fig = uplt.figure('mpl', width=800, aspect_ratio=0.6)  # placeholder

if SELECTED_SSF is not None:
    _fig = _fig.plot(SELECTED_SSF).legend()

mo.vstack([
    mo.md('---'),
    _fig.show(),
], align='center')
```

Give the placeholder the dimensions the final plot needs (`width=`,
`aspect_ratio=`), because `.plot()` does not set them. The same idea applies
outside figures: reserve the slot for any element that appears conditionally —
a `mo.md('&nbsp;')` where a file name goes, a dimmed control instead of a
hidden one — so the block keeps its height when the condition flips.

### Placeholder Blocks

A section whose cells all stop collapses in app mode: the heading stays, the
body vanishes, and nothing explains why. Render a placeholder block instead —
it holds the height and says what to do.

Keep it in its own cell that only checks the condition. A `mo.stop` cancels
every cell that depends on the stopped one, so a placeholder placed inside the
section's own cell never runs:

```python
mo.stop(SELECTED_SSF is not None)

ui.placeholder('Select an SSF source to inspect the channel-wise Luther-Ives condition')
```

Own one component per project rather than repeating inline styles — in the
shared UI module when several notebooks need it, inline when only one does:

```python
import marimo as mo


def placeholder(text: str, min_height: int = 500) -> mo.Html:
    """
    Render a muted box that stands in for a section with nothing to show yet.

    The box reserves the height of the block it replaces, so the page keeps its
    layout while the content comes and goes. Both the background and the text
    color follow the notebook theme.

    :param text: Message telling the user how to fill the block.
    :param min_height: Reserved height of the box, in pixels.
    :returns: The styled placeholder.
    """
    return mo.md(text).style({
        'min-height': f'{min_height}px',
        'display': 'flex',
        'align-items': 'center',
        'justify-content': 'center',
        'padding': '1rem',
        'text-align': 'center',
        'border-radius': '8px',
        'background': 'var(--muted)',
        'color': 'var(--muted-foreground)',
    })
```

`--muted` and `--muted-foreground` are marimo's theme variables, so the box is
slightly darker than the page in light mode and stays correct in dark mode. Do
not hardcode colors or draw a border: the muted background alone reads as
inactive.

Size `min_height` from the block it replaces. It is a pixel count and defaults
to 500, which matches a full-width figure. Pass `min_height=300` for a
smaller block such as a two-column control group. A guess that is close beats
a collapsed section.

## Pair Sessions (Code Mode)

These rules apply when driving a live notebook through `marimo pair` and
`marimo._code_mode` (see the `marimo-pair` skill).

**Never edit the `.py` file while a session runs.** The kernel is the source
of truth: direct file edits may never reach the user's UI, and the kernel can
overwrite them on save. Change cells only through Code Mode.

### Creating Cells

- Give every new cell a snake_case `name=` (e.g. `narrowband_probe`) and refer
  to it by name in later calls instead of by ID.
- `create_cell` hides code by default (`hide_code=True`). Pass
  `hide_code=False` for cells that compute or define constants
  (`X = ui_x.value`). Headings, UI, display and plot cells stay hidden.

### Submitting Code

Cell code ends on its last statement or expression — no trailing blank line.
When submitting code from a triple-quoted string, do not close the quotes on
their own line (`code = '''...\n'''`), that leaves the newline in the cell.

### Editing Existing Cells

`ctx.edit_cell` replaces the **whole** cell body — there is no patch mode. The
staleness check only proves you read the current text, not that your write
keeps it. In a pair session the user edits cells between your calls, so a body
composed from scratch silently deletes their work.

Read the cell in the same execute call that writes it, and rebuild the body
from the text you just read. Pass the body as `code=` (older marimo versions
accept it only as a keyword):

```python
async with cm.get_context() as ctx:
    current = ctx.cells['narrowband_probe'].code
    ctx.edit_cell('narrowband_probe', code=current.replace('width=500', 'width=700'))
    ctx.run_cell('narrowband_probe')
```

Rules:

- **Assume the user edited since your last write.** Compare the text you read
  with the version you last wrote. Where they differ, they changed it — keep
  every line the task does not require touching: names, comments, layout items,
  slider ranges, `mo.stop` guards.
- **Reuse the names you find.** If the notebook already defines
  `NARROWBAND_PROBE`, reference it. Never add a second name for the same value.
  Validation catches a duplicate definition, not two names for one object.
- **Add to a layout, do not rebuild it.** Insert the new item into the list you
  just read instead of retyping the whole `mo.hstack`.
- **Read in the writing call.** A cell listing from an earlier execute call is
  stale evidence. `ctx.cells[id].code` read in the same context also satisfies
  the staleness check. Never pass `skip_staleness_check=True` for a cell the
  user may have touched.
- **Check the diff.** Read the cell back after writing. Unrelated lines that
  moved, or a line count that dropped, mean you dropped user work.

If you do overwrite user work, say so immediately and show what you replaced.
Recovery is unlikely: `__marimo__/session/*.json` stores only code hashes, and
the notebook file is often untracked, so the lost text is gone.

### Re-running Cells That Own UI State

Re-running a cell recreates its `mo.ui.*` elements — any user-set widget state
(matrix pixels, file selections, ...) silently resets to the initial `value`
argument. If possible, do not edit or re-run the cell that owns a stateful
element. When it is unavoidable, the safe sequence is:

1. **Copy first:** read every stateful element's current value into scratchpad
   variables *before* re-running the owning cell. Dependent cells (e.g.
   `X = ui_x.value`) also re-run reactively as soon as the owning cell
   re-runs, so once that happens the old state is unrecoverable — do not
   plan to salvage it afterwards.
2. **Re-run** the owning cell.
3. **Restore** with `ctx.set_ui_value(element, saved)`, queued in the same
   context as the re-run (the value materializes at context exit). Re-run any
   dependent `.value` cells in a *separate* later call, or they compute from
   the pre-restore values.

## Formatting Tools

Projects usually exclude marimo notebooks from auto-formatters (e.g. `marimo`
in ruff's `extend-exclude`). Do not run `ruff format` / black on notebook
files — the inline-list style above intentionally diverges from black's
wrapping.
