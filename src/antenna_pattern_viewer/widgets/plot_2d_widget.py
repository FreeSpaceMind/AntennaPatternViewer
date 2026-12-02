"""
2D plot widget for antenna patterns.
"""
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QFileDialog, QMessageBox
from PyQt6.QtCore import pyqtSignal

from antenna_pattern_viewer.widgets.plot_widget import PlotWidget
from antenna_pattern_viewer.plot_views import get_view

# View parameters handed to the plot as analysis and map options
OPTION_KEYS = ('reflector_half_angle', 'coverage_region', 'coverage_threshold',
               'map_projection', 'contours', 'contour_levels', 'show_region')

import logging

logger = logging.getLogger(__name__)

class Plot2DWidget(QWidget):
    """Widget for 2D pattern visualization."""
    
    # Signals
    plot_updated = pyqtSignal()
    
    def __init__(self, data_model, parent=None):
        super().__init__(parent)
        self.data_model = data_model
        self.setup_ui()
        self.connect_signals()
    
    def _active_pattern_key(self):
        """
        A stable identity for the pattern on screen.

        Processing replaces the model's pattern object on every step, so the
        saved axis limits must be keyed to the loaded instance instead; see
        PlotWidget.update_plot.
        """
        try:
            instance = self.data_model.get_active_instance()
            if instance is not None:
                return instance.instance_id
            # No instance registered (a pattern set directly). The unprocessed
            # source object is still stable across processing steps.
            original = getattr(self.data_model, 'original_pattern', None)
            return id(original) if original is not None else None
        except Exception:
            return None

    def _active_pattern_name(self):
        try:
            instance = self.data_model.get_active_instance()
            return instance.display_name if instance is not None else 'Pattern'
        except Exception:
            return 'Pattern'

    def setup_ui(self):
        """Setup 2D plot UI."""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        
        # Reuse existing PlotWidget
        self.plot_widget = PlotWidget()
        layout.addWidget(self.plot_widget)
    
    def connect_signals(self):
        """Connect to data model signals."""
        self.data_model.pattern_loaded.connect(self.on_pattern_changed)
        self.data_model.pattern_modified.connect(self.on_pattern_changed)
        self.data_model.view_parameters_changed.connect(self.on_view_params_changed)
        self.data_model.comparison_set_changed.connect(self.on_comparison_changed)

    def on_comparison_changed(self, comparison_ids):
        """Update plot when comparison set changes."""
        if self.plot_widget.current_pattern is not None:
            self.update_plot_from_model()
    
    def on_pattern_changed(self, pattern):
        """Update plot when pattern changes."""
        self.plot_widget.current_pattern = pattern
        
        if pattern is None:
            self.plot_widget.clear_plot()
            self.plot_updated.emit()
            return
        
        # Trigger plot update with current view parameters
        self.update_plot_from_model()
    
    def on_view_params_changed(self, params):
        """Update plot when view parameters change."""
        if self.plot_widget.current_pattern is None:
            return
        
        # Trigger plot update
        self.update_plot_from_model()
    
    def update_plot_from_model(self):
        """Update the plot using current pattern and view parameters."""
        pattern = self.data_model.pattern
        if pattern is None:
            return

        # Get view parameters from model
        params = self.data_model.get_all_view_params()

        # Extract parameters
        frequencies = params.get('selected_frequencies', [])
        phi_angles = params.get('selected_phi', [])

        # If no selection, use defaults
        if not frequencies:
            frequencies = [pattern.frequencies[0]] if len(pattern.frequencies) > 0 else []
        if not phi_angles:
            phi_angles = [0]  # Default phi cut
        # Directions for the frequency-axis views; boresight by default
        theta_angles = list(params.get('selected_theta') or []) or [0.0]

        plot_type = params.get('plot_type', '1d_cut')
        component = params.get('component', 'e_co')
        value_type = params.get('value_type', 'gain')
        show_cross_pol = params.get('show_cross_pol', False)
        unwrap_phase = params.get('unwrap_phase', True)
        statistics_enabled = params.get('statistics_enabled', False)
        show_range = params.get('show_range', True)
        statistic_type = params.get('statistic_type', 'mean')
        percentile_range = params.get('percentile_range', (25, 75))

        # Check for comparison patterns (only for 1D cuts, not statistics mode)
        comparison_instances = self.data_model.get_comparison_instances()
        enable_comparison = params.get('enable_comparison', True)

        options = {key: params.get(key) for key in OPTION_KEYS}
        view = get_view(plot_type)
        if (comparison_instances and enable_comparison and
                view.comparison and not statistics_enabled):
            # Use multi-pattern comparison plotting
            self._plot_comparison(
                pattern, comparison_instances, frequencies, phi_angles,
                value_type, show_cross_pol, unwrap_phase,
                plot_format=view.key, theta_angles=theta_angles, component=component,
                sweep_metric=params.get('sweep_metric', 'peak_gain'), options=options
            )
        else:
            # Single pattern plotting (existing behavior)
            try:
                self.plot_widget.update_plot(
                    pattern=pattern,
                    frequencies=frequencies,
                    phi_angles=phi_angles,
                    theta_angles=theta_angles,
                    value_type=value_type,
                    show_cross_pol=show_cross_pol,
                    unwrap_phase=unwrap_phase,
                    plot_format=plot_type,
                    component=component,
                    statistics_enabled=statistics_enabled,
                    show_range=show_range,
                    statistic_type=statistic_type,
                    percentile_range=percentile_range,
                    pattern_key=self._active_pattern_key(),
                    sweep_metric=params.get('sweep_metric', 'peak_gain'),
                    pattern_name=self._active_pattern_name(),
                    options=options,
                )
                self.plot_updated.emit()
            except Exception as e:
                logger.exception("Failed to update plot: %s", e)

    def _plot_comparison(self, active_pattern, comparison_instances, frequencies,
                         phi_angles, value_type, show_cross_pol, unwrap_phase,
                         plot_format='1d_cut', theta_angles=None, component='e_co',
                         sweep_metric='peak_gain', options=None):
        """Plot active pattern and comparison patterns together."""
        # Build pattern list: active first, then comparison
        patterns = [active_pattern]
        active_instance = self.data_model.get_active_instance()
        labels = [active_instance.display_name if active_instance else "Active"]

        for inst in comparison_instances:
            # Use each instance's processed pattern, so a comparison curve
            # matches what that pattern looks like when it is active.
            patterns.append(self.data_model.get_instance_pattern(inst))
            labels.append(inst.display_name)

        try:
            self.plot_widget.update_comparison_plot(
                patterns=patterns,
                labels=labels,
                frequencies=frequencies,
                phi_angles=phi_angles,
                value_type=value_type,
                show_cross_pol=show_cross_pol,
                unwrap_phase=unwrap_phase,
                plot_format=plot_format,
                theta_angles=theta_angles,
                component=component,
                sweep_metric=sweep_metric,
                options=options,
            )
            self.plot_updated.emit()
        except Exception as e:
            logger.exception("Failed to update comparison plot: %s", e)
    
    def export_plot(self):
        """Export current plot to image file."""
        if self.plot_widget.current_pattern is None:
            QMessageBox.warning(
                self,
                "No Plot",
                "No pattern loaded to export"
            )
            return
        
        from ..dialogs.export_figure_dialog import ExportFigureDialog, save_figure

        dialog = ExportFigureDialog(self.plot_widget.figure, self)
        if dialog.exec() != ExportFigureDialog.DialogCode.Accepted:
            return
        options = dialog.options()
        try:
            save_figure(self.plot_widget.figure, options)
            self.plot_widget.canvas.draw_idle()
            logger.info("Exported figure to %s", options['path'])
        except Exception as e:
            logger.exception("Figure export failed")
            QMessageBox.critical(self, "Export Error", f"Failed to export plot:\n{e}")