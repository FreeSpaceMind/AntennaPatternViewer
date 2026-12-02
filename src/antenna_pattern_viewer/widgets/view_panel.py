"""
View panel - Controls for visualizing pattern data.

Standalone panel for the icon sidebar navigation (no collapsible groups).

The X-axis selector picks what the 2D plot is drawn against (see
plot_views). Against theta the traces are the selected frequencies x phi
cuts; against frequency they are the selected theta x phi directions, so
the panel shows the Frequency list or the Theta list accordingly.
"""
import numpy as np
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLineEdit,
    QListWidget, QComboBox, QCheckBox, QLabel,
    QAbstractItemView, QPushButton, QDoubleSpinBox,
    QScrollArea, QSizePolicy
)
from PyQt6.QtCore import pyqtSignal, Qt

from ..plot_views import (DEFAULT_VIEW, X_AXES, get_view, view_for, views_for_axis)

STATISTICS_HINTS = {
    'gain': "The coverage distribution is itself a statistic over the region.",
    'theta': "Across the selected φ cuts at the first selected frequency "
             "(across frequencies when a single cut is selected).",
    '2d_polar': "Across the selected frequencies, at every θ, φ. Percentile and std "
                "show the spread.",
    'frequency': "Across the selected θ × φ directions, at each frequency.",
}


class ViewPanel(QWidget):
    """Panel containing visualization controls."""

    # Signal emitted when any parameter changes
    parameters_changed = pyqtSignal()

    def __init__(self, data_model, parent=None):
        super().__init__(parent)
        self.data_model = data_model
        self.current_pattern = None
        self._theta_values = np.array([])
        # The format last used on each axis, restored when switching back
        self._last_format = dict(DEFAULT_VIEW)
        self.setup_ui()
        self.connect_signals()

    def setup_ui(self):
        """Setup the view panel UI."""
        # Create scroll area
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # Create scrollable widget
        scroll_widget = QWidget()
        layout = QVBoxLayout(scroll_widget)
        layout.setSpacing(10)

        # === FREQUENCY SELECTION ===
        freq_group = QGroupBox("Frequency Selection")
        self.freq_group = freq_group
        freq_layout = QVBoxLayout(freq_group)

        self.frequency_list = QListWidget()
        self.frequency_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.frequency_list.setMaximumHeight(100)
        self.frequency_list.itemSelectionChanged.connect(self.parameters_changed.emit)
        freq_layout.addWidget(self.frequency_list)

        freq_buttons = QHBoxLayout()
        self.freq_select_all = QPushButton("Select All")
        self.freq_select_all.clicked.connect(self.select_all_frequencies)
        self.freq_clear_all = QPushButton("Clear All")
        self.freq_clear_all.clicked.connect(self.clear_all_frequencies)
        freq_buttons.addWidget(self.freq_select_all)
        freq_buttons.addWidget(self.freq_clear_all)
        freq_layout.addLayout(freq_buttons)

        layout.addWidget(freq_group)

        # === THETA ANGLE SELECTION (directions for the frequency axis) ===
        self.theta_group = QGroupBox("Theta Angle Selection")
        theta_layout = QVBoxLayout(self.theta_group)

        self.theta_list = QListWidget()
        self.theta_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.theta_list.setMaximumHeight(100)
        self.theta_list.setToolTip("Each selected θ is plotted in each selected φ cut")
        self.theta_list.itemSelectionChanged.connect(self.parameters_changed.emit)
        theta_layout.addWidget(self.theta_list)

        theta_buttons = QHBoxLayout()
        self.theta_boresight = QPushButton("Boresight")
        self.theta_boresight.setToolTip("Select θ = 0 only")
        self.theta_boresight.clicked.connect(self.select_boresight_theta)
        self.theta_clear_all = QPushButton("Clear All")
        self.theta_clear_all.clicked.connect(self.clear_all_theta)
        theta_buttons.addWidget(self.theta_boresight)
        theta_buttons.addWidget(self.theta_clear_all)
        theta_layout.addLayout(theta_buttons)

        layout.addWidget(self.theta_group)

        # === PHI ANGLE SELECTION ===
        phi_group = QGroupBox("Phi Angle Selection")
        self.phi_group = phi_group
        phi_layout = QVBoxLayout(phi_group)

        self.phi_list = QListWidget()
        self.phi_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.phi_list.setMaximumHeight(100)
        self.phi_list.itemSelectionChanged.connect(self.parameters_changed.emit)
        phi_layout.addWidget(self.phi_list)

        phi_buttons = QHBoxLayout()
        self.phi_select_all = QPushButton("Select All")
        self.phi_select_all.clicked.connect(self.select_all_phi)
        self.phi_clear_all = QPushButton("Clear All")
        self.phi_clear_all.clicked.connect(self.clear_all_phi)
        phi_buttons.addWidget(self.phi_select_all)
        phi_buttons.addWidget(self.phi_clear_all)
        phi_layout.addLayout(phi_buttons)

        layout.addWidget(phi_group)

        # === PLOT SETTINGS ===
        plot_group = QGroupBox("Plot Settings")
        plot_layout = QVBoxLayout(plot_group)

        # What the plot is drawn against, and the formats offered for it
        row0 = QHBoxLayout()
        row0.addWidget(QLabel("X-axis:"))
        self.x_axis_combo = QComboBox()
        for key, name in X_AXES.items():
            self.x_axis_combo.addItem(name, key)
        self.x_axis_combo.setToolTip("Theta: pattern cuts at the selected frequencies.\n"
                                     "Frequency: the response in the selected θ, φ directions.")
        self.x_axis_combo.currentIndexChanged.connect(self.on_x_axis_changed)
        row0.addWidget(self.x_axis_combo)
        row0.addStretch()
        plot_layout.addLayout(row0)

        # Plot format and value type in a row
        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Format:"))
        self.plot_format_combo = QComboBox()
        self._populate_formats('theta')
        self.plot_format_combo.currentIndexChanged.connect(self.on_plot_format_changed)
        row1.addWidget(self.plot_format_combo)
        row1.addWidget(QLabel("Value:"))
        self.value_type_combo = QComboBox()
        self.value_type_combo.addItems(["Gain", "Phase", "Axial Ratio", "Group Delay"])
        self.value_type_combo.setItemData(3, "−dφ/dω from the phase across all frequencies, in ns. "
                                             "Needs two or more frequencies",
                                          Qt.ItemDataRole.ToolTipRole)
        self.value_type_combo.currentTextChanged.connect(self.parameters_changed.emit)
        row1.addWidget(self.value_type_combo)
        plot_layout.addLayout(row1)

        # Component selection
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Component:"))
        self.component_combo = QComboBox()
        self.component_combo.addItems(["Co-pol", "Cross-pol", "E-theta", "E-phi"])
        self.component_combo.currentTextChanged.connect(self.parameters_changed.emit)
        row2.addWidget(self.component_combo)
        row2.addStretch()
        plot_layout.addLayout(row2)

        # Checkboxes in a row
        row3 = QHBoxLayout()
        self.show_cross_pol = QCheckBox("Show Cross-Pol")
        self.show_cross_pol.setChecked(False)
        self.show_cross_pol.toggled.connect(self.parameters_changed.emit)
        row3.addWidget(self.show_cross_pol)

        self.unwrap_phase = QCheckBox("Unwrap Phase")
        self.unwrap_phase.setChecked(False)
        self.unwrap_phase.toggled.connect(self.parameters_changed.emit)
        row3.addWidget(self.unwrap_phase)
        row3.addStretch()
        plot_layout.addLayout(row3)

        # Metric, shown only for the Metrics format: per-cut metrics (one
        # trace per phi cut) and whole-pattern metrics, under headings
        self.sweep_row = QWidget()
        row4 = QHBoxLayout(self.sweep_row)
        row4.setContentsMargins(0, 0, 0, 0)
        row4.addWidget(QLabel("Metric:"))
        self.sweep_metric_combo = QComboBox()
        from ..plot_layouts import PATTERN_METRICS, SWEEP_METRICS
        for heading, metrics in (("Per φ cut", SWEEP_METRICS), ("Whole pattern", PATTERN_METRICS)):
            self.sweep_metric_combo.addItem(f"— {heading} —", None)
            item = self.sweep_metric_combo.model().item(self.sweep_metric_combo.count() - 1)
            item.setEnabled(False)
            for key, label in metrics.items():
                self.sweep_metric_combo.addItem(label, key)
        self.sweep_metric_combo.setCurrentIndex(1)
        self.sweep_metric_combo.currentIndexChanged.connect(self.on_sweep_metric_changed)
        row4.addWidget(self.sweep_metric_combo)
        row4.addStretch()
        self.sweep_row.setVisible(False)
        plot_layout.addWidget(self.sweep_row)

        # 2D map options: projection, contour lines, the coverage region outline
        from farfield_spherical import PROJECTIONS
        self.map_row = QWidget()
        map_layout = QVBoxLayout(self.map_row)
        map_layout.setContentsMargins(0, 0, 0, 0)
        proj_row = QHBoxLayout()
        proj_row.addWidget(QLabel("Projection:"))
        self.projection_combo = QComboBox()
        for key, label in PROJECTIONS.items():
            self.projection_combo.addItem(label, key)
        self.projection_combo.setToolTip("u-v shows the front hemisphere; Az/El is azimuth over "
                                         "elevation with φ = 0 along azimuth")
        self.projection_combo.currentIndexChanged.connect(self.parameters_changed.emit)
        proj_row.addWidget(self.projection_combo)
        proj_row.addStretch()
        map_layout.addLayout(proj_row)
        contour_row = QHBoxLayout()
        self.contours_check = QCheckBox("Contours at")
        self.contours_check.toggled.connect(self.parameters_changed.emit)
        contour_row.addWidget(self.contours_check)
        self.contour_levels_edit = QLineEdit("-3, -10")
        self.contour_levels_edit.setToolTip("For gain: dB below the map's peak. Otherwise values")
        self.contour_levels_edit.setMaximumWidth(110)
        self.contour_levels_edit.editingFinished.connect(self.parameters_changed.emit)
        contour_row.addWidget(self.contour_levels_edit)
        self.show_region_check = QCheckBox("Region outline")
        self.show_region_check.setToolTip("Outline the coverage region (Analysis Settings)")
        self.show_region_check.toggled.connect(self.on_show_region_toggled)
        contour_row.addWidget(self.show_region_check)
        contour_row.addStretch()
        map_layout.addLayout(contour_row)
        self.map_row.setVisible(False)
        plot_layout.addWidget(self.map_row)

        layout.addWidget(plot_group)

        # === ANALYSIS SETTINGS (shown when the view uses them) ===
        from .analysis_settings import AnalysisSettings
        self.analysis_settings = AnalysisSettings()
        self.analysis_settings.changed.connect(self.parameters_changed.emit)
        layout.addWidget(self.analysis_settings)

        # === STATISTICS ===
        stats_group = QGroupBox("Statistics")
        self.stats_group = stats_group
        stats_layout = QVBoxLayout(stats_group)

        # Enable and show range checkboxes
        check_row = QHBoxLayout()
        self.enable_statistics = QCheckBox("Enable Statistics Plot")
        self.enable_statistics.setChecked(False)
        self.enable_statistics.toggled.connect(self.parameters_changed.emit)
        check_row.addWidget(self.enable_statistics)

        self.show_range = QCheckBox("Show Min/Max Range")
        self.show_range.setChecked(True)
        self.show_range.toggled.connect(self.parameters_changed.emit)
        check_row.addWidget(self.show_range)
        check_row.addStretch()
        stats_layout.addLayout(check_row)

        # Statistic type
        stat_row = QHBoxLayout()
        stat_row.addWidget(QLabel("Statistic:"))
        self.statistic_combo = QComboBox()
        self.statistic_combo.addItems(["mean", "median", "rms", "percentile", "std"])
        self.statistic_combo.currentTextChanged.connect(self.parameters_changed.emit)
        self.statistic_combo.currentTextChanged.connect(self.on_statistic_changed)
        stat_row.addWidget(self.statistic_combo)
        stat_row.addStretch()
        stats_layout.addLayout(stat_row)

        # Percentile range (hidden by default)
        self.percentile_widget = QWidget()
        percentile_layout = QHBoxLayout(self.percentile_widget)
        percentile_layout.setContentsMargins(0, 0, 0, 0)
        percentile_layout.addWidget(QLabel("Range:"))
        self.percentile_lower_spin = QDoubleSpinBox()
        self.percentile_lower_spin.setRange(0.0, 100.0)
        self.percentile_lower_spin.setValue(25.0)
        self.percentile_lower_spin.setSuffix("%")
        self.percentile_lower_spin.valueChanged.connect(self.parameters_changed.emit)
        percentile_layout.addWidget(self.percentile_lower_spin)
        percentile_layout.addWidget(QLabel("to"))
        self.percentile_upper_spin = QDoubleSpinBox()
        self.percentile_upper_spin.setRange(0.0, 100.0)
        self.percentile_upper_spin.setValue(75.0)
        self.percentile_upper_spin.setSuffix("%")
        self.percentile_upper_spin.valueChanged.connect(self.parameters_changed.emit)
        percentile_layout.addWidget(self.percentile_upper_spin)
        percentile_layout.addStretch()
        self.percentile_widget.setVisible(False)
        stats_layout.addWidget(self.percentile_widget)

        self.statistics_hint = QLabel(STATISTICS_HINTS['theta'])
        self.statistics_hint.setWordWrap(True)
        self.statistics_hint.setStyleSheet("color: gray; font-style: italic;")
        stats_layout.addWidget(self.statistics_hint)

        layout.addWidget(stats_group)

        # === PATTERN COMPARISON ===
        comparison_group = QGroupBox("Pattern Comparison")
        comparison_layout = QVBoxLayout(comparison_group)

        # Enable comparison checkbox
        self.enable_comparison = QCheckBox("Enable Multi-Pattern Plot")
        self.enable_comparison.setChecked(True)
        self.enable_comparison.setToolTip("Plot comparison patterns on the same axes")
        self.enable_comparison.toggled.connect(self.parameters_changed.emit)
        comparison_layout.addWidget(self.enable_comparison)

        # Status label showing compatibility
        self.comparison_status = QLabel("No patterns in comparison set")
        self.comparison_status.setStyleSheet("color: gray; font-style: italic;")
        comparison_layout.addWidget(self.comparison_status)

        # Pattern arithmetic: a new pattern from two loaded ones
        self.combine_btn = QPushButton("Combine Patterns…")
        self.combine_btn.setToolTip("Derive a new pattern: A / B (gain and phase difference), "
                                    "|A / B|, A − B or A + B")
        self.combine_btn.clicked.connect(self.combine_patterns)
        comparison_layout.addWidget(self.combine_btn)

        layout.addWidget(comparison_group)

        # Add stretch
        layout.addStretch()

        # Set scroll widget
        scroll_area.setWidget(scroll_widget)

        # Main layout
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(5, 5, 5, 5)
        main_layout.addWidget(scroll_area)

        # Size policy
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self._update_visibility()

    def _populate_formats(self, x_axis, select=None):
        """Fill the Format combo with the views drawn against ``x_axis``."""
        self.plot_format_combo.blockSignals(True)
        try:
            self.plot_format_combo.clear()
            for view in views_for_axis(x_axis):
                self.plot_format_combo.addItem(view.name, view.key)
            index = self.plot_format_combo.findData(select or self._last_format[x_axis])
            self.plot_format_combo.setCurrentIndex(max(index, 0))
        finally:
            self.plot_format_combo.blockSignals(False)

    def _update_visibility(self):
        """Show the selections and options that the current view uses."""
        from ..plot_layouts import COVERAGE_METRICS, FEED_METRICS

        view = get_view(self.get_plot_format())
        against_frequency = view.x_axis == 'frequency'
        self.freq_group.setVisible(not against_frequency)
        self.theta_group.setVisible(against_frequency)
        # The coverage distribution's directions come from the region
        self.phi_group.setVisible(view.x_axis != 'gain')
        self.sweep_row.setVisible(view.layout == 'sweep')
        self.map_row.setVisible(view.layout == '2d_polar')
        metric = self.get_sweep_metric() if view.layout == 'sweep' else None
        self.analysis_settings.show_parts(
            feed=metric in FEED_METRICS,
            region=(metric in COVERAGE_METRICS or view.layout == 'ccdf'
                    or (view.layout == '2d_polar' and self.show_region_check.isChecked())),
            threshold=metric == 'coverage_fraction')
        self.stats_group.setEnabled(view.statistics)
        self.statistics_hint.setText(STATISTICS_HINTS.get(view.layout,
                                                          STATISTICS_HINTS[view.x_axis]))

    def connect_signals(self):
        """Connect to data model signals."""
        self.data_model.pattern_loaded.connect(self.on_pattern_loaded)
        # Processing can change the theta/phi grids (a coordinate-format change
        # moves phi from 0-180 to 0-360), so the selection lists must refresh
        # on pattern_modified too or they offer angles that no longer exist.
        self.data_model.pattern_modified.connect(self.on_pattern_modified)

    def on_pattern_modified(self, pattern):
        """
        Refresh the selection lists after processing changed the grids.

        The previous frequency and phi selections are re-applied by nearest
        value, so a coordinate-format change keeps the user looking at roughly
        the same cuts instead of resetting to the default.
        """
        if pattern is None:
            return
        previous_freqs = self.get_selected_frequencies()
        previous_phi = self.get_selected_phi_angles()
        previous_theta = self.get_selected_theta_angles()

        # Repopulate without announcing it: on_pattern_loaded resets the lists
        # to their first row, and anything listening would replot that single
        # cut before the previous selection is restored below. The restore
        # itself is silent, so the one emit at the end is what redraws.
        self.on_pattern_loaded(pattern, _announce=False)

        self._reselect_nearest(self.frequency_list, pattern.frequencies, previous_freqs)
        try:
            phi_angles = pattern.phi_angles
        except Exception:
            phi_angles = None
        if phi_angles is not None:
            self._reselect_nearest(self.phi_list, phi_angles, previous_phi)
        self._reselect_nearest(self.theta_list, self._theta_values, previous_theta)

        self.parameters_changed.emit()

    @staticmethod
    def _reselect_nearest(list_widget, available, previous_values):
        """Select the rows of `available` nearest to each previously chosen value."""
        import numpy as np

        if list_widget is None or previous_values is None or len(previous_values) == 0:
            return
        available = np.asarray(available, dtype=float)
        if available.size == 0:
            return
        wanted = {int(np.argmin(np.abs(available - float(v)))) for v in previous_values}
        list_widget.blockSignals(True)
        try:
            for row in range(list_widget.count()):
                item = list_widget.item(row)
                if item is not None:
                    item.setSelected(row in wanted)
        finally:
            list_widget.blockSignals(False)

    def on_pattern_loaded(self, pattern, _announce=True):
        """
        Handle pattern loaded event.

        ``_announce`` is False when the caller will restore a selection and
        emit ``parameters_changed`` itself; see ``on_pattern_modified``.
        """
        if pattern is None:
            self.current_pattern = None
            self.frequency_list.clear()
            self.phi_list.clear()
            self.theta_list.clear()
            self._theta_values = np.array([])
            return

        # Block signals during update to prevent index mismatch errors
        self.frequency_list.blockSignals(True)
        self.phi_list.blockSignals(True)
        self.theta_list.blockSignals(True)

        self.current_pattern = pattern

        # Update frequency list
        self.frequency_list.clear()
        for freq in pattern.frequencies:
            self.frequency_list.addItem(f"{freq/1e6:.2f} MHz")
        self.frequency_list.setCurrentRow(0)

        # Update phi list
        self.phi_list.clear()
        for phi in pattern.phi_angles:
            self.phi_list.addItem(f"{phi:.1f}")
        self.phi_list.setCurrentRow(0)

        # Update theta list (the first cut's grid when cuts differ), with
        # boresight selected: the usual first look against frequency
        self._theta_values = self._pattern_theta(pattern)
        self.theta_list.clear()
        for theta in self._theta_values:
            self.theta_list.addItem(f"{theta:.1f}")
        self._select_boresight_row()

        # Re-enable signals and emit change
        self.frequency_list.blockSignals(False)
        self.phi_list.blockSignals(False)
        self.theta_list.blockSignals(False)
        if _announce:
            self.parameters_changed.emit()

    def get_current_parameters(self):
        """Get current view parameters as a dictionary."""
        params = {
            'selected_frequencies': self.get_selected_frequencies(),
            'selected_phi': self.get_selected_phi_angles(),
            'selected_theta': self.get_selected_theta_angles(),
            'plot_type': self.get_plot_format(),
            'component': self.get_component(),
            'value_type': self.get_value_type(),
            'show_cross_pol': self.get_show_cross_pol(),
            'unwrap_phase': self.unwrap_phase.isChecked(),
            'statistics_enabled': self.get_statistics_enabled(),
            'show_range': self.get_show_range(),
            'statistic_type': self.get_statistic_type(),
            'percentile_range': self.get_percentile_range(),
            'enable_comparison': self.enable_comparison.isChecked(),
            'sweep_metric': self.get_sweep_metric(),
            **self.analysis_settings.values(),
            'map_projection': self.projection_combo.currentData() or 'polar',
            'contours': self.contours_check.isChecked(),
            'contour_levels': self.get_contour_levels(),
            'show_region': self.show_region_check.isChecked(),
        }
        return params

    def update_comparison_status(self, num_patterns: int, compatibility: dict):
        """
        Update comparison status display.

        Args:
            num_patterns: Number of patterns in comparison set
            compatibility: Dict from data_model.get_comparison_compatibility()
        """
        if num_patterns == 0:
            self.comparison_status.setText("No patterns in comparison set")
            self.comparison_status.setStyleSheet("color: gray; font-style: italic;")
        elif compatibility.get('compatible', False):
            self.comparison_status.setText(f"{num_patterns} compatible pattern(s)")
            self.comparison_status.setStyleSheet("color: green; font-style: normal;")
        else:
            common_freq = len(compatibility.get('common_frequencies', []))
            common_phi = len(compatibility.get('common_phi', []))
            self.comparison_status.setText(
                f"{num_patterns} pattern(s) ({common_freq} common freq, {common_phi} common phi)"
            )
            self.comparison_status.setStyleSheet("color: orange; font-style: normal;")

    def select_all_frequencies(self):
        """Select all frequencies."""
        self.frequency_list.selectAll()

    def clear_all_frequencies(self):
        """Clear frequency selection."""
        self.frequency_list.clearSelection()

    @staticmethod
    def _pattern_theta(pattern):
        try:
            if pattern.has_uniform_theta:
                return np.asarray(pattern.theta_angles, dtype=float)
            return np.asarray(pattern.get_theta_for_phi(0), dtype=float)
        except Exception:
            return np.array([])

    def _select_boresight_row(self):
        if self.theta_list.count() == 0 or self._theta_values.size == 0:
            return
        self.theta_list.clearSelection()
        self.theta_list.setCurrentRow(int(np.argmin(np.abs(self._theta_values))))

    def select_boresight_theta(self):
        """Select only the theta nearest boresight."""
        self.theta_list.blockSignals(True)
        try:
            self._select_boresight_row()
        finally:
            self.theta_list.blockSignals(False)
        self.parameters_changed.emit()

    def clear_all_theta(self):
        """Clear theta selection (boresight is then used)."""
        self.theta_list.clearSelection()

    def select_all_phi(self):
        """Select all phi angles."""
        self.phi_list.selectAll()

    def clear_all_phi(self):
        """Clear phi selection."""
        self.phi_list.clearSelection()

    def combine_patterns(self, default_a=None, default_b=None):
        """Open the arithmetic dialog and add the derived pattern."""
        from PyQt6.QtWidgets import QMessageBox
        from ..dialogs.arithmetic_dialog import ArithmeticDialog

        instances = self.data_model.get_all_instances()
        if len(instances) < 2:
            QMessageBox.information(self, "Combine Patterns", "Load at least two patterns first.")
            return None
        active = self.data_model.get_active_instance()
        dialog = ArithmeticDialog(instances, self,
                                  default_a=default_a or (active.instance_id if active else None),
                                  default_b=default_b)
        if dialog.exec() != ArithmeticDialog.DialogCode.Accepted:
            return None
        op, a_id, b_id, name = dialog.choice()
        try:
            return self.data_model.add_derived_instance(op, a_id, b_id, name)
        except Exception as e:
            QMessageBox.warning(self, "Combine Patterns", str(e))
            return None

    def on_x_axis_changed(self):
        """
        Switch what the plot is drawn against, keeping the layout (amplitude
        + phase stays amplitude + phase) where the new axis offers it.
        """
        x_axis = self.get_x_axis()
        current = get_view(self.plot_format_combo.currentData())
        same_layout = view_for(x_axis, current.layout)
        self._populate_formats(x_axis, same_layout.key if same_layout else None)
        self.on_plot_format_changed()

    def on_plot_format_changed(self):
        """Handle plot format change."""
        key = self.get_plot_format()
        self._last_format[get_view(key).x_axis] = key
        self._update_visibility()
        self.parameters_changed.emit()

    def on_statistic_changed(self, statistic):
        """Handle statistic type change."""
        self.percentile_widget.setVisible(statistic == "percentile")

    # Getter methods
    def get_selected_frequencies(self):
        """Get list of selected frequencies."""
        if self.current_pattern is None:
            return []
        selected_items = self.frequency_list.selectedItems()
        if not selected_items:
            return [self.current_pattern.frequencies[0]]
        indices = [self.frequency_list.row(item) for item in selected_items]
        return [self.current_pattern.frequencies[i] for i in indices]

    def get_selected_theta_angles(self):
        """Theta of the directions plotted against frequency (boresight if none)."""
        if self.current_pattern is None or self._theta_values.size == 0:
            return []
        rows = sorted(self.theta_list.row(item) for item in self.theta_list.selectedItems())
        if not rows:
            return [float(self._theta_values[int(np.argmin(np.abs(self._theta_values)))])]
        return [float(self._theta_values[i]) for i in rows]

    def get_selected_phi_angles(self):
        """Get list of selected phi angles."""
        if self.current_pattern is None:
            return []
        selected_items = self.phi_list.selectedItems()
        if not selected_items:
            return [self.current_pattern.phi_angles[0]]
        indices = [self.phi_list.row(item) for item in selected_items]
        return [self.current_pattern.phi_angles[i] for i in indices]

    def get_x_axis(self):
        """'theta' or 'frequency'."""
        return self.x_axis_combo.currentData() or 'theta'

    def get_plot_format(self):
        """The selected view's key (the plot_type view parameter; see plot_views)."""
        return self.plot_format_combo.currentData() or DEFAULT_VIEW[self.get_x_axis()]

    def set_plot_format(self, key: str):
        """Select a view by key, switching the X-axis to the one it is drawn against."""
        view = get_view(key)
        if view.key != key:
            return
        self.x_axis_combo.blockSignals(True)
        try:
            self.x_axis_combo.setCurrentIndex(self.x_axis_combo.findData(view.x_axis))
        finally:
            self.x_axis_combo.blockSignals(False)
        self._populate_formats(view.x_axis, key)
        self.on_plot_format_changed()

    def get_sweep_metric(self):
        return self.sweep_metric_combo.currentData() or 'peak_gain'

    def on_sweep_metric_changed(self):
        self._update_visibility()
        self.parameters_changed.emit()

    def on_show_region_toggled(self):
        self._update_visibility()
        self.parameters_changed.emit()

    def get_contour_levels(self):
        levels = []
        for token in self.contour_levels_edit.text().replace(';', ',').split(','):
            try:
                levels.append(float(token))
            except ValueError:
                continue
        return levels or [-3.0, -10.0]

    def apply_parameters(self, params: dict):
        """
        Restore the panel from a get_current_parameters() dictionary (a
        session). Selections are re-applied by nearest value; one
        parameters_changed is emitted at the end.
        """
        if not params:
            return
        widgets = [self, self.plot_format_combo, self.x_axis_combo, self.value_type_combo,
                   self.component_combo, self.show_cross_pol, self.unwrap_phase,
                   self.enable_statistics, self.show_range, self.statistic_combo,
                   self.enable_comparison, self.sweep_metric_combo, self.frequency_list,
                   self.phi_list, self.theta_list, self.projection_combo, self.contours_check,
                   self.contour_levels_edit, self.show_region_check]
        for w in widgets:
            w.blockSignals(True)
        try:
            if 'plot_type' in params:
                self.set_plot_format(params['plot_type'])
            if 'value_type' in params:
                text = {'gain': 'Gain', 'phase': 'Phase', 'axial_ratio': 'Axial Ratio',
                        'group_delay': 'Group Delay'}.get(
                    params['value_type'])
                if text:
                    self.value_type_combo.setCurrentText(text)
            if 'component' in params:
                names = {'e_co': 'Co-pol', 'e_cx': 'Cross-pol', 'e_theta': 'E-theta', 'e_phi': 'E-phi'}
                if params['component'] in names:
                    self.component_combo.setCurrentText(names[params['component']])
            if 'show_cross_pol' in params:
                self.show_cross_pol.setChecked(bool(params['show_cross_pol']))
            if 'unwrap_phase' in params:
                self.unwrap_phase.setChecked(bool(params['unwrap_phase']))
            if 'statistics_enabled' in params:
                self.enable_statistics.setChecked(bool(params['statistics_enabled']))
            if 'show_range' in params:
                self.show_range.setChecked(bool(params['show_range']))
            if 'statistic_type' in params:
                self.statistic_combo.setCurrentText(str(params['statistic_type']))
            if 'enable_comparison' in params:
                self.enable_comparison.setChecked(bool(params['enable_comparison']))
            if 'sweep_metric' in params:
                index = self.sweep_metric_combo.findData(params['sweep_metric'])
                if index >= 0:
                    self.sweep_metric_combo.setCurrentIndex(index)
            self.analysis_settings.set_values(params)
            if params.get('map_projection'):
                index = self.projection_combo.findData(params['map_projection'])
                if index >= 0:
                    self.projection_combo.setCurrentIndex(index)
            if 'contours' in params:
                self.contours_check.setChecked(bool(params['contours']))
            if params.get('contour_levels'):
                self.contour_levels_edit.setText(
                    ", ".join(f"{float(v):g}" for v in params['contour_levels']))
            if 'show_region' in params:
                self.show_region_check.setChecked(bool(params['show_region']))
            if self.current_pattern is not None:
                if params.get('selected_frequencies'):
                    self._reselect_nearest(self.frequency_list, self.current_pattern.frequencies,
                                           params['selected_frequencies'])
                if params.get('selected_phi'):
                    self._reselect_nearest(self.phi_list, self.current_pattern.phi_angles,
                                           params['selected_phi'])
                if params.get('selected_theta'):
                    self._reselect_nearest(self.theta_list, self._theta_values,
                                           params['selected_theta'])
        finally:
            for w in widgets:
                w.blockSignals(False)
        self._update_visibility()
        self.parameters_changed.emit()

    def get_value_type(self):
        """Get selected value type."""
        return self.value_type_combo.currentText().lower().replace(" ", "_")

    def get_component(self):
        """Get selected component."""
        component_map = {
            "Co-pol": "e_co",
            "Cross-pol": "e_cx",
            "E-theta": "e_theta",
            "E-phi": "e_phi"
        }
        return component_map[self.component_combo.currentText()]

    def get_show_cross_pol(self):
        """Get show cross-pol state."""
        return self.show_cross_pol.isChecked()

    def get_statistics_enabled(self):
        """Get statistics enabled state."""
        return self.enable_statistics.isChecked()

    def get_show_range(self):
        """Get show range state."""
        return self.show_range.isChecked()

    def get_statistic_type(self):
        """Get selected statistic type."""
        return self.statistic_combo.currentText()

    def get_percentile_range(self):
        """Get percentile range."""
        return (self.percentile_lower_spin.value(), self.percentile_upper_spin.value())
