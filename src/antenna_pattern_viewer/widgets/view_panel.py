"""
View panel - Controls for visualizing pattern data.

Standalone panel for the icon sidebar navigation. From the top:

- **Plot**: what is drawn (X-axis, Format, Value, Component), whether the
  traces or a statistic of them is shown, and the format's own options
  (metric, map projection).
- **Metric Settings**: the reflector half-angle, coverage region and gain
  threshold, shown only when the current view uses them.
- **Selections**: Frequency, Theta and Phi selectors (ValueSelector), each
  shown only when the view uses it. Against theta the traces are the
  selected frequencies x phi cuts; against frequency the selected theta x
  phi directions; the coverage distribution uses frequencies only.
- **Pattern Comparison**: the comparison switch, a status line that knows
  what the current format needs, and pattern arithmetic.

Groups that do not apply to the current view are hidden rather than greyed.
"""
import numpy as np
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QGroupBox, QLineEdit, QButtonGroup, QRadioButton,
    QComboBox, QCheckBox, QLabel, QPushButton, QDoubleSpinBox,
    QScrollArea, QSizePolicy
)
from PyQt6.QtCore import pyqtSignal, Qt

from ..plot_views import (DEFAULT_VIEW, X_AXES, get_view, view_for, views_for_axis)
from .value_selector import ValueSelector

STATISTICS_HINTS = {
    'gain': "The coverage distribution is itself a statistic over the region.",
    'theta': "Across the selected φ cuts, at the first selected frequency.",
    'theta_frequency': "Across the selected frequencies, in the first selected φ cut.",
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
        # The format last used on each axis, restored when switching back
        self._last_format = dict(DEFAULT_VIEW)
        self.setup_ui()
        self.connect_signals()

    def setup_ui(self):
        """Setup the view panel UI."""
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll_widget = QWidget()
        layout = QVBoxLayout(scroll_widget)
        layout.setSpacing(10)

        # === PLOT: what is drawn ===
        plot_group = QGroupBox("Plot")
        self.plot_group = plot_group
        plot_layout = QVBoxLayout(plot_group)

        row0 = QHBoxLayout()
        row0.addWidget(QLabel("X-axis:"))
        self.x_axis_combo = QComboBox()
        for key, name in X_AXES.items():
            self.x_axis_combo.addItem(name, key)
        self.x_axis_combo.setToolTip("Theta: pattern cuts at the selected frequencies.\n"
                                     "Frequency: the response in the selected θ, φ directions, "
                                     "and metrics against frequency.\n"
                                     "Gain level: the coverage distribution of a region.\n"
                                     "Ctrl+Shift+X cycles through them.")
        self.x_axis_combo.currentIndexChanged.connect(self.on_x_axis_changed)
        row0.addWidget(self.x_axis_combo)
        row0.addWidget(QLabel("Format:"))
        self.plot_format_combo = QComboBox()
        self.plot_format_combo.setToolTip("Ctrl+1 … Ctrl+9 choose the formats in this list")
        self._populate_formats('theta')
        self.plot_format_combo.currentIndexChanged.connect(self.on_plot_format_changed)
        row0.addWidget(self.plot_format_combo, 1)
        plot_layout.addLayout(row0)

        row1 = QHBoxLayout()
        row1.addWidget(QLabel("Value:"))
        self.value_type_combo = QComboBox()
        self.value_type_combo.addItems(["Gain", "Phase", "Axial Ratio", "Group Delay"])
        self.value_type_combo.setItemData(3, "−dφ/dω from the phase across all frequencies, in ns. "
                                             "Needs two or more frequencies",
                                          Qt.ItemDataRole.ToolTipRole)
        self.value_type_combo.currentTextChanged.connect(self.parameters_changed.emit)
        row1.addWidget(self.value_type_combo)
        row1.addWidget(QLabel("Component:"))
        self.component_combo = QComboBox()
        self.component_combo.addItems(["Co-pol", "Cross-pol", "E-theta", "E-phi"])
        self.component_combo.currentTextChanged.connect(self.parameters_changed.emit)
        row1.addWidget(self.component_combo)
        row1.addStretch()
        plot_layout.addLayout(row1)

        row3 = QHBoxLayout()
        self.show_cross_pol = QCheckBox("Show Cross-Pol")
        self.show_cross_pol.toggled.connect(self.parameters_changed.emit)
        row3.addWidget(self.show_cross_pol)
        self.unwrap_phase = QCheckBox("Unwrap Phase")
        self.unwrap_phase.toggled.connect(self.parameters_changed.emit)
        row3.addWidget(self.unwrap_phase)
        row3.addStretch()
        plot_layout.addLayout(row3)

        # Traces or a statistic of them: a display mode, shown for the
        # formats that have statistics
        self.stats_group = QWidget()
        stats_layout = QVBoxLayout(self.stats_group)
        stats_layout.setContentsMargins(0, 0, 0, 0)
        mode_row = QHBoxLayout()
        mode_row.addWidget(QLabel("Show:"))
        self.traces_radio = QRadioButton("Traces")
        self.enable_statistics = QRadioButton("Statistic")
        self.enable_statistics.setToolTip("Replace the traces with a statistic across them")
        self.display_mode = QButtonGroup(self)
        self.display_mode.addButton(self.traces_radio)
        self.display_mode.addButton(self.enable_statistics)
        self.traces_radio.setChecked(True)
        self.enable_statistics.toggled.connect(self.on_display_mode_changed)
        mode_row.addWidget(self.traces_radio)
        mode_row.addWidget(self.enable_statistics)
        mode_row.addStretch()
        stats_layout.addLayout(mode_row)

        self.statistic_box = QWidget()
        box = QVBoxLayout(self.statistic_box)
        box.setContentsMargins(16, 0, 0, 0)
        stat_row = QHBoxLayout()
        stat_row.addWidget(QLabel("Statistic:"))
        self.statistic_combo = QComboBox()
        self.statistic_combo.addItems(["mean", "median", "rms", "percentile", "std"])
        self.statistic_combo.currentTextChanged.connect(self.parameters_changed.emit)
        self.statistic_combo.currentTextChanged.connect(self.on_statistic_changed)
        stat_row.addWidget(self.statistic_combo)
        self.show_range = QCheckBox("Min/Max range")
        self.show_range.setChecked(True)
        self.show_range.toggled.connect(self.parameters_changed.emit)
        stat_row.addWidget(self.show_range)
        stat_row.addStretch()
        box.addLayout(stat_row)
        # Against theta the statistic can be taken across cuts or frequencies
        self.statistic_over_row = QWidget()
        over_row = QHBoxLayout(self.statistic_over_row)
        over_row.setContentsMargins(0, 0, 0, 0)
        over_row.addWidget(QLabel("Across:"))
        self.statistic_over_combo = QComboBox()
        self.statistic_over_combo.addItem("φ cuts", 'phi')
        self.statistic_over_combo.addItem("Frequencies", 'frequency')
        self.statistic_over_combo.setToolTip(
            "φ cuts: across the selected cuts, at the first selected frequency.\n"
            "Frequencies: across the selected frequencies, in the first selected cut.")
        self.statistic_over_combo.currentIndexChanged.connect(self.on_statistic_over_changed)
        over_row.addWidget(self.statistic_over_combo)
        over_row.addStretch()
        box.addWidget(self.statistic_over_row)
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
        box.addWidget(self.percentile_widget)
        self.statistics_hint = QLabel(STATISTICS_HINTS['theta'])
        self.statistics_hint.setWordWrap(True)
        self.statistics_hint.setStyleSheet("color: gray; font-style: italic;")
        box.addWidget(self.statistics_hint)
        stats_layout.addWidget(self.statistic_box)
        plot_layout.addWidget(self.stats_group)

        # Metrics format: a category (what the analysis is for, with a note
        # saying so) and a metric within it
        from ..plot_layouts import METRIC_CATEGORIES
        self.sweep_row = QWidget()
        sweep = QVBoxLayout(self.sweep_row)
        sweep.setContentsMargins(0, 0, 0, 0)
        cat_row = QHBoxLayout()
        cat_row.addWidget(QLabel("Category:"))
        self.metric_category_combo = QComboBox()
        for key, (title, purpose, _metrics) in METRIC_CATEGORIES.items():
            self.metric_category_combo.addItem(title, key)
            self.metric_category_combo.setItemData(self.metric_category_combo.count() - 1,
                                                   purpose, Qt.ItemDataRole.ToolTipRole)
        self.metric_category_combo.currentIndexChanged.connect(self.on_metric_category_changed)
        cat_row.addWidget(self.metric_category_combo, 1)
        sweep.addLayout(cat_row)
        metric_row = QHBoxLayout()
        metric_row.addWidget(QLabel("Metric:"))
        self.sweep_metric_combo = QComboBox()
        self.sweep_metric_combo.currentIndexChanged.connect(self.on_sweep_metric_changed)
        metric_row.addWidget(self.sweep_metric_combo, 1)
        sweep.addLayout(metric_row)
        self.metric_purpose = QLabel("")
        self.metric_purpose.setWordWrap(True)
        self.metric_purpose.setStyleSheet("color: #555; font-style: italic;")
        sweep.addWidget(self.metric_purpose)
        self._fill_metrics('beam_shape')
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
        self.show_region_check.setToolTip("Outline the coverage region (Metric Settings)")
        self.show_region_check.toggled.connect(self.on_show_region_toggled)
        contour_row.addWidget(self.show_region_check)
        contour_row.addStretch()
        map_layout.addLayout(contour_row)
        self.map_row.setVisible(False)
        plot_layout.addWidget(self.map_row)
        layout.addWidget(plot_group)

        # === METRIC SETTINGS (shown when the view uses them) ===
        from .analysis_settings import AnalysisSettings
        self.analysis_settings = AnalysisSettings()
        self.analysis_settings.changed.connect(self.parameters_changed.emit)
        layout.addWidget(self.analysis_settings)

        # === SELECTIONS ===
        self.freq_group = ValueSelector("Frequencies", 'frequency')
        self.theta_group = ValueSelector("Theta Angles", 'theta')
        self.theta_group.setToolTip("Each selected θ is plotted in each selected φ cut")
        self.phi_group = ValueSelector("Phi Cuts", 'phi')
        for selector in (self.freq_group, self.theta_group, self.phi_group):
            selector.selection_changed.connect(self.parameters_changed.emit)
            layout.addWidget(selector)
        # The lists themselves, under the names the rest of the viewer uses
        self.frequency_list = self.freq_group.list
        self.theta_list = self.theta_group.list
        self.phi_list = self.phi_group.list

        # === PATTERN COMPARISON ===
        comparison_group = QGroupBox("Pattern Comparison")
        self.comparison_group = comparison_group
        comparison_layout = QVBoxLayout(comparison_group)
        self.enable_comparison = QCheckBox("Overlay comparison patterns")
        self.enable_comparison.setChecked(True)
        self.enable_comparison.setToolTip("Draw the patterns ticked in the pattern list on the "
                                          "same axes as the active pattern")
        self.enable_comparison.toggled.connect(self.parameters_changed.emit)
        comparison_layout.addWidget(self.enable_comparison)
        self.comparison_status = QLabel("No patterns in comparison set")
        self.comparison_status.setWordWrap(True)
        self.comparison_status.setStyleSheet("color: gray; font-style: italic;")
        comparison_layout.addWidget(self.comparison_status)
        self.combine_btn = QPushButton("Combine Patterns…")
        self.combine_btn.setToolTip("Derive a new pattern: A / B (gain and phase difference), "
                                    "|A / B|, A − B or A + B")
        self.combine_btn.clicked.connect(self.combine_patterns)
        comparison_layout.addWidget(self.combine_btn)
        layout.addWidget(comparison_group)
        layout.addStretch()

        scroll_area.setWidget(scroll_widget)
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(5, 5, 5, 5)
        main_layout.addWidget(scroll_area)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

        self._comparison_state = (0, {})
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

    @property
    def _theta_values(self):
        return self.theta_group.values()

    def _update_visibility(self):
        """Show the selections and options that the current view uses; hide the rest."""
        from ..plot_layouts import COVERAGE_METRICS, FEED_METRICS

        view = get_view(self.get_plot_format())
        against_frequency = view.x_axis == 'frequency'
        uses_cut_metric = view.layout == 'sweep' and self.get_sweep_metric() not in (
            COVERAGE_METRICS + FEED_METRICS) and self.get_sweep_metric() in self._cut_metrics()
        self.freq_group.setVisible(not against_frequency)
        self.theta_group.setVisible(against_frequency and view.layout != 'sweep')
        # The coverage distribution's directions come from the region, and
        # whole-pattern metrics use the whole sphere
        self.phi_group.setVisible(view.x_axis != 'gain' and view.layout != '2d_polar'
                                  and (view.layout != 'sweep' or uses_cut_metric))
        self.show_cross_pol.setVisible(view.layout not in ('2d_polar', 'sweep', 'ccdf'))
        self.unwrap_phase.setVisible(view.layout not in ('sweep', 'ccdf'))
        self.value_type_combo.setEnabled(view.layout not in ('sweep', 'ccdf'))
        self.sweep_row.setVisible(view.layout == 'sweep')
        self.map_row.setVisible(view.layout == '2d_polar')
        metric = self.get_sweep_metric() if view.layout == 'sweep' else None
        self.analysis_settings.show_parts(
            feed=metric in FEED_METRICS,
            region=(metric in COVERAGE_METRICS or view.layout == 'ccdf'
                    or (view.layout == '2d_polar' and self.show_region_check.isChecked())),
            threshold=metric == 'coverage_fraction',
            diameter=metric == 'reflector_aperture_efficiency',
            target=metric == 'pointing_error',
            contour=metric == 'xpd_contour',
            cone=metric == 'main_beam_efficiency')
        self.stats_group.setVisible(view.statistics)
        self.stats_group.setEnabled(view.statistics)
        self.statistic_box.setVisible(self.enable_statistics.isChecked())
        across_choice = view.x_axis == 'theta' and view.layout == 'cut'
        self.statistic_over_row.setVisible(across_choice)
        hint_key = view.layout if view.layout in STATISTICS_HINTS else view.x_axis
        if across_choice and self.get_statistic_over() == 'frequency':
            hint_key = 'theta_frequency'
        self.statistics_hint.setText(STATISTICS_HINTS[hint_key])
        self._render_comparison_status()

    def get_statistic_over(self) -> str:
        """What a statistic against theta is taken across: 'phi' or 'frequency'."""
        return self.statistic_over_combo.currentData() or 'phi'

    def on_statistic_over_changed(self):
        self._update_visibility()
        self.parameters_changed.emit()

    @staticmethod
    def _cut_metrics():
        from ..plot_layouts import SWEEP_METRICS
        return tuple(SWEEP_METRICS)

    def on_display_mode_changed(self, _checked=None):
        self.statistic_box.setVisible(self.enable_statistics.isChecked())
        self.parameters_changed.emit()

    def set_statistics_enabled(self, enabled: bool):
        (self.enable_statistics if enabled else self.traces_radio).setChecked(True)
        self.statistic_box.setVisible(bool(enabled))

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

        self.freq_group.select_nearest(previous_freqs)
        self.phi_group.select_nearest(previous_phi)
        self.theta_group.select_nearest(previous_theta)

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
            for selector in (self.freq_group, self.phi_group, self.theta_group):
                selector.set_values([])
            return

        self.current_pattern = pattern
        self.freq_group.set_values(pattern.frequencies, select_rows=[0])
        self.phi_group.set_values(pattern.phi_angles, select_rows=[0])
        # Theta: the first cut's grid when cuts differ, with boresight
        # selected, the usual first look against frequency
        theta = self._pattern_theta(pattern)
        self.theta_group.set_values(theta, select_rows=[int(np.argmin(np.abs(theta)))]
                                    if theta.size else [])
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
            'statistic_over': self.get_statistic_over(),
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
        Record the comparison set's size and compatibility and show what it
        means for the current format.

        Args:
            num_patterns: Number of patterns in comparison set
            compatibility: Dict from data_model.get_comparison_compatibility()
        """
        self._comparison_state = (int(num_patterns), dict(compatibility or {}))
        self._render_comparison_status()

    def _render_comparison_status(self):
        num, compat = getattr(self, '_comparison_state', (0, {}))
        view = get_view(self.get_plot_format())
        gray, green, orange = ("color: gray; font-style: italic;", "color: green;",
                               "color: #c07000;")
        common_freq = len(compat.get('common_frequencies', []))
        common_phi = len(compat.get('common_phi', []))
        if num == 0:
            text, style = "No patterns in comparison set (tick them in the pattern list)", gray
        elif not view.comparison:
            text, style = (f"{num} pattern(s) ticked; the {view.name} format shows the active "
                           "pattern only"), gray
        elif view.x_axis == 'theta':
            if compat.get('compatible', False):
                text, style = f"{num} pattern(s), same frequencies and cuts", green
            else:
                text, style = (f"{num} pattern(s): {common_freq} common frequencies, "
                               f"{common_phi} common φ cuts; each uses its nearest samples"), orange
        elif view.layout == 'ccdf':
            text, style = (f"{num} pattern(s) over the same coverage region, at their nearest "
                           "frequencies"), green
        elif view.layout == 'sweep':
            text, style = f"{num} pattern(s), each over its own frequencies", green
        else:
            text, style = (f"{num} pattern(s), each over its own frequencies"
                           + ("" if compat.get('compatible', False) or common_phi
                              else "; no common φ cuts, nearest are used")), green
        self.comparison_status.setText(text)
        self.comparison_status.setStyleSheet(style)

    def select_all_frequencies(self):
        """Select all frequencies."""
        self.freq_group.select_rows(range(len(self.freq_group.values())))

    def clear_all_frequencies(self):
        """Clear frequency selection."""
        self.freq_group.select_rows([])

    def step_frequency(self, direction: int):
        """Select the next (+1) or previous (-1) single frequency."""
        self.freq_group.step(direction)

    def toggle_frequency_play(self):
        self.freq_group.toggle_play()

    @staticmethod
    def _pattern_theta(pattern):
        try:
            if pattern.has_uniform_theta:
                return np.asarray(pattern.theta_angles, dtype=float)
            return np.asarray(pattern.get_theta_for_phi(0), dtype=float)
        except Exception:
            return np.array([])

    def select_boresight_theta(self):
        """Select only the theta nearest boresight."""
        self.theta_group._quick('boresight')

    def clear_all_theta(self):
        """Clear theta selection (boresight is then used)."""
        self.theta_group.select_rows([])

    def select_all_phi(self):
        """Select all phi angles."""
        self.phi_group.select_rows(range(len(self.phi_group.values())))

    def clear_all_phi(self):
        """Clear phi selection."""
        self.phi_group.select_rows([])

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
        if hasattr(self, 'statistic_box'):
            self.statistic_box.setVisible(self.enable_statistics.isChecked())

    # Getter methods
    def get_selected_frequencies(self):
        """Selected frequencies in Hz (the first when none is selected)."""
        if self.current_pattern is None:
            return []
        chosen = self.freq_group.selected_values()
        return chosen or [float(self.current_pattern.frequencies[0])]

    def get_selected_theta_angles(self):
        """Theta of the directions plotted against frequency (boresight if none)."""
        values = self.theta_group.values()
        if self.current_pattern is None or values.size == 0:
            return []
        return self.theta_group.selected_values() or [float(values[int(np.argmin(np.abs(values)))])]

    def get_selected_phi_angles(self):
        """Selected phi cuts (the first when none is selected)."""
        if self.current_pattern is None:
            return []
        chosen = self.phi_group.selected_values()
        return chosen or [float(self.current_pattern.phi_angles[0])]

    def get_x_axis(self):
        """'theta', 'frequency' or 'gain'."""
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

    def select_format_index(self, index: int):
        """Choose the index-th format of the current X-axis (Ctrl+1 … Ctrl+9)."""
        if 0 <= index < self.plot_format_combo.count():
            self.plot_format_combo.setCurrentIndex(index)

    def cycle_x_axis(self):
        """Move to the next X-axis (Ctrl+Shift+X)."""
        count = self.x_axis_combo.count()
        self.x_axis_combo.setCurrentIndex((self.x_axis_combo.currentIndex() + 1) % count)

    def get_sweep_metric(self):
        return self.sweep_metric_combo.currentData() or 'peak_gain'

    def _fill_metrics(self, category: str, select: str = None):
        """List the category's metrics and show what the category is for."""
        from ..plot_layouts import METRIC_CATEGORIES

        _title, purpose, metrics = METRIC_CATEGORIES[category]
        self.sweep_metric_combo.blockSignals(True)
        try:
            self.sweep_metric_combo.clear()
            for key, label in metrics.items():
                self.sweep_metric_combo.addItem(label, key)
            self.sweep_metric_combo.setCurrentIndex(
                max(self.sweep_metric_combo.findData(select), 0) if select else 0)
        finally:
            self.sweep_metric_combo.blockSignals(False)
        self.metric_purpose.setText(purpose)

    def set_sweep_metric(self, metric: str):
        """Choose a metric by key, switching to its category."""
        from ..plot_layouts import ALL_METRICS, metric_category

        if metric not in ALL_METRICS:
            return
        category = metric_category(metric)
        self.metric_category_combo.blockSignals(True)
        self.metric_category_combo.setCurrentIndex(self.metric_category_combo.findData(category))
        self.metric_category_combo.blockSignals(False)
        self._fill_metrics(category, metric)
        self.on_sweep_metric_changed()

    def on_metric_category_changed(self, _index=None):
        self._fill_metrics(self.metric_category_combo.currentData())
        self.on_sweep_metric_changed()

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
                   self.enable_statistics, self.traces_radio, self.show_range,
                   self.statistic_combo, self.statistic_over_combo, self.enable_comparison,
                   self.sweep_metric_combo, self.metric_category_combo,
                   self.freq_group, self.phi_group, self.theta_group, self.projection_combo,
                   self.contours_check, self.contour_levels_edit, self.show_region_check]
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
                self.set_statistics_enabled(bool(params['statistics_enabled']))
            if 'show_range' in params:
                self.show_range.setChecked(bool(params['show_range']))
            if 'statistic_type' in params:
                self.statistic_combo.setCurrentText(str(params['statistic_type']))
            over = params.get('statistic_over')
            if over not in ('phi', 'frequency') and 'selected_frequencies' in params:
                # A session from before the choice existed: the rule it was drawn with
                many_freq = len(params.get('selected_frequencies') or []) > 1
                many_phi = len(params.get('selected_phi') or []) > 1
                over = 'frequency' if (many_freq and not many_phi) else 'phi'
            if over in ('phi', 'frequency'):
                self.statistic_over_combo.setCurrentIndex(self.statistic_over_combo.findData(over))
            if 'enable_comparison' in params:
                self.enable_comparison.setChecked(bool(params['enable_comparison']))
            if 'sweep_metric' in params:
                self.set_sweep_metric(params['sweep_metric'])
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
                    self.freq_group.select_nearest(params['selected_frequencies'])
                if params.get('selected_phi'):
                    self.phi_group.select_nearest(params['selected_phi'])
                if params.get('selected_theta'):
                    self.theta_group.select_nearest(params['selected_theta'])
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
