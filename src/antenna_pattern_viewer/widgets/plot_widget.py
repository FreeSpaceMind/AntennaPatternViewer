"""
Matplotlib integration widget for PyQt6.
"""

import numpy as np
import matplotlib
matplotlib.use('QtAgg')  # Use Qt5Agg backend for PyQt6 compatibility

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.backends.backend_qtagg import NavigationToolbar2QT as NavigationToolbar
from matplotlib.figure import Figure
import matplotlib.pyplot as plt
from typing import Tuple, Optional, Any

from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QCheckBox,
                             QLineEdit, QLabel, QFileDialog, QMessageBox)
from pathlib import Path
from PyQt6.QtCore import pyqtSignal, QSize

from ..plotting import plot_pattern_cut, plot_pattern_2d_polar, plot_multiple_patterns
from ..plot_style import PlotStyle, apply_style, cycle_colors, series_labels
from ..pattern_markers import MarkerConfig, Trace, draw_reading, evaluate, readout_rows, readout_text
from ..widgets.marker_readout import MarkerReadout
from ..widgets.readout_panel import ReadoutPanel
from ..plot_layouts import (plot_amplitude_phase, plot_coverage_ccdf, plot_frequency_sweep,
                            plot_metric_sweep, plot_polar_cut,
                            plot_small_multiples)
from ..spec_mask import SpecMask, draw_masks, mask_report, masks_for_axis
from ..plot_cursors import CursorTracker
from ..plot_views import VIEWS, get_view
from PyQt6.QtCore import QSettings

import logging

logger = logging.getLogger(__name__)


class PlotWidget(QWidget):
    """Widget containing matplotlib canvas and plot formatting controls."""

    # A plot request that could not be drawn: the reason, for a status bar
    error_occurred = pyqtSignal(str)

    # What each plot format supports comes from the view registry
    # (plot_views), so a new view needs no edits here.
    STYLE_FORMATS = tuple(VIEWS) + ('near_field',)
    STYLE_FORMAT_NAMES = {**{key: view.style_name for key, view in VIEWS.items()},
                          'near_field': 'Near field'}
    POLAR_FORMATS = tuple(k for k, v in VIEWS.items() if v.polar)
    MULTI_AXES_FORMATS = tuple(k for k, v in VIEWS.items() if v.multi_axes)
    MARKER_FORMATS = tuple(k for k, v in VIEWS.items() if v.markers)
    CURSOR_FORMATS = tuple(k for k, v in VIEWS.items() if v.cursors)
    MASK_FORMATS = tuple(k for k, v in VIEWS.items() if v.masks)
    SETTINGS_ORG = 'AntennaPatternViewer'
    SETTINGS_APP = 'PlotStyle'
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_pattern = None
        self.current_frequencies = None
        self.current_phi_angles = None
        self.current_theta_angles = None
        self.current_value_type = 'gain'
        self.current_show_cross_pol = False
        self.current_plot_format = '1d_cut'
        self.current_component = 'e_co'
        self.current_statistics_enabled = False
        self.current_show_range = True
        self.current_statistic_type = 'mean'
        self.current_percentile_range = (25, 75)
        # One style per plot format: a 1D cut and a 2D polar image want
        # different labels and ticks. Loaded from settings, edited live by
        # the Plot Style dialog, applied after every draw.
        self.styles = {key: PlotStyle() for key in self.STYLE_FORMATS}
        self.style_dialog = None
        self._cycle_colors = None
        self._comparison_args = None
        self.current_sweep_metric = 'peak_gain'
        # Analysis and map options from the View panel (plot_layouts.DEFAULT_OPTIONS
        # plus map_projection, contours, contour_levels, show_region)
        self.current_options = {}
        self.current_limits_key = '1d_cut'
        # The last plot request that drew, redrawn when a new one fails
        self._last_good = None
        self._restoring = False
        # Resampled maps (u-v, az/el): the window each one was zoomed to, by
        # limits key, and the limits the map on screen was drawn for
        self._map_zoom = {}
        self._map_drawn = None
        self._map_rendering = False
        self.current_pattern_name = None
        self.marker_config = MarkerConfig()
        self.markers_dialog = None
        self._data_axes = []          # the axes carrying data, in order
        self._marker_axes = []        # the subset markers and masks go on
        self.masks = []
        self.mask_dialog = None
        self._mask_artists = []
        self._mask_text = ""
        self._load_styles()
        self.current_colorbar = None

        # Remembered matplotlib limits and limit-field text, one entry per
        # plot format, created on demand by _limits() and _limit_fields().
        self.current_matplotlib_limits = {}
        self.axis_limits_memory = {}
        
        self.setup_ui()
        
    def setup_ui(self):
        """
        Canvas with one toolbar row above it (wrapping on a narrow window):
        matplotlib navigation | display toggles | tools (markers, cursors,
        masks) | Axes (limit fields and Reset Scale, in a popover) | Export
        menu | Style. An error banner sits between the toolbar and the canvas;
        the readouts go under the canvas unless detach_readouts() moves them.
        """
        from PyQt6.QtWidgets import (QFrame, QGridLayout, QMenu, QToolButton,
                                     QWidgetAction)
        from .flow_layout import FlowLayout

        layout = QVBoxLayout()
        layout.setSpacing(2)

        # The on-screen DPI is pinned: Qt scales for high-DPI screens itself,
        # and a site or user matplotlibrc with a large figure.dpi would
        # otherwise draw every label at that multiple. Exports set their own.
        self.figure = Figure(figsize=(10, 6), dpi=100, layout='tight')
        self.canvas = FigureCanvas(self.figure)
        self.toolbar = NavigationToolbar(self.canvas, self)
        self.toolbar.setIconSize(QSize(20, 20))

        bar = QWidget()
        flow = FlowLayout(bar, spacing=6)
        flow.addWidget(self.toolbar)

        def separator():
            line = QFrame()
            line.setFrameShape(QFrame.Shape.VLine)
            line.setFrameShadow(QFrame.Shadow.Sunken)
            line.setFixedHeight(22)
            flow.addWidget(line)

        # --- display toggles
        separator()
        self.grid_check = QCheckBox("Grid")
        self.grid_check.setChecked(True)
        self.grid_check.toggled.connect(self.update_plot_formatting)
        self.legend_colorbar_check = QCheckBox("Legend")
        self.legend_colorbar_check.setChecked(True)
        self.legend_colorbar_check.toggled.connect(self.update_plot_formatting)
        self.normalize_check = QCheckBox("Normalize")
        # toggled() passes the state, which would land in preserve_limits;
        # normalizing changes the y scale, so old limits must not be kept.
        self.normalize_check.toggled.connect(
            lambda _checked: self.replot_current_data(preserve_limits=False))
        self.smooth_check = QCheckBox("Smooth")
        self.smooth_check.setToolTip("Bicubic interpolation of the polar map")
        self.smooth_check.toggled.connect(
            lambda _checked: self.replot_current_data(preserve_limits=True))
        self.smooth_check.setVisible(False)
        for w in (self.grid_check, self.legend_colorbar_check, self.normalize_check,
                  self.smooth_check):
            flow.addWidget(w)

        # --- tools
        separator()
        self.markers_check = QCheckBox("Markers")
        self.markers_check.setToolTip("Draw the markers in the marker table (points, maxima and "
                                      "minima on any trace, beam analysis on theta cuts); their "
                                      "readings are listed in the readout")
        self.markers_check.toggled.connect(lambda _c: self.update_plot_formatting())
        self.markers_btn = QPushButton("…")
        self.markers_btn.setMaximumWidth(26)
        self.markers_btn.setToolTip("The marker table: add, edit and choose how each marker "
                                    "is shown")
        self.markers_btn.clicked.connect(self.open_markers_dialog)
        self.cursors_check = QCheckBox("Cursors")
        self.cursors_check.setToolTip("Hover for a data tip; click to pin cursor A, click again "
                                      "for B and the difference; right-click clears")
        self.cursors_check.toggled.connect(self._on_cursors_toggled)
        self.masks_btn = QPushButton("Masks…")
        self.masks_btn.setToolTip("Specification masks: import from CSV or define points; "
                                  "violations are reported in the readout")
        self.masks_btn.clicked.connect(self.open_mask_dialog)
        for w in (self.markers_check, self.markers_btn, self.cursors_check, self.masks_btn):
            flow.addWidget(w)

        # --- axes: limit fields and Reset Scale in a popover
        separator()
        self.axes_btn = QToolButton()
        self.axes_btn.setText("Axes")
        self.axes_btn.setToolTip("Axis limits and Reset Scale")
        self.axes_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.axes_panel = QWidget()
        grid = QGridLayout(self.axes_panel)
        grid.setContentsMargins(8, 8, 8, 8)

        def limit_edit():
            edit = QLineEdit()
            edit.setPlaceholderText("Auto")
            edit.setMaximumWidth(80)
            edit.editingFinished.connect(self.update_plot_formatting)
            edit.textChanged.connect(lambda _t: self._update_axes_button())
            return edit

        self.x_phi_label = QLabel("X-axis:")
        self.x_phi_min_edit, self.x_phi_max_edit = limit_edit(), limit_edit()
        self.x_to_label = QLabel("to")
        self.y_theta_label = QLabel("Y-axis:")
        self.y_theta_min_edit, self.y_theta_max_edit = limit_edit(), limit_edit()
        self.y_to_label = QLabel("to")
        self.z_label = QLabel("Z-axis:")
        self.z_min_edit, self.z_max_edit = limit_edit(), limit_edit()
        self.z_to_label = QLabel("to")
        rows = [(self.x_phi_label, self.x_phi_min_edit, self.x_to_label, self.x_phi_max_edit),
                (self.y_theta_label, self.y_theta_min_edit, self.y_to_label, self.y_theta_max_edit),
                (self.z_label, self.z_min_edit, self.z_to_label, self.z_max_edit)]
        for r, row in enumerate(rows):
            for c, w in enumerate(row):
                grid.addWidget(w, r, c)
        for w in (self.z_label, self.z_min_edit, self.z_to_label, self.z_max_edit):
            w.setVisible(False)
        self.reset_scale_btn = QPushButton("Reset Scale")
        self.reset_scale_btn.setToolTip("Forget the limits and fit the axes to the data")
        self.reset_scale_btn.clicked.connect(self.reset_scale)
        grid.addWidget(self.reset_scale_btn, 3, 0, 1, 4)
        axes_menu = QMenu(self.axes_btn)
        action = QWidgetAction(axes_menu)
        action.setDefaultWidget(self.axes_panel)
        axes_menu.addAction(action)
        self.axes_btn.setMenu(axes_menu)
        flow.addWidget(self.axes_btn)

        # --- export menu
        self.export_btn = QToolButton()
        self.export_btn.setText("Export")
        self.export_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        export_menu = QMenu(self.export_btn)
        export_menu.addAction("Figure…", self.export_figure)
        export_menu.addAction("Plot data (CSV)…", self.export_plotted_data).setToolTip(
            "The plotted curves, one x column and one y column per trace, as displayed")
        export_menu.addAction("Marker readings (CSV)…", self.export_marker_readings)
        self.export_btn.setMenu(export_menu)
        self.export_curves_btn = self.export_btn       # the name the strip button had
        flow.addWidget(self.export_btn)

        self.style_btn = QPushButton("Style…")
        self.style_btn.setToolTip("Titles, labels, fonts, legend, grid, ticks, line styles, "
                                  "per-trace colours and presets")
        self.style_btn.clicked.connect(self.open_style_dialog)
        flow.addWidget(self.style_btn)

        # Error banner: why the last request could not be drawn
        self.error_banner = QFrame()
        self.error_banner.setStyleSheet("QFrame { background: #fff4ce; border: 1px solid #e0b000;"
                                        " border-radius: 3px; }")
        banner = QHBoxLayout(self.error_banner)
        banner.setContentsMargins(8, 4, 4, 4)
        self.error_label = QLabel("")
        self.error_label.setWordWrap(True)
        self.error_label.setStyleSheet("border: none; background: transparent;")
        banner.addWidget(self.error_label, 1)
        close = QToolButton()
        close.setText("✕")
        close.setAutoRaise(True)
        close.setToolTip("Dismiss")
        close.clicked.connect(lambda: self.error_banner.setVisible(False))
        banner.addWidget(close)
        self.error_banner.setVisible(False)

        # Readouts for cursors and masks (text) and markers (table), with
        # fixed heights so many traces cannot crowd the plot.
        self.readout_label = ReadoutPanel()
        self.readout_label.setVisible(False)
        self.marker_readout = MarkerReadout()
        self.marker_readout.setVisible(False)
        self.readouts = QWidget()
        readout_layout = QVBoxLayout(self.readouts)
        readout_layout.setContentsMargins(0, 0, 0, 0)
        readout_layout.addWidget(self.marker_readout)
        readout_layout.addWidget(self.readout_label)
        self._marker_artists = []
        self._marker_text = ""
        self._marker_readings = []
        self._cursor_text = ""
        self.cursors = CursorTracker(self.canvas, lambda: self._data_axes or list(self.figure.axes),
                                     toolbar=self.toolbar)
        self.cursors.on_readout = self._on_cursor_readout

        layout.addWidget(bar)
        layout.addWidget(self.error_banner)
        layout.addWidget(self.canvas, 1)
        layout.addWidget(self.readouts)
        self.setLayout(layout)
        self._layout = layout

        self.current_plot_format = '1d_cut'
        self.current_colorbar = None

    def frequency_unit_changed(self):
        """
        Redraw after the frequency unit changed (units.set_frequency_unit):
        remembered limits of the views against frequency were in the old
        unit, so they are dropped.
        """
        for key in list(self.current_matplotlib_limits) + list(self.axis_limits_memory):
            if get_view(key.split(':')[0]).x_axis == 'frequency':
                self.current_matplotlib_limits.pop(key, None)
                self.axis_limits_memory.pop(key, None)
        view = get_view(self.current_plot_format)
        if view.x_axis == 'frequency':
            self.restore_axis_limits(self.current_limits_key)
        self.cursors.set_x_axis(view.x_axis)
        if self.markers_dialog is not None:
            self.markers_dialog.set_config(self.marker_config)
        if self.current_pattern is not None:
            self.replot_current_data(preserve_limits=False)

    # ------------------------------------------------------- resampled maps
    def _resampled_map_axes(self):
        """The axes of a u-v or az/el map on screen, else None."""
        view = get_view(self.current_plot_format)
        if view.layout != '2d_polar' or not self._data_axes:
            return None
        if self._projection(self.current_plot_format, self.current_options) \
                not in self.RESAMPLED_PROJECTIONS:
            return None
        return self._data_axes[0]

    def _watch_map_limits(self):
        """After drawing a resampled map, re-resample it when it is zoomed or panned."""
        ax = self._resampled_map_axes()
        if ax is None:
            self._map_drawn = None
            return
        self._map_drawn = (tuple(ax.get_xlim()), tuple(ax.get_ylim()))
        ax.callbacks.connect('xlim_changed', self._on_map_limits_changed)
        ax.callbacks.connect('ylim_changed', self._on_map_limits_changed)

    def _on_map_limits_changed(self, _ax):
        if self._map_rendering:
            return
        if not hasattr(self, '_map_timer'):
            from PyQt6.QtCore import QTimer
            self._map_timer = QTimer(self)
            self._map_timer.setSingleShot(True)
            self._map_timer.setInterval(250)
            self._map_timer.timeout.connect(self.resample_map_to_view)
        self._map_timer.start()

    def resample_map_to_view(self):
        """
        Resample a u-v or az/el map over the window on screen (with a margin
        for small pans), so zooming in on a narrow beam shows it at full
        resolution rather than as enlarged pixels.
        """
        ax = self._resampled_map_axes()
        if ax is None or self._map_drawn is None:
            return
        (x0, x1), (y0, y1) = ax.get_xlim(), ax.get_ylim()
        (dx0, dx1), (dy0, dy1) = self._map_drawn
        span = max(abs(x1 - x0), abs(y1 - y0), 1e-12)
        if max(abs(x0 - dx0), abs(x1 - dx1), abs(y0 - dy0), abs(y1 - dy1)) < 0.01 * span:
            return                      # already drawn for this window
        mx, my = 0.1 * (x1 - x0), 0.1 * (y1 - y0)
        self._map_zoom[self.current_limits_key] = (min(x0, x1) - abs(mx), max(x0, x1) + abs(mx),
                                                   min(y0, y1) - abs(my), max(y0, y1) + abs(my))
        self.replot_current_data(preserve_limits=True)

    def detach_readouts(self) -> QWidget:
        """
        Take the readouts out from under the canvas and return them, for a
        host that shows them elsewhere (the main window's Readout dock).
        """
        self._layout.removeWidget(self.readouts)
        return self.readouts

    def _update_axes_button(self):
        """Mark the Axes button when any limit is set."""
        fields = (self.x_phi_min_edit, self.x_phi_max_edit, self.y_theta_min_edit,
                  self.y_theta_max_edit, self.z_min_edit, self.z_max_edit)
        set_any = any(f.text().strip() for f in fields)
        self.axes_btn.setText("Axes •" if set_any else "Axes")
        self.axes_btn.setToolTip("Axis limits are set" if set_any else "Axis limits and Reset Scale")

    def export_figure(self):
        """Save the figure through the export dialog (format, size, DPI)."""
        from ..dialogs.export_figure_dialog import ExportFigureDialog, save_figure

        if not self.figure.axes:
            QMessageBox.information(self, "Nothing to Export", "There is no plot to export.")
            return
        dialog = ExportFigureDialog(self.figure, self)
        if dialog.exec() != ExportFigureDialog.DialogCode.Accepted:
            return
        try:
            save_figure(self.figure, dialog.options())
            self.canvas.draw_idle()
        except Exception as e:
            logger.exception("Figure export failed")
            QMessageBox.critical(self, "Export Error", f"Failed to export the plot:\n{e}")

    def export_marker_readings(self):
        """Write the marker readout table to CSV."""
        import csv
        from .marker_readout import COLUMNS

        rows = self.marker_readout.rows()
        if not rows:
            QMessageBox.information(self, "Nothing to Export",
                                    "There are no marker readings. Turn Markers on first.")
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Marker Readings", "markers.csv",
                                              "CSV Files (*.csv);;All Files (*)")
        if not path:
            return
        if not Path(path).suffix:
            path = f"{path}.csv"
        try:
            with open(path, 'w', newline='', encoding='utf-8') as handle:
                writer = csv.writer(handle)
                writer.writerow(COLUMNS)
                writer.writerows(rows)
        except OSError as e:
            QMessageBox.critical(self, "Export Failed", f"Could not write the file:\n{e}")

    # ------------------------------------------------------------ errors
    def _show_error(self, text: str):
        self.error_label.setText(text)
        self.error_banner.setVisible(True)
        self.error_occurred.emit(text)

    def _restore_last_good(self, kind: str, same) -> bool:
        """
        Redraw the last plot that worked, if it was of the same kind and
        pattern; returns True when it did.
        """
        last = getattr(self, '_last_good', None)
        if last is None or self._restoring or last[0] != kind or not same(last[1]):
            return False
        self._restoring = True
        try:
            if kind == 'plot':
                self.update_plot(**last[1])
            else:
                self.update_comparison_plot(**last[1])
        finally:
            self._restoring = False
        return True

    def update_plot(self, pattern, frequencies, phi_angles, value_type,
                    show_cross_pol, unwrap_phase, plot_format, component,
                    statistics_enabled=False, show_range=True,
                    statistic_type='mean', percentile_range=(25, 75),
                    preserve_limits=True, pattern_key=None, sweep_metric='peak_gain',
                    pattern_name=None, theta_angles=None, options=None
    ):
        """
        Update the plot with new data and parameters.
        
        Args:
            pattern: FarFieldSpherical object
            frequencies: Frequency or list of frequencies to plot (theta-axis views)
            phi_angles: Phi angle or list of phi angles to plot
            theta_angles: Theta angle or list of theta angles: the directions
                plotted by the frequency-axis views (plot_views), with phi
            value_type: Type of value to plot ('gain', 'phase', 'axial_ratio')
            show_cross_pol: Whether to show cross-polarization
            plot_format: Plot format ('1d_cut', '2d_polar', 'near_field')
            component: Component to plot ('e_co', 'e_cx', 'e_theta', 'e_phi')
            statistics_enabled: Whether to plot statistics instead of individual cuts
            show_range: Whether to show min/max range for statistics
            statistic_type: Type of statistic ('mean', 'median', 'rms', 'percentile', 'std')
            percentile_range: Tuple of (lower, upper) percentiles
            options: analysis and map settings: reflector_half_angle,
                coverage_region, coverage_threshold (metrics and coverage),
                map_projection, contours, contour_levels, show_region (2D map)
        """
        call = {k: v for k, v in locals().items() if k != 'self'}
        self._map_rendering = True
        try:
            self._update_plot(**call)
        finally:
            self._map_rendering = False
        self._watch_map_limits()

    def _update_plot(self, pattern, frequencies, phi_angles, value_type,
                    show_cross_pol, unwrap_phase, plot_format, component,
                    statistics_enabled=False, show_range=True,
                    statistic_type='mean', percentile_range=(25, 75),
                    preserve_limits=True, pattern_key=None, sweep_metric='peak_gain',
                    pattern_name=None, theta_angles=None, options=None
    ):
        """update_plot's body; the wrapper lets resampled maps watch their limits."""
        call = {k: v for k, v in locals().items() if k != 'self'}
        import numpy as np
        from ..plotting import plot_pattern_cut, plot_pattern_2d_polar, plot_pattern_statistics
        if not self._restoring:
            self.error_banner.setVisible(False)
        
        # Track if plot format is changing (for axis limits handling)
        old_plot_format = self.current_plot_format
        options = dict(options or {})
        old_limits_key = self.current_limits_key
        limits_key = self.limits_key(plot_format, options)
        # A different map projection is a different set of axes: its limits
        # are kept apart like another format's.
        format_changing = (old_limits_key != limits_key)

        # Store current parameters for replotting
        self.current_pattern = pattern
        self.current_frequencies = frequencies
        self.current_phi_angles = phi_angles
        self.current_theta_angles = theta_angles
        self.current_value_type = value_type
        self.current_show_cross_pol = show_cross_pol
        self.current_unwrap_phase = unwrap_phase
        self.current_plot_format = plot_format
        self.current_component = component
        self.current_statistics_enabled = statistics_enabled
        self.current_show_range = show_range
        self.current_statistic_type = statistic_type
        self.current_percentile_range = percentile_range
        self.current_pattern_key = pattern_key
        self.current_sweep_metric = sweep_metric
        self.current_pattern_name = pattern_name
        self.current_options = options
        self.current_limits_key = limits_key
        self._comparison_args = None

        # Update control labels and visibility based on plot format
        self.update_controls_for_plot_format(format_changing, old_limits_key)

        # Axis limits describe the pattern they were taken from. Keeping them
        # across a different pattern leaves a narrow-beam pattern drawn on a
        # +/-180 degree axis, so they are dropped when the pattern changes.
        #
        # The key must identify the loaded pattern, not the object handed in:
        # every processing step builds a new FarFieldSpherical, so keying on
        # id(pattern) dropped the limits whenever MARS or any other step was
        # toggled, rescaling the axes mid-comparison. Callers that know which
        # instance is displayed pass its id; the fallback keeps the old
        # behaviour for callers that do not.
        if pattern_key is None:
            pattern_key = id(pattern) if pattern is not None else None
        if pattern_key != getattr(self, '_limits_pattern_key', None):
            self.clear_saved_limits()
            self._limits_pattern_key = pattern_key
            preserve_limits = False

        # Save current matplotlib axis limits before clearing (skip if resetting)
        if preserve_limits and self.figure.axes and not format_changing:
            ax = self._data_axes[0] if self._data_axes else self.figure.axes[0]
            limits = self._limits(old_limits_key)
            limits['ylim'] = ax.get_ylim()
            if hasattr(ax, 'set_theta_zero_location'):
                if getattr(self, 'current_colorbar', None):
                    limits['zlim'] = self.current_colorbar.mappable.get_clim()
            else:
                limits['xlim'] = ax.get_xlim()

        # Clear the current figure and create the axes the format needs;
        # the multi-axes layouts create their own.
        self.figure.clear()
        self.current_colorbar = None
        self._data_axes = []
        self._marker_axes = []
        self.ax = None
        if self.uses_polar_axes(plot_format, options):
            self.ax = self.figure.add_subplot(111, projection='polar')
        elif plot_format not in self.MULTI_AXES_FORMATS:
            self.ax = self.figure.add_subplot(111)
        self._apply_color_cycle(plot_format, frequencies, phi_angles, show_cross_pol,
                                theta_angles)
        view = get_view(plot_format)
        x_axis = view.x_axis

        try:
            # Statistics against frequency: across the selected directions
            if statistics_enabled and view.statistics and x_axis == 'frequency':
                plot_pattern_statistics(
                    pattern=pattern, x_axis='frequency', theta=theta_angles, phi=phi_angles,
                    component=component, value_type=value_type, statistic=statistic_type,
                    percentile_range=percentile_range, show_range=show_range, ax=self.ax)

            # Statistics on the 2D polar map: a map of the statistic across
            # the selected frequencies at every (theta, phi)
            elif statistics_enabled and view.statistics and view.layout == '2d_polar':
                vmin, vmax = self.get_colorbar_limits()
                _fig, cbar = plot_pattern_2d_polar(
                    pattern=pattern, frequency=frequencies, component=component,
                    value_type=value_type, ax=self.ax, unwrap_phase=unwrap_phase,
                    normalize=self.normalize_check.isChecked(),
                    interpolation='bicubic' if self.smooth_check.isChecked() else 'none',
                    vmin=vmin, vmax=vmax, statistic=statistic_type,
                    percentile_range=percentile_range, **self._map_kwargs(options))
                self.current_colorbar = cbar

            # Statistics plot across phi cuts or frequencies against theta
            elif statistics_enabled and view.statistics:
                # What the statistic is taken across: chosen in the View
                # panel ('phi' or 'frequency'). Callers that do not say get
                # the old rule: across cuts when several are selected, else
                # across frequencies when several are, else across cuts.
                statistic_over = (options or {}).get('statistic_over')
                if statistic_over not in ('phi', 'frequency'):
                    many_phi = isinstance(phi_angles, (list, tuple)) and len(phi_angles) > 1
                    many_freq = isinstance(frequencies, (list, tuple)) and len(frequencies) > 1
                    statistic_over = 'frequency' if (many_freq and not many_phi) else 'phi'
                if statistic_over == 'frequency':
                    freq_for_stats = frequencies        # across the selected frequencies
                else:
                    freq_for_stats = frequencies if isinstance(frequencies, (int, float)) else frequencies[0]
                
                # Pass the selected cuts through for statistic_over='phi' too,
                # so the statistics describe what the user chose.
                phi_for_stats = (phi_angles if statistic_over == 'phi' else (
                    phi_angles if isinstance(phi_angles, (int, float)) else phi_angles[0]
                ))
                
                plot_pattern_statistics(
                    pattern=pattern,
                    statistic_over=statistic_over,
                    frequency=freq_for_stats,
                    phi=phi_for_stats,
                    component=component,
                    value_type=value_type,
                    statistic=statistic_type,
                    percentile_range=percentile_range,
                    show_range=show_range,
                    ax=self.ax
                )
            
            # 2D polar plot
            elif view.layout == "2d_polar":
                vmin, vmax = self.get_colorbar_limits()
                interpolation = 'bicubic' if self.smooth_check.isChecked() else 'none'
                fig, cbar = plot_pattern_2d_polar(
                    pattern=pattern,
                    frequency=frequencies,
                    component=component,
                    value_type=value_type,
                    ax=self.ax,
                    unwrap_phase=unwrap_phase,
                    normalize=self.normalize_check.isChecked(),
                    interpolation=interpolation,
                    vmin=vmin,
                    vmax=vmax,
                    **self._map_kwargs(options),
                )
                # Store colorbar reference for formatting updates
                self.current_colorbar = cbar

            elif view.layout == 'polar_cut':
                plot_polar_cut(pattern, frequencies, phi_angles, value_type=value_type,
                               component=component, show_cross_pol=show_cross_pol,
                               unwrap_phase=unwrap_phase, ax=self.ax,
                               normalize=self.normalize_check.isChecked(),
                               colors=self._cycle_colors)

            elif view.layout == 'amp_phase':
                ax_amp, ax_phase = plot_amplitude_phase(
                    pattern, frequencies, phi_angles, component=component,
                    show_cross_pol=show_cross_pol, unwrap_phase=unwrap_phase,
                    normalize=self.normalize_check.isChecked(), fig=self.figure,
                    colors=self._cycle_colors, x_axis=x_axis, theta=theta_angles)
                self.ax = ax_amp
                self._data_axes = [ax_amp, ax_phase]
                self._marker_axes = [ax_amp]

            elif view.layout == 'small_multiples':
                axes = plot_small_multiples(
                    pattern, frequencies, phi_angles, value_type=value_type,
                    component=component, show_cross_pol=show_cross_pol,
                    unwrap_phase=unwrap_phase, normalize=self.normalize_check.isChecked(),
                    fig=self.figure, colors=self._cycle_colors, x_axis=x_axis,
                    theta=theta_angles)
                self.ax = axes[0]
                self._data_axes = list(axes)
                self._marker_axes = list(axes)

            elif view.layout == 'sweep':
                plot_frequency_sweep(pattern, phi_angles, metric=sweep_metric,
                                     component=component, ax=self.ax, colors=self._cycle_colors,
                                     options=options, pattern_name=pattern_name)

            elif view.layout == 'ccdf':
                plot_coverage_ccdf([pattern], [pattern_name or 'Pattern'], frequencies,
                                   component=component, options=options, ax=self.ax,
                                   colors=self._cycle_colors)

            # 1D line against theta or frequency (default)
            else:
                plot_pattern_cut(
                    pattern=pattern,
                    frequency=frequencies,
                    phi=phi_angles,
                    theta=theta_angles,
                    x_axis=x_axis,
                    show_cross_pol=show_cross_pol,
                    value_type=value_type,
                    component=component,
                    ax=self.ax,
                    unwrap_phase=unwrap_phase,
                    normalize=self.normalize_check.isChecked(),
                    colors=self._cycle_colors,
                    pattern_name=pattern_name,
                )

            if not self._data_axes:
                self._data_axes = [self.ax]
            if view.layout == 'cut' and view.markers:
                self._marker_axes = [self.ax]

            # Restore saved axis limits to preserve scale across data changes.
            # Shared axes propagate x; y goes to the first (amplitude) panel.
            if preserve_limits:
                limits = self._limits(limits_key)
                if not self.uses_polar_axes(plot_format, options) and limits.get('xlim'):
                    self.ax.set_xlim(limits['xlim'])
                if limits.get('ylim'):
                    self.ax.set_ylim(limits['ylim'])

            # Apply formatting
            self.update_plot_formatting()
            if not self._restoring:
                self._last_good = ('plot', call)

        except Exception as e:
            logger.exception("Plotting error: %s", e)
            name = get_view(plot_format).name
            message = f"Could not draw {name}: {e}"
            if self._restore_last_good('plot', lambda c: c.get('pattern_key') == call.get('pattern_key')):
                self._show_error(message + "  Showing the previous plot.")
                return
            self._show_error(message)
            if self.ax is None:
                self.figure.clear()
                self.ax = self.figure.add_subplot(111)
            self._data_axes = [self.ax]
            self._marker_axes = []
            self.ax.clear()
            self.ax.text(0.5, 0.5, f'Error plotting:\n{str(e)}',
                        ha='center', va='center', transform=self.ax.transAxes,
                        fontsize=10, color='red')
            self.ax.set_xlim(0, 1)
            self.ax.set_ylim(0, 1)
            self.ax.axis('off')
            # Do not let the 0-1 placeholder limits be captured and then pinned
            # onto the next successful plot.
            self.clear_saved_limits()
            # The success path is drawn by update_plot_formatting(); only the
            # error placeholder needs its own draw. Drawing here unconditionally
            # rendered every figure twice.
            self.canvas.draw()

    def update_comparison_plot(self, patterns, labels, frequencies, phi_angles,
                               value_type, show_cross_pol, unwrap_phase=True,
                               preserve_limits=True, plot_format='1d_cut',
                               theta_angles=None, component='e_co', sweep_metric='peak_gain',
                               options=None, colors=None):
        """
        Plot multiple patterns on the same axes for comparison.

        Args:
            patterns: List of FarFieldSpherical objects
            labels: List of legend labels for each pattern
            frequencies: List of frequencies to plot (applied to all patterns)
            phi_angles: List of phi angles to plot (applied to all patterns)
            value_type: Type of value to plot ('gain', 'phase', 'axial_ratio')
            show_cross_pol: Whether to show cross-polarization
            unwrap_phase: Whether to unwrap phase values
            plot_format: a view that supports comparison ('1d_cut' against
                theta, 'freq_cut' against frequency; see plot_views)
            theta_angles: directions' theta for the frequency view
            component: field component for the frequency view
        """
        call = {k: v for k, v in locals().items() if k != 'self'}
        if not self._restoring:
            self.error_banner.setVisible(False)
        view = get_view(plot_format)
        x_axis = view.x_axis
        options = dict(options or {})
        old_limits_key = self.current_limits_key
        format_changing = old_limits_key != plot_format
        self.current_limits_key = plot_format
        self.current_sweep_metric = sweep_metric
        self.current_options = options

        # Store current parameters (use first pattern as reference)
        self.current_pattern = patterns[0] if patterns else None
        self.current_frequencies = frequencies
        self.current_phi_angles = phi_angles
        self.current_theta_angles = theta_angles
        self.current_value_type = value_type
        self.current_show_cross_pol = show_cross_pol
        self.current_unwrap_phase = unwrap_phase
        self.current_plot_format = plot_format
        self.current_component = component
        self.current_statistics_enabled = False
        self.current_colorbar = None
        # Remembered so that a replot from the strip or the style dialog
        # redraws the comparison rather than the active pattern alone.
        self._comparison_args = dict(patterns=list(patterns), labels=list(labels),
                                     frequencies=frequencies, phi_angles=phi_angles,
                                     value_type=value_type, show_cross_pol=show_cross_pol,
                                     unwrap_phase=unwrap_phase, plot_format=plot_format,
                                     theta_angles=theta_angles, component=component,
                                     sweep_metric=sweep_metric, options=options, colors=colors)

        # Update control labels for the view
        self.update_controls_for_plot_format(format_changing, old_limits_key)

        # Save current matplotlib axis limits before clearing. Only limits
        # taken from the same view are kept: theta degrees must never be
        # pinned onto a frequency axis.
        limits = self._limits(plot_format)
        if preserve_limits and self.figure.axes and not format_changing:
            ax = self.figure.axes[0]
            if not hasattr(ax, 'set_theta_zero_location'):  # Not polar
                limits['xlim'] = ax.get_xlim()
                limits['ylim'] = ax.get_ylim()
        elif not preserve_limits:
            limits['xlim'] = limits['ylim'] = None

        # Clear the current figure and create new axes
        self.figure.clear()
        self.ax = self.figure.add_subplot(111)
        self._data_axes = [self.ax]
        self._marker_axes = [self.ax]

        try:
            # plot_multiple_patterns expects phi_angles as a list of lists (one per pattern)
            # where each inner list contains the phi angles to plot for that pattern
            # Same for frequencies - wrap in list per pattern
            num_patterns = len(patterns)
            phi_angles_per_pattern = [phi_angles] * num_patterns
            # Every selected frequency, as for a single pattern
            freq_per_pattern = [list(frequencies) if frequencies else None] * num_patterns

            if view.layout == 'sweep':
                plot_metric_sweep(patterns, labels, phi_angles, sweep_metric, component,
                                  options, ax=self.ax, colors=colors)
            elif view.layout == 'ccdf':
                plot_coverage_ccdf(patterns, labels, frequencies, component=component,
                                   options=options, ax=self.ax, colors=colors)
            else:
                plot_multiple_patterns(
                    patterns=patterns,
                    labels=labels,
                    frequencies=freq_per_pattern,
                    phi_angles=phi_angles_per_pattern,
                    show_cross_pol=show_cross_pol,
                    value_type=value_type,
                    unwrap_phase=unwrap_phase,
                    ax=self.ax,
                    x_axis=x_axis,
                    theta_angles=theta_angles,
                    component=component,
                    colors=colors,
                )

            # Restore saved axis limits
            if preserve_limits:
                if limits['xlim']:
                    self.ax.set_xlim(limits['xlim'])
                if limits['ylim']:
                    self.ax.set_ylim(limits['ylim'])

            # Apply formatting
            self.update_plot_formatting()
            if not self._restoring:
                self._last_good = ('comparison', call)

        except Exception as e:
            logger.exception("Comparison plotting error: %s", e)
            message = f"Could not draw the comparison ({view.name}): {e}"
            if self._restore_last_good('comparison', lambda c: c.get('labels') == call.get('labels')):
                self._show_error(message + "  Showing the previous plot.")
                return
            self._show_error(message)
            self.ax.clear()
            self.ax.text(0.5, 0.5, f'Error plotting comparison:\n{str(e)}',
                        ha='center', va='center', transform=self.ax.transAxes,
                        fontsize=10, color='red')
            self.ax.set_xlim(0, 1)
            self.ax.set_ylim(0, 1)
            self.ax.axis('off')
            self.clear_saved_limits()
            self.canvas.draw()

    MAP_OPTION_KEYS = ('map_projection', 'contours', 'contour_levels', 'show_region')

    @staticmethod
    def _projection(plot_format, options) -> str:
        if get_view(plot_format).layout != '2d_polar':
            return ''
        return (options or {}).get('map_projection') or 'polar'

    def limits_key(self, plot_format, options=None) -> str:
        """The key remembered limits are kept under: the format, plus the map projection."""
        projection = self._projection(plot_format, options)
        return plot_format if projection in ('', 'polar') else f"{plot_format}:{projection}"

    def uses_polar_axes(self, plot_format, options=None) -> bool:
        view = get_view(plot_format)
        if view.layout == '2d_polar':
            return self._projection(plot_format, options) == 'polar'
        return view.polar

    RESAMPLED_PROJECTIONS = ('uv', 'azel')

    def _map_kwargs(self, options) -> dict:
        """The 2D map's projection, contour, region and resampling-window arguments."""
        options = options or {}
        kwargs = {'projection': options.get('map_projection') or 'polar'}
        zoom = self._map_zoom.get(self.current_limits_key)
        if kwargs['projection'] in self.RESAMPLED_PROJECTIONS and zoom is not None:
            kwargs['map_extent'] = zoom
        if options.get('contours'):
            kwargs['contour_levels'] = list(options.get('contour_levels') or [-3.0, -10.0])
        if options.get('show_region'):
            kwargs['region'] = options.get('coverage_region')
        return kwargs

    def _limits(self, plot_format):
        """Remembered matplotlib limits for a plot format (created on demand)."""
        return self.current_matplotlib_limits.setdefault(
            plot_format, {'xlim': None, 'ylim': None, 'zlim': None})

    def _limit_fields(self, plot_format):
        """Remembered text of the limit fields for a plot format."""
        return self.axis_limits_memory.setdefault(
            plot_format, {'x_min': '', 'x_max': '', 'y_min': '', 'y_max': '', 'z_min': '', 'z_max': ''})

    def update_controls_for_plot_format(self, format_changing=False, old_plot_format=None):
        """Show the strip controls that make sense for the current plot format."""
        fmt = self.current_plot_format
        view = get_view(fmt)
        is_polar = self.uses_polar_axes(fmt, self.current_options)
        is_image = view.layout == '2d_polar'
        self.cursors.set_x_axis(view.x_axis)

        if format_changing and old_plot_format is not None:
            self.save_current_axis_limits(old_plot_format)

        self.legend_colorbar_check.setText("Colorbar" if is_image else "Legend")
        if is_image and is_polar:
            self.y_theta_label.setText("Theta:")
        elif fmt == 'polar_cut':
            self.y_theta_label.setText("Radial:")
        else:
            self.y_theta_label.setText("Y-axis:")
        self.x_phi_label.setText("X-axis:")

        show_x = not is_polar
        for widget in (self.x_phi_label, self.x_phi_min_edit, self.x_phi_max_edit):
            widget.setVisible(show_x)
        self.x_to_label.setVisible(show_x)

        for widget in (self.z_label, self.z_min_edit, self.z_to_label, self.z_max_edit):
            widget.setVisible(is_image)
        self.smooth_check.setVisible(is_image and is_polar)
        self.markers_check.setVisible(view.markers)
        self.markers_btn.setVisible(view.markers)
        self.cursors_check.setVisible(fmt in self.CURSOR_FORMATS)
        self.masks_btn.setVisible(fmt in self.MASK_FORMATS)
        if fmt in self.CURSOR_FORMATS and self.cursors_check.isChecked():
            self.cursors.enable()
        else:
            self.cursors.disable()

        if format_changing:
            self.restore_axis_limits(self.current_limits_key)

    def get_colorbar_limits(self):
        """Get colorbar limits from Z-axis controls."""
        try:
            vmin = float(self.z_min_edit.text()) if self.z_min_edit.text().strip() else None
        except ValueError:
            vmin = None
            
        try:
            vmax = float(self.z_max_edit.text()) if self.z_max_edit.text().strip() else None
        except ValueError:
            vmax = None
            
        return vmin, vmax

    def replot_current_data(self, preserve_limits=True):
        """Replot using stored parameters, as a comparison if that is what is shown."""
        comparison = getattr(self, '_comparison_args', None)
        if comparison is not None:
            self.update_comparison_plot(preserve_limits=preserve_limits, **comparison)
            return
        if self.current_pattern is not None:
            self.update_plot(
                pattern=self.current_pattern,
                frequencies=self.current_frequencies,
                phi_angles=self.current_phi_angles,
                theta_angles=getattr(self, 'current_theta_angles', None),
                value_type=self.current_value_type,
                show_cross_pol=self.current_show_cross_pol,
                unwrap_phase=self.current_unwrap_phase,
                plot_format=self.current_plot_format,
                component=self.current_component,
                statistics_enabled=self.current_statistics_enabled,
                show_range=self.current_show_range,
                statistic_type=self.current_statistic_type,
                percentile_range=self.current_percentile_range,
                preserve_limits=preserve_limits,
                pattern_key=getattr(self, 'current_pattern_key', None),
                sweep_metric=getattr(self, 'current_sweep_metric', 'peak_gain'),
                pattern_name=getattr(self, 'current_pattern_name', None),
                options=getattr(self, 'current_options', None),
            )
    
    def save_plot(self, filename):
        """Save the current plot to file."""
        self.figure.savefig(filename, dpi=300, bbox_inches='tight')
    
    def clear_plot(self):
        """Clear the current plot."""
        self.figure.clear()
        self.canvas.draw()
        self.current_pattern = None

    def save_current_axis_limits(self, plot_type):
        """Remember the limit fields for a plot type."""
        fields = self._limit_fields(plot_type)
        fields['x_min'] = self.x_phi_min_edit.text()
        fields['x_max'] = self.x_phi_max_edit.text()
        fields['y_min'] = self.y_theta_min_edit.text()
        fields['y_max'] = self.y_theta_max_edit.text()
        fields['z_min'] = self.z_min_edit.text()
        fields['z_max'] = self.z_max_edit.text()

    def restore_axis_limits(self, plot_type):
        """Put a plot type's remembered limit fields back into the strip."""
        fields = self._limit_fields(plot_type)
        self.x_phi_min_edit.setText(fields['x_min'])
        self.x_phi_max_edit.setText(fields['x_max'])
        self.y_theta_min_edit.setText(fields['y_min'])
        self.y_theta_max_edit.setText(fields['y_max'])
        self.z_min_edit.setText(fields['z_min'])
        self.z_max_edit.setText(fields['z_max'])

    def clear_axis_limits(self, plot_type=None):
        """Clear the limit fields for one plot type, or every plot type."""
        targets = [plot_type] if plot_type is not None else list(self.axis_limits_memory)
        for key in targets:
            fields = self._limit_fields(key)
            for name in fields:
                fields[name] = ''
        for edit in (self.x_phi_min_edit, self.x_phi_max_edit, self.y_theta_min_edit,
                     self.y_theta_max_edit, self.z_min_edit, self.z_max_edit):
            edit.setText('')

    def reset_scale(self):
        """Reset axis limits to auto-scale."""
        plot_type = self.current_limits_key
        self._map_zoom.pop(plot_type, None)
        self.current_matplotlib_limits[plot_type] = {'xlim': None, 'ylim': None, 'zlim': None}
        self.clear_axis_limits(plot_type)
        self.replot_current_data(preserve_limits=False)

    @staticmethod
    def _apply_axis_limit(setter, getter, min_text, max_text):
        """
        Apply whichever of a minimum and maximum the user actually typed.

        An empty field keeps the current value for that end of the axis, so a
        lower bound on its own works.
        """
        min_text = (min_text or "").strip()
        max_text = (max_text or "").strip()
        if not min_text and not max_text:
            return
        current_min, current_max = getter()
        try:
            new_min = float(min_text) if min_text else current_min
            new_max = float(max_text) if max_text else current_max
        except ValueError:
            return
        if new_min != new_max:
            setter(new_min, new_max)

    def get_plotted_data(self):
        """
        The curves currently drawn, as (x_label, x_values, [(label, y), ...]).

        Taken from the axes rather than recomputed, so what is written is what
        is displayed, including normalization and the chosen component.
        Returns None when nothing is plotted.
        """
        if not self.figure.axes:
            return None
        ax = self.figure.axes[0]
        traces = []
        for index, line in enumerate(ax.get_lines()):
            label = line.get_label()
            if label.startswith('_'):
                label = f"trace_{index + 1}"
            traces.append((label, line.get_xdata(), line.get_ydata()))
        if not traces:
            return None
        return ax.get_xlabel() or 'x', ax.get_ylabel() or 'y', traces

    def export_plotted_data(self):
        """Write the plotted curves to CSV."""
        import csv

        plotted = self.get_plotted_data()
        if plotted is None:
            QMessageBox.information(self, "Nothing to Export",
                                    "There is no plotted data to export.")
            return
        x_label, y_label, traces = plotted

        file_path, _ = QFileDialog.getSaveFileName(
            self, "Export Plot Data", "plot_data.csv",
            "CSV Files (*.csv);;All Files (*)")
        if not file_path:
            return
        if not Path(file_path).suffix:
            file_path = f"{file_path}.csv"

        # Traces can differ in length (a comparison of patterns sampled
        # differently), so each one carries its own x column.
        try:
            # UTF-8: the headers carry θ, φ and units Windows' code page cannot encode
            with open(file_path, 'w', newline='', encoding='utf-8') as handle:
                writer = csv.writer(handle)
                header = []
                for label, _x, _y in traces:
                    header += [f"{x_label} [{label}]", f"{y_label} [{label}]"]
                writer.writerow(header)
                for row in range(max(len(x) for _l, x, _y in traces)):
                    values = []
                    for _label, x, y in traces:
                        values += ([x[row], y[row]] if row < len(x) else ['', ''])
                    writer.writerow(values)
        except OSError as e:
            logger.error("Could not write %s: %s", file_path, e)
            QMessageBox.critical(self, "Export Failed", f"Could not write the file:\n{e}")
            return

        logger.info("Exported %d trace(s) to %s", len(traces), file_path)

    # --------------------------------------------------- markers / cursors
    def _markers_apply(self) -> bool:
        return (self.markers_check.isChecked()
                and get_view(self.current_plot_format).markers)

    def _plot_traces(self, axes) -> list:
        """The lines on the Cartesian data axes as the markers see them."""
        from ..plotting import trace_name

        traces = []
        multi = len(axes) > 1
        for index, ax in enumerate(axes):
            ylabel = ax.get_ylabel() or ''
            unit = ylabel[ylabel.rfind('(') + 1:ylabel.rfind(')')] if '(' in ylabel else ''
            unit = {'degrees': '°', 'deg': '°'}.get(unit, unit)
            gain = 'gain' in ylabel.lower() or (self.current_value_type == 'gain'
                                                 and 'phase' not in ylabel.lower())
            panel = ax.get_title() if multi else ''
            for line in ax.get_lines():
                name = trace_name(line)
                if not name or not line.get_visible():
                    continue
                traces.append(Trace(name=f"[{panel}] {name}" if panel else name,
                                    pattern=line.get_gid(), x=line.get_xdata(), y=line.get_ydata(),
                                    color=line.get_color(), axes_index=index,
                                    cross='cross' in name.lower(), gain=gain, y_unit=unit))
        return traces

    def _draw_markers(self, axes=None):
        """Evaluate the marker table on the plotted traces, draw it and fill the readout."""
        for artist in self._marker_artists:
            try:
                artist.remove()
            except (ValueError, NotImplementedError):
                pass
        self._marker_artists = []
        self._marker_text = ""
        self._marker_readings = []
        axes = [a for a in (self._data_axes if axes is None else axes)
                if a is not None and not hasattr(a, 'set_theta_zero_location')]
        traces = self._plot_traces(axes)
        x_axis = get_view(self.current_plot_format).x_axis
        if self.markers_dialog is not None and self.markers_dialog.isVisible():
            self._update_marker_dialog_context(traces, x_axis)
        if not axes or not self._markers_apply():
            self.marker_readout.setVisible(False)
            self._update_readout()
            return
        readings = evaluate(self.marker_config, traces, x_axis)
        self._marker_readings = readings
        for reading in readings:
            if reading.marker.show:
                ax = axes[reading.trace.axes_index]
                ylim = ax.get_ylim()
                self._marker_artists += draw_reading(ax, reading)
                ax.set_ylim(ylim)            # markers must not rescale the plot
        rows = readout_rows(readings, x_axis)
        self._marker_text = readout_text(rows)
        limited = sum(1 for m in self.marker_config.markers if m.applies_to_axis(x_axis)
                      and sum(r.marker is m for r in readings) >= self.marker_config.trace_limit)
        note = (f"(markers stop at {self.marker_config.trace_limit} traces each)"
                if limited else "")
        self.marker_readout.set_rows(rows, note)
        self.marker_readout.setVisible(bool(rows))
        self._update_readout()

    def _update_marker_dialog_context(self, traces, x_axis):
        default_x = None
        pinned = self.cursors.pinned()
        if pinned:
            default_x = pinned[0][0]
        elif self._data_axes:
            lo, hi = self._data_axes[0].get_xlim()
            default_x = round((lo + hi) / 2.0, 3)
        self.markers_dialog.set_context(x_axis, self.pattern_names(),
                                        [t.name for t in traces], default_x)

    def marker_readings(self) -> list:
        """The marker readings on the plot (pattern_markers.Reading)."""
        return list(self._marker_readings)

    def pattern_names(self) -> list:
        """Names of the patterns on the plot, in drawing order."""
        names = []
        for ax in self._data_axes or self.figure.axes:
            for line in ax.get_lines():
                name = line.get_gid()
                if name and name not in names:
                    names.append(name)
        return names

    def set_marker_config(self, config: MarkerConfig):
        self.marker_config = config.copy()
        if self.markers_dialog is not None:
            self.markers_dialog.set_config(self.marker_config)
        if self.figure.axes:
            self.update_plot_formatting()

    def open_markers_dialog(self):
        from ..dialogs.markers_dialog import MarkersDialog

        if self.markers_dialog is None:
            self.markers_dialog = MarkersDialog(self.marker_config, self)
            self.markers_dialog.config_changed.connect(self._on_marker_config_changed)
        else:
            self.markers_dialog.set_config(self.marker_config)
        axes = [a for a in self._data_axes
                if a is not None and not hasattr(a, 'set_theta_zero_location')]
        self._update_marker_dialog_context(self._plot_traces(axes),
                                           get_view(self.current_plot_format).x_axis)
        if not self.markers_check.isChecked():
            self.markers_check.setChecked(True)      # opening the dialog means "I want markers"
        self.markers_dialog.show()
        self.markers_dialog.raise_()
        self.markers_dialog.activateWindow()

    def _on_marker_config_changed(self, config):
        self.marker_config = config.copy()
        if self.figure.axes:
            self.update_plot_formatting()

    def _on_cursors_toggled(self, checked):
        if checked and self.current_plot_format in self.CURSOR_FORMATS:
            self.cursors.enable()
        else:
            self.cursors.disable()
        self._update_readout()

    def _on_cursor_readout(self, text):
        self._cursor_text = text
        self._update_readout()

    def _update_readout(self):
        # Marker readings have their own table (marker_readout)
        parts = [t for t in (self._cursor_text, self._mask_text) if t]
        self.readout_label.setText("\n".join(parts))
        self.readout_label.setVisible(bool(parts))

    # ------------------------------------------------------------ masks
    def set_masks(self, masks):
        """Replace the specification masks and redraw."""
        self.masks = [SpecMask.from_dict(m.to_dict()) for m in masks]
        if self.mask_dialog is not None:
            self.mask_dialog.set_masks(self.masks)
        if self.figure.axes:
            self.update_plot_formatting()

    def open_mask_dialog(self):
        from ..dialogs.mask_dialog import MaskDialog

        if self.mask_dialog is None:
            self.mask_dialog = MaskDialog(self.masks, self)
            self.mask_dialog.masks_changed.connect(self._on_masks_changed)
        else:
            self.mask_dialog.set_masks(self.masks)
        self.mask_dialog.set_context(*self._mask_context())
        self.mask_dialog.show()
        self.mask_dialog.raise_()
        self.mask_dialog.activateWindow()

    def _on_masks_changed(self, masks):
        self.masks = list(masks)
        if self.figure.axes:
            self.update_plot_formatting()

    def _draw_masks(self):
        """Draw the masks for this plot's x axis on the marker axes and report violations."""
        from ..plotting import trace_name

        for artist in self._mask_artists:
            try:
                artist.remove()
            except (ValueError, NotImplementedError):
                pass
        self._mask_artists = []
        self._mask_text = ""
        view = get_view(self.current_plot_format)
        axes = [a for a in self._marker_axes if a is not None]
        masks = masks_for_axis(self.masks, view.x_axis)
        if not masks or not view.masks or not axes:
            return
        reports = []
        from ..spec_mask import display_scale
        scale = display_scale(view.x_axis)
        for ax in axes:
            self._mask_artists += draw_masks(ax, masks, scale=scale)
            traces = [(trace_name(line), line.get_xdata(), line.get_ydata())
                      for line in ax.get_lines() if trace_name(line) and line.get_visible()]
            panel = f"[{ax.get_title()}] " if len(axes) > 1 and ax.get_title() else ""
            reports += [panel + line for line in mask_report(masks, traces, view.x_axis, scale)]
        self._mask_text = "\n".join(reports)

    def _mask_context(self):
        """The plot's x axis and x range, for the mask dialog's new masks."""
        view = get_view(self.current_plot_format)
        xlim = self._data_axes[0].get_xlim() if self._data_axes else None
        return view.x_axis, xlim

    def strip_state(self) -> dict:
        """The plot strip's settings, for a session file."""
        # The live limit fields belong to the current format's memory; the
        # memory is only written on a format change, so write it now.
        self.save_current_axis_limits(self.current_limits_key)
        return {
            'grid': self.grid_check.isChecked(),
            'legend': self.legend_colorbar_check.isChecked(),
            'normalize': self.normalize_check.isChecked(),
            'smooth': self.smooth_check.isChecked(),
            'markers': self.markers_check.isChecked(),
            'marker_config': self.marker_config.to_dict(),
            'cursors': self.cursors_check.isChecked(),
            'limits': {key: dict(value) for key, value in self.axis_limits_memory.items()},
            'current_limits': {'x_min': self.x_phi_min_edit.text(), 'x_max': self.x_phi_max_edit.text(),
                               'y_min': self.y_theta_min_edit.text(), 'y_max': self.y_theta_max_edit.text(),
                               'z_min': self.z_min_edit.text(), 'z_max': self.z_max_edit.text()},
        }

    def apply_strip_state(self, state: dict):
        """Restore the plot strip's settings from a session file."""
        if not state:
            return
        checks = {'grid': self.grid_check, 'legend': self.legend_colorbar_check,
                  'normalize': self.normalize_check, 'smooth': self.smooth_check,
                  'markers': self.markers_check, 'cursors': self.cursors_check}
        for key, widget in checks.items():
            if key in state:
                widget.blockSignals(True)
                widget.setChecked(bool(state[key]))
                widget.blockSignals(False)
        if state.get('marker_config'):
            self.marker_config = MarkerConfig.from_dict(state['marker_config'])
        for key, fields in (state.get('limits') or {}).items():
            self._limit_fields(key).update({k: str(v) for k, v in fields.items()})
        # The fields on screen follow the memory of whatever format is (or
        # becomes) current; a later format switch restores its own entry.
        self.restore_axis_limits(self.current_limits_key)
        self._on_cursors_toggled(self.cursors_check.isChecked())
        if self.current_pattern is not None:
            self.replot_current_data(preserve_limits=False)

    # ------------------------------------------------------------ style
    def current_style(self) -> PlotStyle:
        """The style for the plot format on screen."""
        key = self.current_plot_format if self.current_plot_format in self.styles else '1d_cut'
        return self.styles[key]

    def set_style(self, style: PlotStyle, plot_format=None):
        """Replace the style for a plot format, re-apply it and remember it."""
        key = plot_format or self.current_plot_format
        if key not in self.styles:
            key = '1d_cut'
        self.styles[key] = style.copy()
        self._save_styles()
        if key != self.current_plot_format:
            return
        # Replot rather than restyle in place: a field set back to Auto must
        # bring the plotting default back, and a colour cycle only takes
        # effect when the lines are drawn. The limits are kept.
        if self.current_pattern is not None:
            self.replot_current_data(preserve_limits=True)
        else:
            self.update_plot_formatting()

    def open_style_dialog(self):
        """Show the floating Plot Style dialog for the current plot format."""
        from ..dialogs.plot_style_dialog import PlotStyleDialog

        if self.style_dialog is None:
            self.style_dialog = PlotStyleDialog(self)
            self.style_dialog.style_changed.connect(self._on_style_changed)
        self.style_dialog.set_style(self.current_style(),
                                    self.STYLE_FORMAT_NAMES.get(self.current_plot_format,
                                                                self.current_plot_format))
        ax = self.figure.axes[0] if self.figure.axes else None
        self.style_dialog.set_series(series_labels(ax))
        self.style_dialog.show()
        self.style_dialog.raise_()
        self.style_dialog.activateWindow()

    def _on_style_changed(self, style):
        self.set_style(style)

    def _apply_color_cycle(self, plot_format, frequencies, phi_angles, show_cross_pol,
                           theta_angles=None):
        """
        Choose the line colours before the plotting function draws.

        The cut plotter takes an explicit colour list (one per frequency or
        per phi cut); anything drawing from the axes' own cycle picks the
        same colours up from set_prop_cycle.
        """
        style = self.styles.get(plot_format) or self.styles['1d_cut']
        self._cycle_colors = None
        if style.color_cycle in (None, '', 'default'):
            return
        def count(values):
            return len(values) if isinstance(values, (list, tuple, np.ndarray)) else 1
        if get_view(plot_format).x_axis == 'frequency':
            # One colour per direction
            wanted = count(theta_angles) * count(phi_angles)
        else:
            wanted = max(count(frequencies), count(phi_angles))
        colors = cycle_colors(style.color_cycle, max(wanted, 1))
        if colors:
            self._cycle_colors = colors
            if self.ax is not None:
                self.ax.set_prop_cycle(color=colors)

    def _settings(self) -> QSettings:
        return QSettings(self.SETTINGS_ORG, self.SETTINGS_APP)

    def _load_styles(self):
        try:
            settings = self._settings()
            for key in self.styles:
                text = settings.value(f"style/{key}")
                if text:
                    self.styles[key] = PlotStyle.from_json(text)
        except Exception as e:
            logger.warning("Saved plot styles could not be read: %s", e)

    def _save_styles(self):
        try:
            settings = self._settings()
            for key, style in self.styles.items():
                settings.setValue(f"style/{key}", style.to_json())
        except Exception as e:
            logger.warning("Plot styles could not be saved: %s", e)

    def clear_saved_limits(self):
        """Forget the remembered axis limits so the next plot auto-scales."""
        self._map_zoom = {}
        for key in self.current_matplotlib_limits:
            for axis in self.current_matplotlib_limits[key]:
                self.current_matplotlib_limits[key][axis] = None

    def update_plot_formatting(self):
        """Update plot formatting without replotting data."""
        axes = [a for a in self._data_axes if a is not None] or list(self.figure.axes)
        if not axes:
            return
        ax = axes[0]
        is_polar = hasattr(ax, 'set_theta_zero_location')

        for a in axes:
            a.grid(self.grid_check.isChecked())

        if is_polar:
            if getattr(self, 'current_colorbar', None):
                self.current_colorbar.ax.set_visible(self.legend_colorbar_check.isChecked())
                vmin, vmax = self.get_colorbar_limits()
                if vmin is not None or vmax is not None:
                    mappable = self.current_colorbar.mappable
                    current_vmin, current_vmax = mappable.get_clim()
                    mappable.set_clim(vmin=vmin if vmin is not None else current_vmin,
                                      vmax=vmax if vmax is not None else current_vmax)
                    self.current_colorbar.update_normal(mappable)
            elif ax.get_legend():
                ax.get_legend().set_visible(self.legend_colorbar_check.isChecked())
            # Radial limits
            self._apply_axis_limit(ax.set_ylim, ax.get_ylim,
                                   self.y_theta_min_edit.text(), self.y_theta_max_edit.text())
        else:
            for a in axes:
                if a.get_legend():
                    a.get_legend().set_visible(self.legend_colorbar_check.isChecked())
            # X and Y axis limits. A minimum on its own is applied too;
            # requiring both fields meant typing one did nothing. Shared x
            # propagates to every panel; y is the first (amplitude) panel.
            self._apply_axis_limit(ax.set_xlim, ax.get_xlim,
                                   self.x_phi_min_edit.text(), self.x_phi_max_edit.text())
            self._apply_axis_limit(ax.set_ylim, ax.get_ylim,
                                   self.y_theta_min_edit.text(), self.y_theta_max_edit.text())

        # Specification masks go on before the style so its legend rebuild
        # picks them up.
        self._draw_masks()

        # The user's style goes on last so it wins over the plotting defaults.
        style = self.current_style()
        secondary = style.copy()
        secondary.title = None
        try:
            for index, a in enumerate(axes):
                apply_style(self.figure, a, style if index == 0 else secondary,
                            colorbar=getattr(self, 'current_colorbar', None) if index == 0 else None,
                            legend_visible=self.legend_colorbar_check.isChecked())
        except Exception as e:      # a bad colour name must not kill the redraw
            logger.warning("Plot style could not be applied: %s", e)
        if self.style_dialog is not None and self.style_dialog.isVisible():
            self.style_dialog.set_series(series_labels(ax))

        self._draw_markers()
        self.cursors.refresh(axes)

        # The plotting functions used to call tight_layout(), which leaves a
        # placeholder engine and switched the figure's tight engine off on
        # the next replot; keep it enforced whatever drew the axes.
        self.figure.set_layout_engine('tight')
        self.canvas.draw()

