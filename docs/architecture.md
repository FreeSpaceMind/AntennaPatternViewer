# AntennaPatternViewer Architecture Guide

How the viewer is put together, for developers who extend or embed it: the
packages, the data model and its processing pipeline, the views and the
controller that connects them, the plot registry, and step-by-step recipes
for adding a processing step or a plot format.

The physics (pattern storage, transforms, metrics, efficiencies, coverage,
projections) lives in **FarFieldSpherical**; this package draws it and
holds the interactive state.

## Table of Contents

- [Package Structure](#package-structure)
- [Model, Views and Controller](#model-views-and-controller)
- [The Data Model](#the-data-model)
  - [Signals](#signals)
  - [Processing Pipeline](#processing-pipeline)
  - [View Parameters](#view-parameters)
  - [Pattern Instances](#pattern-instances)
- [The Main Window](#the-main-window)
- [The Controller: LeftPanelWidget](#the-controller-leftpanelwidget)
- [Plot Views and the X Axis](#plot-views-and-the-x-axis)
- [The 2D Plot](#the-2d-plot)
- [Several 2D Views](#several-2d-views)
- [Markers, Masks, Cursors and Styles](#markers-masks-cursors-and-styles)
- [Frequency Units](#frequency-units)
- [Sessions](#sessions)
- [Help](#help)
- [Background Workers](#background-workers)
- [Embedding](#embedding)
- [How To: Add a Processing Step](#how-to-add-a-processing-step)
- [How To: Add a Plot Format](#how-to-add-a-plot-format)
- [Tests](#tests)
- [Dependencies](#dependencies)

---

## Package Structure

```
src/antenna_pattern_viewer/
  __init__.py               Public API: AntennaPatternWidget, PatternDataModel, plot_pattern_cut
  __main__.py, main.py      Application entry point
  antenna_pattern_widget.py The main window: docks, menus, 2D views, Readout dock, sessions
  data_model.py             PatternDataModel: patterns, processing pipeline, view parameters
  pattern_instance.py       PatternInstance: one loaded pattern and its own settings
  pattern_math.py           Pattern arithmetic (A / B, |A / B|, A - B, A + B)
  plot_views.py             Registry of plot formats: key, x axis, layout, supported tools
  plotting.py               Plot functions: cuts, frequency response, comparison, statistics, 2D map
  plot_layouts.py           Polar cut, amplitude + phase, small multiples, metric sweep, coverage
  plot_style.py             PlotStyle and apply_style (user overrides applied after drawing)
  plot_cursors.py           Data tips and A/B cursors
  pattern_markers.py        Marker table model, evaluation, readout rows, drawing
  spec_mask.py              Specification masks (against theta or frequency), CSV, reports
  units.py                  The frequency display unit (MHz/GHz)
  session.py                Session files: collect, write, read, restore

  widgets/
    left_panel_widget.py    Controller: icon sidebar, pattern list and the stacked panels
    icon_sidebar.py         Panel buttons (with optional text labels)
    pattern_list_widget.py  Loaded patterns: active, comparison checkboxes, colour swatches
    file_manager_widget.py  File browser and loading (Panel 0)
    view_panel.py           What to draw (Panel 1)
    value_selector.py       Frequency / theta / phi selection: summary, typed ranges, stepper
    analysis_settings.py    Metric Settings: reflector half-angle, coverage region, threshold
    processing_panel.py     Processing controls (Panel 2)
    analysis_panel.py       SWE, near field, cross-pol metrics (Panel 3)
    export_widget.py        Pattern and plot export (Panel 4)
    plot_2d_widget.py       A 2D view: connects a PlotWidget to the model (primary or secondary)
    plot_widget.py          Canvas, toolbar, markers, masks, cursors, limits, styles
    flow_layout.py          Wrapping layout for the plot toolbar
    marker_readout.py       Marker readings table
    readout_panel.py        Cursor and mask text readout
    plot_3d_widget.py       3D surface view
    plot_nearfield_widget.py Near-field view
    data_display_widget.py  Pattern information
    figure_tools.py         Style and export buttons shared by the 3D and near-field views
    collapsible_group.py    A collapsible group box

  dialogs/                  Markers, masks, plot style, figure export, arithmetic,
                            SPH frequency choice, near-field viewer
  help/                     Help dialog, search, Markdown renderer, document registry
  workers/                  Background threads: pattern loading, SWE
```

---

## Model, Views and Controller

```
             set_*(), update_view_params()            signals
 Controller  ----------------------------->  Model  ------------>  Views
 (LeftPanelWidget and its panels)      (PatternDataModel)    (2D views, 3D, near field,
         ^                                                     data display, panels)
         |                         user input
         +-------------------------------------------------------------+
```

- **Model** (`PatternDataModel`): the loaded patterns, the active one, its
  processing state and processed result, the view parameters, and the
  comparison set. It emits signals when any of these change.
- **Views** take the model in their constructor, connect to its signals
  and redraw; they read the model but do not change it.
- **Controller** (`LeftPanelWidget`): receives the panels' signals and calls
  the model. The View panel's parameters go to the 2D view being edited.

---

## The Data Model

**File:** `data_model.py`

### Signals

| Signal | Payload | Emitted when |
|---|---|---|
| `pattern_loaded` | pattern or `None` | A pattern becomes the model's pattern (`set_pattern`, switching the active instance, removing the last one) |
| `pattern_modified` | processed pattern | The processing pipeline produced a new result |
| `view_parameters_changed` | `dict` | `set_view_param()` or `update_view_params()` |
| `processing_applied` | `str` (setting name) | A processing setting was changed through its `set_*()` method |
| `processing_failed` | `str` (message) | A pipeline step raised; the setting has been rolled back |
| `instances_changed` | — | An instance was added, removed, renamed or recoloured |
| `active_instance_changed` | `PatternInstance` or `None` | The active instance changed |
| `comparison_set_changed` | `list` of instance ids | The comparison set or a member's colour changed |

### Processing Pipeline

The model keeps the **original** pattern of the active instance and the
**processed** one. Processing is declarative: a state dictionary
(`default_processing_state()`) holds every setting, and the pipeline
always rebuilds the processed pattern from the original, so steps never
stack:

```python
PIPELINE = (
    ('coordinate_format',        lambda p, v: p.transform_coordinates(v)),
    ('polarization',             lambda p, v: p.assign_polarization(v)),
    ('amplitude_normalization',  lambda p, v: p.normalize_amplitude(v)),
    ('boresight_normalization',  lambda p, v: p.normalize_at_boresight()),
    ('theta_origin_shift',       lambda p, v: p.shift_theta_origin(v)),
    ('phi_origin_shift',         lambda p, v: p.shift_phi_origin(v)),
    ('phase_center_translation', lambda p, v: p.translate(list(v))),
    ('mars',                     lambda p, v: p.apply_mars(v[0], taper=v[1])),
    ('rotation',                 lambda p, v: p.rotate(v[0], v[1], v[2], method=v[3])),
)
```

Order matters: the coordinate format comes first because later steps
depend on it; measurement corrections run in the measurement frame; the
rigid rotation is last, after the phase centre has been moved to the
origin.

- **Caching.** `_run_pipeline` caches the pattern after each step that ran,
  keyed by the settings that produced it, so toggling a late step (rotation,
  say) re-runs only the steps from that point.
- **Failures.** `apply_processing(_failed_key=...)` catches a step that
  raises, resets the setting that was just changed, re-runs without it and
  emits `processing_failed`, so one bad value does not break every later
  toggle.
- **Per instance.** The state and the processed result are stored on the
  active `PatternInstance`, and restored when it becomes active again.
  `get_instance_pattern(instance)` returns any instance's processed
  pattern, running its pipeline once if it has never been active, which is
  what comparison plots draw.

Each setting has a `set_*()` method (`set_phase_center_translation`,
`set_mars`, `set_coordinate_format`, `set_polarization`, `set_rotation`,
…) that updates the state and runs the pipeline; `set_processing_state()`
replaces the whole state (session restore).

### View Parameters

A dictionary of what the primary 2D view draws, written by the View panel
(`ViewPanel.get_current_parameters()`) through
`update_view_params()` and saved per instance. The keys:

| Key | Meaning |
|---|---|
| `plot_type` | A view key from `plot_views.VIEWS` (`1d_cut`, `freq_cut`, `sweep`, `coverage_ccdf`, …) |
| `selected_frequencies`, `selected_phi`, `selected_theta` | Selections, in Hz and degrees |
| `value_type`, `component`, `show_cross_pol`, `unwrap_phase` | What is plotted |
| `statistics_enabled`, `statistic_type`, `statistic_over`, `show_range`, `percentile_range` | The statistic display mode |
| `sweep_metric` | The Metrics format's metric |
| `reflector_half_angle`, `coverage_region`, `coverage_threshold` | Metric Settings |
| `map_projection`, `contours`, `contour_levels`, `show_region` | 2D map options |
| `enable_comparison` | Overlay the comparison set |

`set_pattern()` clears the selections; switching instances restores that
instance's saved parameters.

### Pattern Instances

**File:** `pattern_instance.py`. One per loaded file (or derived pattern):

| Field | Purpose |
|---|---|
| `instance_id`, `display_name`, `source_file` | Identity (names are made unique by the model) |
| `pattern` | The pattern as read |
| `processing_state`, `processed_pattern` | Its own processing and result |
| `view_params` | Its saved view parameters |
| `color` | Its colour in comparison plots and the pattern list (assigned by `add_instance`) |
| `load_options` | Options it was read with (CUT frequency range, ATAMS interpolation), for sessions |
| `derived_from` | For an arithmetic result: the operation and inputs, to rebuild it in a session |

The model's multi-pattern API: `add_instance`, `remove_instance`,
`set_active_instance`, `get_active_instance`, `get_all_instances`,
`add_to_comparison`, `remove_from_comparison`, `get_comparison_instances`,
`get_comparison_compatibility`, `add_derived_instance`,
`set_instance_color`, `rename_instance`.

---

## The Main Window

**File:** `antenna_pattern_widget.py` — `AntennaPatternWidget(QMainWindow)`.

- **Docks.** The left panel (`LeftPanelWidget`); the 2D view tabbed with
  the 3D view, Data Display and Near Field; extra 2D views beside them; a
  Readout dock at the bottom (the left panel owns the bottom-left corner,
  so the readout sits under the plots only).
- **Menus.** File (sessions), View (new 2D view, frequency stepping,
  X-axis and format shortcuts, Readout, sidebar labels, reset layout), Help.
- **State.** Window geometry and dock arrangement are saved on close
  (`QSettings`); `reset_to_default_layout()` restores the default.
- **Status bar.** Load summaries, plot errors (`PlotWidget.error_occurred`),
  view and unit changes.

---

## The Controller: LeftPanelWidget

**File:** `widgets/left_panel_widget.py`. An icon sidebar, the pattern list
and a stack of panels: Files (or a custom first panel), View, Processing,
Analysis, Export.

`connect_signals()` wires the panels to the model:

- **View panel** → `on_view_params_changed()` → the active 2D view
  (`model.update_view_params()` for the primary view,
  `Plot2DWidget.set_params()` for a secondary one).
- **Processing panel** → one handler per setting, which calls the model's
  `set_*()` and refreshes the processing panel:

```python
def on_apply_phase_center(self, x, y, z, frequency):
    if self.data_model.original_pattern is None:
        return
    try:
        if self.processing_panel.apply_phase_center_check.isChecked():
            self.data_model.set_phase_center_translation([x, y, z])
        else:
            self.data_model.set_phase_center_translation(None)
        self.processing_panel.on_pattern_loaded(self.data_model.pattern)
    except Exception as e:
        logger.error(f"Failed to toggle phase center: {e}", exc_info=True)
```

  The redraw follows from `pattern_modified`; the handler does not emit view
  signals itself.
- **Analysis panel** → near-field results to the main window; cross-pol
  metrics on the processed pattern.
- **Comparison set changes** → the View panel's comparison status line.

`set_active_view(view)` points the View panel at a 2D view.

---

## Plot Views and the X Axis

**File:** `plot_views.py`. Every format the 2D view can draw is a
`PlotView` in `VIEWS`: a unique `key`, the `layout` that draws it (`cut`,
`2d_polar`, `polar_cut`, `amp_phase`, `small_multiples`, `sweep`, `ccdf`),
the `x_axis` it is drawn against, and flags for the tools that apply
(`polar`, `multi_axes`, `markers`, `cursors`, `masks`, `statistics`,
`comparison`).

| x axis | Traces | Selections |
|---|---|---|
| `theta` | selected frequencies × phi cuts, against theta | frequencies, phi |
| `frequency` | selected directions (each theta in each phi cut), against frequency; and metrics against frequency | theta, phi |
| `gain` | the coverage distribution of a region, one trace per frequency | frequencies |

The view key is what `plot_type` holds and what styles, remembered axis
limits and sessions are keyed by; the theta formats keep the keys the
viewer has always used. The View panel lists `views_for_axis()`, the plot
widget shows its tools from the flags, and `Plot2DWidget` routes to the
comparison plot when `view.comparison` is set.

The plotting functions serve every axis: `plot_pattern_cut`,
`plot_multiple_patterns`, `plot_pattern_statistics`,
`plot_amplitude_phase` and `plot_small_multiples` take `x_axis` and
`theta`; against frequency they read through `plotting.frequency_response()`.
Whole-pattern metrics (`plot_layouts.pattern_metric`) and the coverage
curve (`plot_coverage_ccdf`) call FarFieldSpherical's efficiency, beam and
coverage modules. `plot_layouts.METRIC_CATEGORIES` groups the metrics by
purpose (title, one-line purpose, metrics); the View panel's Category and
Metric selectors and its purpose note come from it, and
`ViewPanel._update_visibility()` shows the Metric Settings rows each metric
uses (`AnalysisSettings.show_parts`). A metric between patterns
(`pattern_squint`) is drawn by `plot_metric_sweep` from the comparison set.

---

## The 2D Plot

**Files:** `widgets/plot_2d_widget.py`, `widgets/plot_widget.py`.

`Plot2DWidget` connects to the model (`pattern_loaded`, `pattern_modified`,
`view_parameters_changed`, `comparison_set_changed`), reads its view
parameters (`params()`), and calls either
`PlotWidget.update_plot(...)` for the active pattern or
`PlotWidget.update_comparison_plot(...)` for the active pattern and the
comparison set, passing each pattern's colour. Analysis and map settings
travel as `options`.

`PlotWidget` owns the figure (drawn at a fixed 100 dpi on screen; Qt scales
for high-DPI displays), the toolbar (navigation, display toggles, tools,
the Axes popover, the Export menu, Style), the error banner and the
readouts. `update_plot` dispatches on `view.layout` and `view.x_axis`; after
drawing, `update_plot_formatting()` applies limits, masks, the user's
style, markers and cursors, then draws once.

- **Limits** are remembered per `limits_key()` (the format, plus the map
  projection) and per loaded pattern.
- **Errors.** A failed request shows the banner and emits
  `error_occurred`; if the same pattern drew before, the last good request
  (`_last_good`) is redrawn.
- **Resampled maps.** For the u-v and az/el projections, `update_plot`
  watches the axes' limits after drawing; a zoom or pan starts a short
  timer, and `resample_map_to_view()` redraws the map resampled over the
  visible window (plus a margin), remembered per limits key until Reset
  Scale or another pattern.
- **Readouts** (`MarkerReadout`, `ReadoutPanel`) sit under the canvas
  unless `detach_readouts()` moves them (the main window puts them in the
  Readout dock).

---

## Several 2D Views

The main window's first `Plot2DWidget` is *primary*: it draws the model's
view parameters. `AntennaPatternWidget.add_2d_view()` adds *secondary*
views that keep their own parameter dictionary (`params()`,
`set_params()`). Clicking a canvas emits `Plot2DWidget.activated`; the main
window then calls `LeftPanelWidget.set_active_view()`, which applies that
view's parameters to the View panel, and shows its readouts in the Readout
dock. All views share the model's patterns, processing and comparison set.
Sessions store the extra views' parameters as `extra_views`.

---

## Markers, Masks, Cursors and Styles

- **Markers** (`pattern_markers.py`): a `MarkerConfig` holds `Marker` rows
  (point, max/min with a range, beam analysis), each with an axis, target,
  optional reference, colour and display switches. `evaluate()` turns them
  into `Reading`s on the plotted traces (`Trace`, built from the lines and
  their `trace_name()`), `readout_rows()` into table rows,
  `draw_reading()` into artists. Frequency positions are stored in Hz.
- **Masks** (`spec_mask.py`): `SpecMask` limits against theta or frequency
  (stored in Hz), drawn only on plots against their axis, with
  `mask_report()` for violations and margins.
- **Cursors** (`plot_cursors.py`): `CursorTracker` on the Cartesian axes;
  it names x as theta, frequency (in the current unit) or gain.
- **Styles** (`plot_style.py`): a `PlotStyle` per format, applied after
  drawing by `apply_style()`, remembered in `QSettings` and sessions.

Markers, masks and cursors draw with collections and annotations, never
`Line2D`, so the data export, the Series table and the cursors only see
traces.

---

## Frequency Units

**File:** `units.py`. Frequencies are stored in Hz everywhere; plots draw
them in the unit set by `set_frequency_unit()` (MHz by default, so
scripts that never set it keep MHz). The viewer sets it from the frequency
selector's unit at start-up and on change
(`AntennaPatternWidget.on_frequency_unit_changed`), then calls
`PlotWidget.frequency_unit_changed()` on every view, which drops limits
remembered in the old unit and redraws. Plot code uses `freq_scale()`,
`freq_text()` and `freq_axis_label()`.

---

## Sessions

**File:** `session.py`. `collect_session(main_window)` gathers the loaded
files with their load options, each instance's processing, view
parameters, comparison membership and colour, the active instance, the
plot styles, masks, plot toolbar state, extra 2D views and the window
layout. `restore_session()` re-reads the files in the background (through
the file manager), applies each instance's state, rebuilds derived
patterns, and restores the views. Patterns themselves are not stored.

---

## Help

**Files:** `help/`. `help_content.py` registers the documents and finds
them in this package's `docs/` and, when installed, FarFieldSpherical's and
SphericalWaveExpansion's. `markdown_renderer.py` turns them into HTML
(headings, lists, code, tables with `\|` for a literal bar, inline
formatting); `help_dialog.py` shows them with search (`help_search.py`).
F1 opens the documentation, Shift+F1 the page for the current panel.

---

## Background Workers

**Files:** `workers/`. Both are `QThread`s:

- `PatternLoadWorker(jobs)` reads pattern files off the GUI thread,
  emitting `loaded(path, pattern)`, `failed(path, message, traceback)` and
  `progress(path, index, total)`. Format-specific options are asked for on
  the GUI thread first.
- `SWEWorker(pattern, frequency, r, nmax, mmax)` computes a spherical wave
  expansion, emitting `finished(swe)`, `error(message)` and
  `progress(message)`.

The main window waits for running workers when it closes, since a
`QThread` destroyed while running aborts the process.

---

## Embedding

```python
from antenna_pattern_viewer import AntennaPatternWidget
from farfield_spherical import read_ffd

viewer = AntennaPatternWidget(parent=your_window)
viewer.data_model.set_pattern(read_ffd("antenna.ffd"))
viewer.data_model.set_view_param('plot_type', 'freq_cut')
viewer.show_view_panel()        # also show_files_panel, show_processing_panel,
                                # show_analysis_panel, show_export_panel
viewer.status_message.connect(your_status_bar.showMessage)
```

The left panel's first slot can hold a custom widget instead of the file
manager, for a host that generates patterns rather than loading them:

```python
from antenna_pattern_viewer.widgets.left_panel_widget import LeftPanelWidget

left = LeftPanelWidget(
    data_model,
    first_panel_widget=MyGeneratorWidget(data_model),
    first_panel_config={"icon": "🔧", "tooltip": "Generator - Create patterns",
                        "name": "generator"},
    show_pattern_strip=False,
)
```

---

## How To: Add a Processing Step

1. **State.** Add the setting to `default_processing_state()` in
   `data_model.py` (its default must mean "off": `None` or `False`).
2. **Pipeline.** Add `(key, lambda pattern, value: ...)` to
   `PatternDataModel.PIPELINE` at the right point in the order. The
   function changes the pattern in place.
3. **Setter.** Add a `set_<key>()` method that stores the value, calls
   `self.apply_processing(_failed_key='<key>')` and emits
   `processing_applied`.
4. **Panel.** Add the controls and a signal to `ProcessingPanel`.
5. **Handler.** Connect the signal in `LeftPanelWidget.connect_signals()` to
   a handler that calls the setter and then
   `self.processing_panel.on_pattern_loaded(self.data_model.pattern)`.

Caching, per-instance saving, rollback on failure and sessions follow from
the state dictionary; nothing else needs changing.

---

## How To: Add a Plot Format

For a new format in the 2D view:

1. Add a `PlotView` to `plot_views.VIEWS` with its key, display name, x
   axis, layout and tool flags. The View panel, the Format shortcuts, the
   style dialog and the toolbar pick it up.
2. If the layout is new, add a branch on `view.layout` in
   `PlotWidget.update_plot` (and in `update_comparison_plot` if
   `comparison=True`), calling a plotting function that draws on the
   axes it is given.
3. If the View panel should show other selections or options for it,
   extend `ViewPanel._update_visibility()`.

For a separate view, write a widget that takes the data model, connects to
`pattern_loaded`, `pattern_modified` and `view_parameters_changed`, and add
it as a dock in `AntennaPatternWidget.setup_docks()` (`FigureTools` gives
it the Style and Export buttons the 3D and near-field views use).

---

## Tests

`tests/` runs headless (`QT_QPA_PLATFORM=offscreen`, matplotlib `Agg`);
`conftest.py` provides a `QApplication`, synthetic patterns
(`make_pattern`), a model fixture, and resets the frequency unit to MHz
around each test. Run with `pytest`.

---

## Dependencies

| Package | Role |
|---|---|
| **FarFieldSpherical** | Pattern data structure, I/O, transforms, metrics, efficiencies, coverage, projections |
| **PyQt6** | GUI |
| **matplotlib** | All plotting |
| **numpy** | Arrays |
| **scipy** | Interpolation (2D map smoothing and projections, masks) |
| **SphericalWaveExpansion (swe)** | Optional: SWE and near field in the Analysis panel |
