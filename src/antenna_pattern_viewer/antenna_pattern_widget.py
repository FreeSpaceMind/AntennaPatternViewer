"""
Top-level embeddable antenna pattern widget with dockable interface.
"""
from PyQt6.QtWidgets import (
    QMainWindow, QDockWidget, QStatusBar, QStackedWidget
)
from PyQt6.QtCore import Qt, pyqtSignal, QSettings
from PyQt6.QtGui import QKeySequence, QAction
from pathlib import Path

from antenna_pattern_viewer.data_model import PatternDataModel
from antenna_pattern_viewer.widgets.left_panel_widget import LeftPanelWidget
from antenna_pattern_viewer.widgets.plot_2d_widget import Plot2DWidget
from antenna_pattern_viewer.widgets.plot_3d_widget import Plot3DWidget
from antenna_pattern_viewer.widgets.data_display_widget import DataDisplayWidget
from antenna_pattern_viewer.widgets.plot_nearfield_widget import PlotNearFieldWidget


class ViewDock(QDockWidget):
    """A dock for an extra 2D view; tells the window when it is closed."""
    closed = pyqtSignal(object)

    def closeEvent(self, event):
        super().closeEvent(event)
        self.closed.emit(self)


class AntennaPatternWidget(QMainWindow):
    """
    Embeddable antenna pattern widget with dockable interface.

    This widget provides a complete antenna pattern visualization interface that can be
    used standalone or embedded in larger applications. The left panel uses an icon
    sidebar for navigation between Files, Controls, Analysis, and Export panels.
    """

    # Signals for external communication
    pattern_loaded = pyqtSignal(object)  # Emits FarFieldSpherical when pattern loaded
    status_message = pyqtSignal(str)  # Emits status messages

    SETTINGS_ORG = "AntennaPatternViewer"
    SETTINGS_APP = "MainWindow"

    def __init__(self, parent=None):
        super().__init__(parent)

        # Create shared data model
        self.data_model = PatternDataModel()

        # Setup UI
        self.setWindowTitle("Antenna Pattern Viewer")
        self.resize(1600, 900)

        self.extra_views = []           # (ViewDock, Plot2DWidget) for View > New 2D View
        self.active_view = None
        self.setup_docks()
        self.setup_menus()
        self.setup_status_bar()
        self.connect_signals()
        self.set_active_view(self.plot_2d)
        # Plots use the frequency unit the frequency selector shows (remembered)
        from antenna_pattern_viewer.units import set_frequency_unit
        set_frequency_unit(self.left_panel.view_panel.freq_group.unit())

        # Restore the window geometry and dock arrangement saved on last exit
        self.load_settings()

        # Earlier versions hid the 3D view and saved it hidden; it is a
        # working view now, so it is always offered as a tab.
        self.plot_3d_dock.setVisible(True)
        self.plot_2d_dock.raise_()

    def setup_docks(self):
        """Create and arrange dock widgets with icon sidebar navigation."""

        # Create plot widgets first (needed for export panel)
        self.plot_2d_dock = QDockWidget("2D View", self)
        self.plot_2d_dock.setObjectName("Plot2DDock")
        self.plot_2d = Plot2DWidget(self.data_model)
        self.plot_2d_dock.setWidget(self.plot_2d)

        self.plot_3d_dock = QDockWidget("3D View", self)
        self.plot_3d_dock.setObjectName("Plot3DDock")
        self.plot_3d = Plot3DWidget(self.data_model)
        self.plot_3d_dock.setWidget(self.plot_3d)

        self.plot_nearfield_dock = QDockWidget("Near Field", self)
        self.plot_nearfield_dock.setObjectName("PlotNearFieldDock")
        self.plot_nearfield = PlotNearFieldWidget(self.data_model)
        self.plot_nearfield_dock.setWidget(self.plot_nearfield)

        self.data_dock = QDockWidget("Data Display", self)
        self.data_dock.setObjectName("DataDock")
        self.data_display = DataDisplayWidget(self.data_model)
        self.data_dock.setWidget(self.data_display)

        # Create left panel with icon sidebar navigation
        # Pass plot_widget for export functionality
        self.left_panel_dock = QDockWidget("Controls", self)
        self.left_panel_dock.setObjectName("LeftPanelDock")
        self.left_panel = LeftPanelWidget(
            self.data_model,
            plot_widget=self.plot_2d.plot_widget
        )
        self.left_panel_dock.setWidget(self.left_panel)

        # Build layout: LEFT PANEL | TABBED CENTER

        # Left: Single dock with icon sidebar
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.left_panel_dock)

        # Center: Tabbed plots and data display
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.plot_2d_dock)

        # Tabify the others on top of it
        self.tabifyDockWidget(self.plot_2d_dock, self.plot_3d_dock)
        self.tabifyDockWidget(self.plot_2d_dock, self.data_dock)
        self.tabifyDockWidget(self.plot_2d_dock, self.plot_nearfield_dock)

        # Make 2D plot the active tab
        self.plot_2d_dock.raise_()

        # Size constraints - minimum only, no max (auto-sizing)
        self.left_panel_dock.setMinimumWidth(350)

        # Readout: marker table and cursor/mask text of the active 2D view,
        # under the plots so they keep their full height
        self.readout_stack = QStackedWidget()
        self.readout_dock = QDockWidget("Readout", self)
        self.readout_dock.setObjectName("ReadoutDock")
        self.readout_dock.setWidget(self.readout_stack)
        self.setCorner(Qt.Corner.BottomLeftCorner, Qt.DockWidgetArea.LeftDockWidgetArea)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.readout_dock)
        self.readout_stack.addWidget(self.plot_2d.plot_widget.detach_readouts())
        self.resizeDocks([self.readout_dock], [150], Qt.Orientation.Vertical)

    def setup_menus(self):
        """Create the File, View and Help menus."""
        menubar = self.menuBar()

        # Help menu
        file_menu = menubar.addMenu("&File")
        save_session_action = QAction("&Save Session…", self)
        save_session_action.setShortcut("Ctrl+Shift+S")
        save_session_action.setStatusTip("Save the loaded files, processing, view, styles and masks")
        save_session_action.triggered.connect(self.save_session)
        file_menu.addAction(save_session_action)
        load_session_action = QAction("&Open Session…", self)
        load_session_action.setShortcut("Ctrl+Shift+O")
        load_session_action.setStatusTip("Replace the workspace with a saved session")
        load_session_action.triggered.connect(self.load_session)
        file_menu.addAction(load_session_action)

        self.setup_view_menu(menubar)

        help_menu = menubar.addMenu("&Help")

        doc_action = QAction("&Documentation", self)
        doc_action.setShortcut(QKeySequence("F1"))
        doc_action.setStatusTip("Open documentation")
        doc_action.triggered.connect(self.show_help)
        help_menu.addAction(doc_action)

        context_help_action = QAction("&Context Help", self)
        context_help_action.setShortcut(QKeySequence("Shift+F1"))
        context_help_action.setStatusTip("Show help for current panel")
        context_help_action.triggered.connect(self.show_context_help)
        help_menu.addAction(context_help_action)

    def setup_view_menu(self, menubar):
        """View menu: 2D views, frequency stepping, format shortcuts, layout."""
        view_menu = menubar.addMenu("&View")

        def action(text, shortcut, slot, tip=""):
            act = QAction(text, self)
            if shortcut:
                act.setShortcut(QKeySequence(shortcut))
            if tip:
                act.setStatusTip(tip)
            act.triggered.connect(slot)
            view_menu.addAction(act)
            return act

        self.new_view_action = action("&New 2D View", "Ctrl+Shift+N", lambda: self.add_2d_view(),
                                      "Open another 2D view beside the first, with its own format")
        view_menu.addSeparator()
        view_panel = self.left_panel.view_panel
        action("&Next Frequency", "Alt+Right", lambda: view_panel.step_frequency(1))
        action("&Previous Frequency", "Alt+Left", lambda: view_panel.step_frequency(-1))
        action("Play / Pause &Frequencies", "Alt+P", view_panel.toggle_frequency_play)
        action("Cycle &X-Axis", "Ctrl+Shift+X", view_panel.cycle_x_axis)

        formats = view_menu.addMenu("&Format")
        self.format_actions = []
        for i in range(9):
            act = QAction(f"Format {i + 1}", self)
            act.setShortcut(QKeySequence(f"Ctrl+{i + 1}"))
            act.triggered.connect(lambda _c=False, k=i: view_panel.select_format_index(k))
            formats.addAction(act)
            self.format_actions.append(act)
        formats.aboutToShow.connect(self._name_format_actions)
        self._name_format_actions()

        view_menu.addSeparator()
        view_menu.addAction(self.readout_dock.toggleViewAction())
        labels = QAction("Sidebar &Labels", self)
        labels.setCheckable(True)
        labels.setChecked(self.left_panel.icon_sidebar.labels_visible)
        labels.toggled.connect(self.left_panel.icon_sidebar.set_labels_visible)
        view_menu.addAction(labels)
        action("&Reset Layout", "", self.reset_to_default_layout,
               "Put the docks back where they start")

    def _name_format_actions(self):
        """Label Ctrl+1 … Ctrl+9 with the formats of the current X-axis."""
        combo = self.left_panel.view_panel.plot_format_combo
        for i, act in enumerate(self.format_actions):
            if i < combo.count():
                act.setText(combo.itemText(i))
                act.setVisible(True)
            else:
                act.setVisible(False)

    # ------------------------------------------------------------ 2D views
    def all_2d_views(self):
        return [self.plot_2d] + [view for _dock, view in self.extra_views]

    def add_2d_view(self, params=None):
        """Open a 2D view beside the others, starting from the active view's settings."""
        n = len(self.extra_views) + 2
        source = self.active_view or self.plot_2d
        view = Plot2DWidget(self.data_model, primary=False, title=f"2D View {n}",
                            params=params if params is not None else source.params())
        dock = ViewDock(f"2D View {n}", self)
        dock.setObjectName(f"Plot2DDock{n}")
        dock.setWidget(view)
        dock.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        # Beside the tabbed plots, not in their tab group (splitDockWidget
        # on a tabbed dock pulls it out of its tabs)
        if self.extra_views:
            self.splitDockWidget(self.extra_views[-1][0], dock, Qt.Orientation.Horizontal)
        else:
            self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock,
                               Qt.Orientation.Horizontal)
        self.plot_2d_dock.raise_()
        self.extra_views.append((dock, view))
        self.readout_stack.addWidget(view.plot_widget.detach_readouts())
        view.activated.connect(self.set_active_view)
        view.plot_widget.error_occurred.connect(self.show_plot_error)
        dock.closed.connect(self._on_view_closed)
        self.set_active_view(view)
        return view

    def _on_view_closed(self, dock):
        for entry in list(self.extra_views):
            if entry[0] is dock:
                self.extra_views.remove(entry)
                view = entry[1]
                self.readout_stack.removeWidget(view.plot_widget.readouts)
                view.plot_widget.readouts.deleteLater()
                if self.active_view is view:
                    self.active_view = None
                    self.set_active_view(self.plot_2d)
                else:
                    self._mark_active_view()

    def set_active_view(self, view):
        """Make the View panel edit ``view`` and show its readouts."""
        if view is None:
            view = self.plot_2d
        changed = view is not self.active_view
        self.active_view = view
        self.left_panel.set_active_view(view)
        self.readout_stack.setCurrentWidget(view.plot_widget.readouts)
        self._mark_active_view()
        if changed and len(self.all_2d_views()) > 1:
            self.status_message.emit(f"The View panel now edits {view.title}")

    def _mark_active_view(self):
        several = len(self.all_2d_views()) > 1
        for view in self.all_2d_views():
            view.set_active_indicator(view is self.active_view, several)

    def on_frequency_unit_changed(self, unit):
        """Draw every plot in the frequency unit the selector now shows."""
        from antenna_pattern_viewer.units import set_frequency_unit
        set_frequency_unit(unit)
        for view in self.all_2d_views():
            view.plot_widget.frequency_unit_changed()
        self.plot_3d._redraw_if_visible()       # its title names the frequency
        self.status_message.emit(f"Frequencies are shown in {unit}")

    def show_plot_error(self, text):
        self.status_bar.showMessage(text, 10000)

    def setup_status_bar(self):
        """Create status bar."""
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("Ready")

    def connect_signals(self):
        """Connect internal signals."""
        # Relay pattern loaded signal
        self.data_model.pattern_loaded.connect(self.on_pattern_loaded)
        self.data_model.pattern_loaded.connect(self.pattern_loaded.emit)

        # Status messages
        self.status_message.connect(self.status_bar.showMessage)
        self.plot_2d.plot_widget.error_occurred.connect(self.show_plot_error)
        self.plot_2d.activated.connect(self.set_active_view)
        self.left_panel.view_panel.freq_group.unit_changed.connect(self.on_frequency_unit_changed)

        # Connect near field calculation signal to plot widget
        self.left_panel.nearfield_calculated.connect(self.on_nearfield_calculated)

        # Export completed status
        self.left_panel.export_completed.connect(
            lambda path: self.status_message.emit(f"Exported: {Path(path).name}")
        )

    def reset_layout(self):
        """Reset dock layout to default."""
        # Extra 2D views go; the first view stays
        for dock, _view in list(self.extra_views):
            dock.close()

        # Remove all docks
        self.removeDockWidget(self.left_panel_dock)
        self.removeDockWidget(self.readout_dock)
        self.removeDockWidget(self.plot_2d_dock)
        self.removeDockWidget(self.plot_3d_dock)
        self.removeDockWidget(self.data_dock)
        self.removeDockWidget(self.plot_nearfield_dock)

        # Re-add in default configuration
        self.addDockWidget(Qt.DockWidgetArea.LeftDockWidgetArea, self.left_panel_dock)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.readout_dock)
        self.readout_dock.setVisible(True)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, self.plot_2d_dock)
        self.tabifyDockWidget(self.plot_2d_dock, self.plot_3d_dock)
        self.tabifyDockWidget(self.plot_2d_dock, self.data_dock)
        self.tabifyDockWidget(self.plot_2d_dock, self.plot_nearfield_dock)

        # Make 2D plot active tab
        self.plot_2d_dock.raise_()

        # Show/hide docks
        self.left_panel_dock.setVisible(True)
        self.plot_2d_dock.setVisible(True)
        self.plot_3d_dock.setVisible(True)
        self.data_dock.setVisible(True)
        self.plot_nearfield_dock.setVisible(True)

        self.status_message.emit("Layout reset to default")

    def on_pattern_loaded(self, pattern):
        """Handle pattern loaded event."""
        if pattern is not None:
            n_freq = len(pattern.frequencies)
            # Handle both uniform and non-uniform theta patterns
            if pattern.has_uniform_theta:
                n_theta = len(pattern.theta_angles)
                theta_info = f"{n_theta}"
            else:
                n_theta = pattern.theta_grid.shape[0]
                theta_info = f"{n_theta} (per-phi)"
            n_phi = len(pattern.phi_angles)
            pol = pattern.polarization

            msg = f"Pattern loaded: {n_freq} freq, {theta_info}x{n_phi} points, {pol} pol"
            self.status_message.emit(msg)

    def on_nearfield_calculated(self, near_field_data):
        """Handle near field calculation completion."""
        self.plot_nearfield.plot_near_field(near_field_data)
        self.plot_nearfield_dock.raise_()

    def save_settings(self):
        """Save window geometry and dock states."""
        settings = QSettings(self.SETTINGS_ORG, self.SETTINGS_APP)
        settings.setValue("geometry", self.saveGeometry())
        settings.setValue("windowState", self.saveState())

    def load_settings(self):
        """Load window geometry and dock states."""
        settings = QSettings(self.SETTINGS_ORG, self.SETTINGS_APP)
        geometry = settings.value("geometry")
        if geometry:
            self.restoreGeometry(geometry)
        window_state = settings.value("windowState")
        if window_state:
            self.restoreState(window_state)

    def closeEvent(self, event):
        """Handle window close event."""
        self.save_settings()
        self._stop_background_workers()
        event.accept()

    def _stop_background_workers(self):
        """
        Wait for background threads before the window goes away.

        A running QThread whose owner is destroyed aborts the process with
        "QThread: Destroyed while thread is still running".
        """
        analysis = getattr(self.left_panel, 'analysis_panel', None)
        worker = getattr(analysis, 'swe_worker', None)
        if worker is not None and worker.isRunning():
            worker.wait(5000)

        file_panel = getattr(self.left_panel, 'file_manager', None)
        for loader in list(getattr(file_panel, '_load_workers', [])):
            loader.cancel()
            loader.wait(5000)

    def reset_to_default_layout(self):
        """
        Clear the saved window state and restore the default dock layout.

        Calling setup_docks() a second time would build a second set of plot
        widgets, each connected to the same data model, so the rearrangement is
        delegated to reset_layout(), which moves the existing docks.
        """
        settings = QSettings(self.SETTINGS_ORG, self.SETTINGS_APP)
        settings.remove("geometry")
        settings.remove("windowState")
        self.reset_layout()

    # Session files
    def save_session(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        from antenna_pattern_viewer.session import SESSION_SUFFIX, collect_session, write_session

        path, _ = QFileDialog.getSaveFileName(
            self, "Save Session", f"session{SESSION_SUFFIX}",
            f"Antenna Pattern Viewer session (*{SESSION_SUFFIX});;All files (*)")
        if not path:
            return
        try:
            written = write_session(path, collect_session(self))
        except (OSError, TypeError, ValueError) as e:
            QMessageBox.critical(self, "Save Failed", f"Could not save the session:\n{e}")
            return
        self.statusBar().showMessage(f"Session saved to {written}", 5000)

    def load_session(self):
        from PyQt6.QtWidgets import QFileDialog, QMessageBox
        from antenna_pattern_viewer.session import SESSION_SUFFIX, read_session, restore_session

        path, _ = QFileDialog.getOpenFileName(
            self, "Open Session", "",
            f"Antenna Pattern Viewer session (*{SESSION_SUFFIX});;All files (*)")
        if not path:
            return
        try:
            data = read_session(path)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Open Failed", f"Could not read the session:\n{e}")
            return

        def done(missing):
            if missing:
                QMessageBox.warning(self, "Files Missing",
                                    "These files from the session were not found and were "
                                    "skipped:\n" + "\n".join(missing))
            self.statusBar().showMessage(f"Session restored from {path}", 5000)

        try:
            restore_session(self, data, on_done=done)
        except Exception as e:
            QMessageBox.critical(self, "Open Failed", f"Could not restore the session:\n{e}")

    # Help methods
    def show_help(self):
        """Show the help documentation dialog."""
        from antenna_pattern_viewer.help import HelpDialog
        dialog = HelpDialog(self)
        dialog.exec()

    def show_context_help(self):
        """Show context-sensitive help for the current panel."""
        from antenna_pattern_viewer.help import HelpDialog
        panel_index = self.left_panel.panel_stack.currentIndex()
        HelpDialog.show_context_help(self, panel_index)

    # Convenience methods to access panels
    def show_files_panel(self):
        """Show the Files panel in the left sidebar."""
        self.left_panel.show_files_panel()

    def show_view_panel(self):
        """Show the View panel in the left sidebar."""
        self.left_panel.show_view_panel()

    def show_processing_panel(self):
        """Show the Processing panel in the left sidebar."""
        self.left_panel.show_processing_panel()

    def show_analysis_panel(self):
        """Show the Analysis panel in the left sidebar."""
        self.left_panel.show_analysis_panel()

    def show_export_panel(self):
        """Show the Export panel in the left sidebar."""
        self.left_panel.show_export_panel()
