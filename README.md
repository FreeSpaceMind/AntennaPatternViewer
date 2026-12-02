# Antenna Pattern Viewer

A PyQt6-based GUI application for visualizing and analyzing antenna far-field patterns.

## Overview

**Antenna Pattern Viewer** provides a comprehensive graphical interface for working with antenna far-field patterns. The application features a dockable widget architecture, allowing users to customize their workspace by rearranging, floating, or hiding different panels.

## Features

- **Dockable Interface**: All panels can be moved, resized, floated, or hidden
- **Multiple File Formats**: Support for GRASP .cut, NSI .ffd, TICRA .sph, ATAMS, and NPZ files
- **Interactive Visualization**: 1D cuts, 2D polar maps, true polar cuts, amplitude-over-phase panels, small multiples (one panel per frequency) and frequency sweeps of pattern metrics, with zoom, pan and export. Any of the line formats can be drawn against frequency instead of theta: gain, phase or axial ratio in chosen (θ, φ) directions, with comparison, statistics and processing. Whole-pattern metrics against frequency (directivity, radiation efficiency, reflector feed efficiencies, coverage statistics), a coverage distribution, group delay, u-v / az-el / θ-φ maps with contours, and specification masks against angle or frequency
- **Plot Control**: a floating Plot Style dialog (titles, labels, fonts, ticks, legend, grid, line styles, per-trace overrides, presets, JSON styles), pattern markers (peak, half-power beamwidth, first sidelobe), hover and delta cursors, specification masks from CSV or typed points with violation reporting, and a figure export dialog with vector formats
- **Pattern Processing**: 
  - Phase center translation
  - Polarization conversion
  - Measurement corrections (origin shifts) and antenna rotation
  - MARS reflection suppression with a filter taper
  - Amplitude and boresight normalization
- **Workspace**: plot settings first in the View panel, typed range selections with a frequency stepper and play, a wrapping plot toolbar, a Readout dock, several 2D views side by side, per-pattern comparison colours, and keyboard shortcuts for formats and frequencies
- **Session Files**: save and reopen the loaded files, their processing, the view, styles and masks together
- **Analysis Tools**:
  - Phase center calculation
  - Axial ratio analysis
  - Directivity computation
  - Spherical wave expansion
- **Flexible Views**:
  - Multiple frequency selection
  - Arbitrary cut angle selection
  - Gain, phase, and axial ratio plotting
  - Statistical analysis across cuts
- **Embeddable**: Can be used as a standalone app or embedded in larger applications

## Installation

### Prerequisites

- Python 3.9 or higher
- FarFieldSpherical package installed

### From Source

```bash
cd antenna-pattern-viewer
pip install -e .
```

### Dependencies

The package automatically installs:
- `farfield-spherical>=1.0.0` - Core pattern library
- `PyQt6>=6.4.0` - GUI framework
- `matplotlib>=3.5.0` - Plotting library
- `numpy>=1.21.0` - Numerical computing

## Usage

### Standalone Application

Run as a standalone application:

```bash
antenna-pattern-viewer
```

Or:

```bash
python -m antenna_pattern_viewer
```

### Embedding in Other Applications

The `AntennaPatternWidget` can be embedded in larger PyQt applications:

```python
from PyQt6.QtWidgets import QApplication, QMainWindow, QTabWidget
from antenna_pattern_viewer import AntennaPatternWidget

app = QApplication([])

# Create a main window with tabs
main_window = QMainWindow()
tabs = QTabWidget()

# Embed antenna pattern viewer as a tab
pattern_viewer = AntennaPatternWidget()
tabs.addTab(pattern_viewer, "Antenna Patterns")

# Add other tabs to your application
# tabs.addTab(other_widget, "Other Tool")

main_window.setCentralWidget(tabs)
main_window.show()

app.exec()
```

### Programmatic Pattern Loading

```python
from antenna_pattern_viewer import AntennaPatternWidget
from farfield_spherical import read_cut

# Create widget
viewer = AntennaPatternWidget()

# Load pattern programmatically
pattern = read_cut('antenna.cut')
viewer.data_model.set_pattern(pattern, 'antenna.cut')

# Show the widget
viewer.show()
```

### Connecting to Signals

```python
viewer = AntennaPatternWidget()

# Connect to pattern loaded signal
def on_pattern_loaded(pattern):
    print(f"Pattern loaded with {len(pattern.frequencies)} frequencies")

viewer.pattern_loaded.connect(on_pattern_loaded)

# Connect to status messages
viewer.status_message.connect(print)
```

## User Interface

### Panels

The application uses an icon sidebar for navigation with stacked panels:

- **File Manager**: Load, manage, and compare pattern files
- **View Panel**: Select frequencies, angles, plot types, and display options
- **Processing Panel**: Apply phase center translation, rotation, polarization conversion, boresight normalization, dual sphere processing
- **Analysis Panel**: Calculate phase centers, directivity, and spherical wave expansion
- **Export Panel**: Export plots and pattern data
- **2D View** (center): Interactive matplotlib plot with zoom, pan, grid, legend, axis limits, normalization, markers, cursors, masks, a Plot Style dialog and a figure export dialog
- **Data Display** (bottom): Shows pattern statistics and numerical data

### Menu Bar

- **File**
  - Save Session… (Ctrl+Shift+S)
  - Open Session… (Ctrl+Shift+O)

- **View**
  - Toggle panels visibility
  - Reset layout to defaults

- **Help**
  - About

### Customizing the Layout

- **Move panels**: Drag panel title bar to new location
- **Float panels**: Drag panel outside main window
- **Hide panels**: Click × on panel or use View menu
- **Reset layout**: View → Reset Layout

## Supported File Formats

### Reading
- **GRASP .cut**: Standard GRASP10 cut file format
- **NSI .ffd**: Near-field Systems far-field data
- **TICRA .sph**: Spherical wave expansion coefficients
- **ATAMS**: ATAMS measurement format
- **NPZ**: NumPy compressed format (native)

### Writing
- **NPZ**: Native format (recommended for Python workflows)
- **GRASP .cut**: Export to GRASP format
- **NSI .ffd**: Export to NSI format
- **CSV**: Comma-separated values

## Keyboard Shortcuts

- `Ctrl+O`: Open pattern
- `Ctrl+S`: Save pattern
- `Ctrl+E`: Export plot
- `Ctrl+Q`: Quit application

## Development

### Project Structure

```
antenna_pattern_viewer/
├── src/
│   └── antenna_pattern_viewer/
│       ├── __init__.py
│       ├── main.py
│       ├── antenna_pattern_widget.py
│       ├── data_model.py
│       ├── pattern_instance.py
│       ├── plotting.py
│       ├── widgets/
│       │   ├── left_panel_widget.py
│       │   ├── icon_sidebar.py
│       │   ├── view_panel.py
│       │   ├── processing_panel.py
│       │   ├── analysis_panel.py
│       │   ├── file_manager_widget.py
│       │   ├── export_widget.py
│       │   ├── pattern_list_widget.py
│       │   ├── pattern_strip.py
│       │   ├── plot_widget.py
│       │   ├── plot_2d_widget.py
│       │   ├── plot_3d_widget.py
│       │   ├── plot_nearfield_widget.py
│       │   ├── data_display_widget.py
│       │   └── collapsible_group.py
│       ├── workers/
│       │   └── swe_worker.py
│       └── dialogs/
│           └── nearfield_viewer.py
```

### Architecture

The application uses a **Model-View architecture**:

- **Data Model** (`PatternDataModel`): Central data store, emits signals on changes
- **Widgets**: Subscribe to model signals and update displays
- **Dockable Layout**: Each major component is a separate QDockWidget

This architecture ensures:
- All widgets stay synchronized automatically
- Easy to add new views of the same data
- Clean separation of concerns
- Simple to embed in other applications

## License

MIT License - see LICENSE file for details

## Related Packages

- **FarFieldSpherical**: Core library for far-field pattern analysis (required dependency)

## Changelog

### Version 1.0.0
- Initial release
- Dockable widget architecture
- Support for multiple file formats
- 2D pattern visualization
- Pattern processing tools
- Analysis capabilities
- Embeddable in other applications