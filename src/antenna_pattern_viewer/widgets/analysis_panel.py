"""
Analysis panel widget for SWE and near field calculations.

This is a standalone panel (not a tab) that provides analysis capabilities
including Spherical Wave Expansion and Near Field evaluation.
"""
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QGroupBox,
    QComboBox, QPushButton, QDoubleSpinBox, QCheckBox,
    QScrollArea, QSpinBox, QTextEdit, QSizePolicy,
    QLineEdit, QTableWidget, QTableWidgetItem, QHeaderView, QFileDialog, QListWidget,
    QListWidgetItem
)
from PyQt6.QtCore import pyqtSignal, Qt
from PyQt6.QtGui import QColor

from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg as FigureCanvas
from matplotlib.figure import Figure
import numpy as np
import logging

logger = logging.getLogger(__name__)


class AnalysisPanel(QWidget):
    """
    Standalone panel for analysis operations.

    Contains:
    - Spherical Wave Expansion (SWE) calculation
    - Near Field evaluation from SWE coefficients
    - Feed cross-polarization metrics over an illumination cone

    This panel was extracted from the AnalysisTab to be a standalone
    panel in the new icon sidebar navigation.
    """

    # Signals
    nearfield_calculated = pyqtSignal(dict)  # Emits near field data
    # theta_e (deg), n_max, requirements dict or None
    compute_crosspol_signal = pyqtSignal(float, int, object)

    CROSSPOL_COLUMNS = [
        ("f (GHz)", None),
        ("In band", "in_band"),
        ("Edge taper", "edge_taper_db"),
        ("XPD_int", "xpd_int_db"),
        ("n=0 level", "n0_level_db"),
        ("Worst point XPD", "xpd_worst_db"),
        ("Peak xpol", "xpol_peak_db"),
    ]

    def __init__(self, data_model, parent=None):
        super().__init__(parent)
        self.data_model = data_model
        self.current_pattern = None
        self.swe_calculated = False
        self.nearfield_data = None
        self.swe_worker = None
        self.crosspol_report = None

        self.setup_ui()
        self.connect_signals()

    def setup_ui(self):
        """Setup the analysis panel UI."""
        # Create scroll area
        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        # Create scrollable widget
        scroll_widget = QWidget()
        layout = QVBoxLayout(scroll_widget)
        layout.setSpacing(10)

        # === SPHERICAL WAVE EXPANSION ===
        swe_group = QGroupBox("Spherical Wave Expansion")
        swe_layout = QVBoxLayout(swe_group)

        swe_layout.addWidget(QLabel("Calculate spherical mode coefficients:"))

        # Frequency selection for SWE
        swe_layout.addWidget(QLabel("Frequencies:"))
        self.swe_freq_list = QListWidget()
        self.swe_freq_list.setMaximumHeight(110)
        swe_layout.addWidget(self.swe_freq_list)

        swe_freq_buttons = QHBoxLayout()
        self.swe_select_all_btn = QPushButton("Select All")
        self.swe_clear_all_btn = QPushButton("Clear All")
        self.swe_select_all_btn.clicked.connect(
            lambda: self._set_all_swe_frequencies(Qt.CheckState.Checked))
        self.swe_clear_all_btn.clicked.connect(
            lambda: self._set_all_swe_frequencies(Qt.CheckState.Unchecked))
        swe_freq_buttons.addWidget(self.swe_select_all_btn)
        swe_freq_buttons.addWidget(self.swe_clear_all_btn)
        swe_freq_buttons.addStretch()
        swe_layout.addLayout(swe_freq_buttons)

        # Radius of the minimum sphere enclosing the antenna sources.  SWE uses
        # this physical size to determine the maximum useful mode order.
        radius_row = QHBoxLayout()
        radius_row.addWidget(QLabel("Source radius r:"))
        self.swe_radius_spin = QDoubleSpinBox()
        self.swe_radius_spin.setRange(0.0001, 1000.0)
        self.swe_radius_spin.setValue(0.05)
        self.swe_radius_spin.setSuffix(" m")
        self.swe_radius_spin.setDecimals(4)
        self.swe_radius_spin.setToolTip(
            "Radius of the minimum sphere enclosing the antenna sources. "
            "Used to compute the physical maximum SWE mode order."
        )
        radius_row.addWidget(self.swe_radius_spin)
        radius_row.addStretch()
        swe_layout.addLayout(radius_row)

        # NMAX controls
        nmax_row = QHBoxLayout()
        nmax_row.addWidget(QLabel("NMAX:"))
        self.nmax_auto_check = QCheckBox("Auto")
        self.nmax_auto_check.setChecked(True)
        self.nmax_auto_check.toggled.connect(
            lambda checked: self.nmax_spin.setEnabled(not checked))
        nmax_row.addWidget(self.nmax_auto_check)
        self.nmax_spin = QSpinBox()
        self.nmax_spin.setRange(1, 500)
        self.nmax_spin.setValue(100)
        self.nmax_spin.setEnabled(False)
        self.nmax_spin.setToolTip("Maximum polar mode index (degree)")
        nmax_row.addWidget(self.nmax_spin)
        nmax_row.addStretch()
        swe_layout.addLayout(nmax_row)

        # MMAX controls
        mmax_row = QHBoxLayout()
        mmax_row.addWidget(QLabel("MMAX:"))
        self.mmax_auto_check = QCheckBox("Auto")
        self.mmax_auto_check.setChecked(True)
        self.mmax_auto_check.toggled.connect(
            lambda checked: self.mmax_spin.setEnabled(not checked))
        mmax_row.addWidget(self.mmax_auto_check)
        self.mmax_spin = QSpinBox()
        self.mmax_spin.setRange(0, 500)
        self.mmax_spin.setValue(50)
        self.mmax_spin.setEnabled(False)
        self.mmax_spin.setToolTip("Maximum azimuthal mode index (order)")
        mmax_row.addWidget(self.mmax_spin)
        mmax_row.addStretch()
        swe_layout.addLayout(mmax_row)

        # Calculate button
        self.calculate_swe_btn = QPushButton("Calculate SWE Coefficients")
        self.calculate_swe_btn.clicked.connect(self.on_calculate_swe)
        swe_layout.addWidget(self.calculate_swe_btn)

        # Results display
        self.swe_results = QTextEdit()
        self.swe_results.setReadOnly(True)
        self.swe_results.setMaximumHeight(150)
        self.swe_results.setPlaceholderText("SWE results will appear here...")
        swe_layout.addWidget(self.swe_results)

        # Power per mode plot
        self.power_figure = Figure(figsize=(4, 3), dpi=100)
        self.power_canvas = FigureCanvas(self.power_figure)
        self.power_canvas.setMinimumHeight(280)
        self.power_canvas.setVisible(False)
        swe_layout.addWidget(self.power_canvas)

        layout.addWidget(swe_group)

        # === NEAR FIELD EVALUATION ===
        nf_group = QGroupBox("Near Field Evaluation")
        nf_layout = QVBoxLayout(nf_group)

        nf_layout.addWidget(QLabel("Evaluate near field from SWE coefficients:"))

        # Surface type selection
        surface_row = QHBoxLayout()
        surface_row.addWidget(QLabel("Surface Type:"))
        self.nf_surface_combo = QComboBox()
        self.nf_surface_combo.addItems(["Spherical Surface", "Planar Surface"])
        self.nf_surface_combo.currentTextChanged.connect(self.on_surface_type_changed)
        surface_row.addWidget(self.nf_surface_combo)
        surface_row.addStretch()
        nf_layout.addLayout(surface_row)

        # Spherical surface controls
        self.sphere_controls_widget = QWidget()
        sphere_layout = QVBoxLayout(self.sphere_controls_widget)
        sphere_layout.setContentsMargins(0, 0, 0, 0)

        radius_row = QHBoxLayout()
        radius_row.addWidget(QLabel("Radius:"))
        self.nf_sphere_radius_spin = QDoubleSpinBox()
        self.nf_sphere_radius_spin.setRange(0.001, 10.0)
        self.nf_sphere_radius_spin.setValue(0.05)
        self.nf_sphere_radius_spin.setSuffix(" m")
        self.nf_sphere_radius_spin.setDecimals(4)
        radius_row.addWidget(self.nf_sphere_radius_spin)
        radius_row.addStretch()
        sphere_layout.addLayout(radius_row)

        theta_pts_row = QHBoxLayout()
        theta_pts_row.addWidget(QLabel("Theta Points:"))
        self.nf_theta_points_spin = QSpinBox()
        self.nf_theta_points_spin.setRange(10, 361)
        self.nf_theta_points_spin.setValue(91)
        theta_pts_row.addWidget(self.nf_theta_points_spin)
        theta_pts_row.addStretch()
        sphere_layout.addLayout(theta_pts_row)

        phi_pts_row = QHBoxLayout()
        phi_pts_row.addWidget(QLabel("Phi Points:"))
        self.nf_phi_points_spin = QSpinBox()
        self.nf_phi_points_spin.setRange(10, 361)
        self.nf_phi_points_spin.setValue(91)
        phi_pts_row.addWidget(self.nf_phi_points_spin)
        phi_pts_row.addStretch()
        sphere_layout.addLayout(phi_pts_row)

        nf_layout.addWidget(self.sphere_controls_widget)

        # Planar surface controls
        self.plane_controls_widget = QWidget()
        plane_layout = QVBoxLayout(self.plane_controls_widget)
        plane_layout.setContentsMargins(0, 0, 0, 0)

        x_extent_row = QHBoxLayout()
        x_extent_row.addWidget(QLabel("X Extent:"))
        self.nf_x_extent_spin = QDoubleSpinBox()
        self.nf_x_extent_spin.setRange(0.01, 10.0)
        self.nf_x_extent_spin.setValue(0.5)
        self.nf_x_extent_spin.setSuffix(" m")
        self.nf_x_extent_spin.setDecimals(3)
        x_extent_row.addWidget(self.nf_x_extent_spin)
        x_extent_row.addStretch()
        plane_layout.addLayout(x_extent_row)

        y_extent_row = QHBoxLayout()
        y_extent_row.addWidget(QLabel("Y Extent:"))
        self.nf_y_extent_spin = QDoubleSpinBox()
        self.nf_y_extent_spin.setRange(0.01, 10.0)
        self.nf_y_extent_spin.setValue(0.5)
        self.nf_y_extent_spin.setSuffix(" m")
        self.nf_y_extent_spin.setDecimals(3)
        y_extent_row.addWidget(self.nf_y_extent_spin)
        y_extent_row.addStretch()
        plane_layout.addLayout(y_extent_row)

        z_dist_row = QHBoxLayout()
        z_dist_row.addWidget(QLabel("Z Distance:"))
        self.nf_z_distance_spin = QDoubleSpinBox()
        self.nf_z_distance_spin.setRange(0.001, 10.0)
        self.nf_z_distance_spin.setValue(0.1)
        self.nf_z_distance_spin.setSuffix(" m")
        self.nf_z_distance_spin.setDecimals(4)
        z_dist_row.addWidget(self.nf_z_distance_spin)
        z_dist_row.addStretch()
        plane_layout.addLayout(z_dist_row)

        x_pts_row = QHBoxLayout()
        x_pts_row.addWidget(QLabel("X Points:"))
        self.nf_x_points_spin = QSpinBox()
        self.nf_x_points_spin.setRange(10, 501)
        self.nf_x_points_spin.setValue(51)
        x_pts_row.addWidget(self.nf_x_points_spin)
        x_pts_row.addStretch()
        plane_layout.addLayout(x_pts_row)

        y_pts_row = QHBoxLayout()
        y_pts_row.addWidget(QLabel("Y Points:"))
        self.nf_y_points_spin = QSpinBox()
        self.nf_y_points_spin.setRange(10, 501)
        self.nf_y_points_spin.setValue(51)
        y_pts_row.addWidget(self.nf_y_points_spin)
        y_pts_row.addStretch()
        plane_layout.addLayout(y_pts_row)

        nf_layout.addWidget(self.plane_controls_widget)

        # Initially hide plane controls
        self.plane_controls_widget.setVisible(False)

        # Calculate button
        self.calculate_nf_btn = QPushButton("Calculate Near Field")
        self.calculate_nf_btn.clicked.connect(self.on_calculate_nearfield)
        self.calculate_nf_btn.setEnabled(False)
        nf_layout.addWidget(self.calculate_nf_btn)

        # Results display
        self.nf_results = QTextEdit()
        self.nf_results.setReadOnly(True)
        self.nf_results.setMaximumHeight(120)
        self.nf_results.setPlaceholderText("Near field results will appear here...")
        nf_layout.addWidget(self.nf_results)

        layout.addWidget(nf_group)

        # === CROSS-POLARIZATION METRICS ===
        xp_group = QGroupBox("Cross-Polarization Metrics")
        xp_layout = QVBoxLayout(xp_group)

        xp_layout.addWidget(QLabel("Feed cross-pol over the illumination cone:"))

        theta_e_row = QHBoxLayout()
        theta_e_row.addWidget(QLabel("Illumination half-angle \u03b8e:"))
        self.xp_theta_e_spin = QDoubleSpinBox()
        self.xp_theta_e_spin.setRange(1.0, 90.0)
        self.xp_theta_e_spin.setValue(35.0)
        self.xp_theta_e_spin.setDecimals(1)
        self.xp_theta_e_spin.setSuffix("\u00b0")
        self.xp_theta_e_spin.setToolTip("Cone half-angle subtended by the reflector at the feed")
        theta_e_row.addWidget(self.xp_theta_e_spin)
        theta_e_row.addStretch()
        xp_layout.addLayout(theta_e_row)

        n_max_row = QHBoxLayout()
        n_max_row.addWidget(QLabel("Max azimuthal order:"))
        self.xp_n_max_spin = QSpinBox()
        self.xp_n_max_spin.setRange(0, 12)
        self.xp_n_max_spin.setValue(6)
        self.xp_n_max_spin.setToolTip("Highest azimuthal order n retained in the cross-pol mode spectrum")
        n_max_row.addWidget(self.xp_n_max_spin)
        n_max_row.addStretch()
        xp_layout.addLayout(n_max_row)

        self.xp_check_req = QCheckBox("Check against requirements")
        self.xp_check_req.setChecked(False)
        self.xp_check_req.toggled.connect(self._on_crosspol_check_toggled)
        xp_layout.addWidget(self.xp_check_req)

        self.xp_req_widget = QWidget()
        req_layout = QVBoxLayout(self.xp_req_widget)
        req_layout.setContentsMargins(20, 0, 0, 0)

        xpd_row = QHBoxLayout()
        xpd_row.addWidget(QLabel("XPD_int \u2265"))
        self.xp_xpd_min_spin = QDoubleSpinBox()
        self.xp_xpd_min_spin.setRange(-50.0, 150.0)
        self.xp_xpd_min_spin.setValue(20.0)
        self.xp_xpd_min_spin.setDecimals(1)
        self.xp_xpd_min_spin.setSuffix(" dB")
        xpd_row.addWidget(self.xp_xpd_min_spin)
        xpd_row.addStretch()
        req_layout.addLayout(xpd_row)

        n0_row = QHBoxLayout()
        n0_row.addWidget(QLabel("n = 0 level \u2265"))
        self.xp_n0_min_spin = QDoubleSpinBox()
        self.xp_n0_min_spin.setRange(-50.0, 150.0)
        self.xp_n0_min_spin.setValue(40.0)
        self.xp_n0_min_spin.setDecimals(1)
        self.xp_n0_min_spin.setSuffix(" dB")
        n0_row.addWidget(self.xp_n0_min_spin)
        n0_row.addStretch()
        req_layout.addLayout(n0_row)

        bands_row = QHBoxLayout()
        bands_row.addWidget(QLabel("Bands (GHz):"))
        self.xp_bands_edit = QLineEdit("8-11, 13-15")
        self.xp_bands_edit.setPlaceholderText("lo-hi, lo-hi (blank = all frequencies)")
        self.xp_bands_edit.setToolTip(
            "Comma-separated lo-hi pairs in GHz. Frequencies outside these bands "
            "are reported but excluded from pass/fail. Blank means all in band.")
        bands_row.addWidget(self.xp_bands_edit)
        req_layout.addLayout(bands_row)

        self.xp_req_widget.setEnabled(False)
        xp_layout.addWidget(self.xp_req_widget)

        self.compute_crosspol_btn = QPushButton("Compute Cross-Pol Metrics")
        self.compute_crosspol_btn.clicked.connect(self.on_compute_crosspol)
        self.compute_crosspol_btn.setEnabled(False)
        xp_layout.addWidget(self.compute_crosspol_btn)

        self.crosspol_table = QTableWidget(0, len(self.CROSSPOL_COLUMNS))
        self.crosspol_table.setHorizontalHeaderLabels([c[0] for c in self.CROSSPOL_COLUMNS])
        self.crosspol_table.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.ResizeToContents)
        self.crosspol_table.verticalHeader().setVisible(False)
        self.crosspol_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.crosspol_table.setMinimumHeight(120)
        self.crosspol_table.setMaximumHeight(260)
        self.crosspol_table.setToolTip("All values in dB. Margins to the requirement are shown in parentheses.")
        xp_layout.addWidget(self.crosspol_table)

        self.crosspol_summary = QLabel("")
        self.crosspol_summary.setWordWrap(True)
        self.crosspol_summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        xp_layout.addWidget(self.crosspol_summary)

        self.export_crosspol_btn = QPushButton("Export CSV")
        self.export_crosspol_btn.clicked.connect(self.on_export_crosspol_csv)
        self.export_crosspol_btn.setEnabled(False)
        xp_layout.addWidget(self.export_crosspol_btn)

        layout.addWidget(xp_group)

        # Add stretch
        layout.addStretch()

        # Set scroll widget
        scroll_area.setWidget(scroll_widget)

        # Main layout
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(5, 5, 5, 5)
        main_layout.addWidget(scroll_area)

        # Set size policy
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def connect_signals(self):
        """Connect to data model signals."""
        self.data_model.pattern_loaded.connect(self.on_pattern_loaded)
        # Follow processing too: SWE and near-field should be computed on the
        # pattern the user is looking at, not the one last read from file.
        self.data_model.pattern_modified.connect(self.on_pattern_loaded)

    def on_pattern_loaded(self, pattern):
        """Handle pattern loaded event."""
        if pattern is None:
            self.current_pattern = None
            self.swe_calculated = False
            self.nearfield_data = None
            self.swe_freq_list.clear()
            self.swe_results.clear()
            self.nf_results.clear()
            self.power_canvas.setVisible(False)
            self.calculate_swe_btn.setEnabled(False)
            self.calculate_nf_btn.setEnabled(False)
            self._clear_crosspol_results()
            self.compute_crosspol_btn.setEnabled(False)
            return

        self.current_pattern = pattern
        self.nearfield_data = None

        # Update the checkable frequency list for SWE (all selected by default)
        self.swe_freq_list.clear()
        for freq in pattern.frequencies:
            item = QListWidgetItem(f"{freq/1e6:.2f} MHz")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            item.setData(Qt.ItemDataRole.UserRole, float(freq))
            self.swe_freq_list.addItem(item)

        # Check if pattern has loaded SWE data
        if hasattr(pattern, 'swe') and pattern.swe:
            self.swe_calculated = True
            self._display_loaded_swe_data()
            self.calculate_nf_btn.setEnabled(True)
            self.calculate_swe_btn.setEnabled(True)
        else:
            self.swe_calculated = False
            self.calculate_swe_btn.setEnabled(True)
            self.calculate_nf_btn.setEnabled(False)
            self.swe_results.clear()

        self.nf_results.clear()
        self._clear_crosspol_results()
        self.compute_crosspol_btn.setEnabled(True)

    def on_surface_type_changed(self, surface_type):
        """Handle surface type change."""
        is_spherical = "Spherical" in surface_type
        self.sphere_controls_widget.setVisible(is_spherical)
        self.plane_controls_widget.setVisible(not is_spherical)

    def on_calculate_swe(self):
        """Handle SWE calculation request."""
        if self.current_pattern is None:
            return

        # Prevent multiple simultaneous calculations
        if self.swe_worker is not None and self.swe_worker.isRunning():
            return

        try:
            from antenna_pattern_viewer.workers.swe_worker import SWEWorker

            # Get frequencies
            frequencies = self.get_swe_frequencies()
            if not frequencies:
                self.swe_results.setText("Select at least one frequency.")
                return

            # Read NMAX/MMAX settings
            radius = self.swe_radius_spin.value()
            nmax = None if self.nmax_auto_check.isChecked() else self.nmax_spin.value()
            mmax = None if self.mmax_auto_check.isChecked() else self.mmax_spin.value()

            # Update button state
            self.calculate_swe_btn.setEnabled(False)
            self.calculate_swe_btn.setText("Calculating...")

            # Create and configure worker thread
            # Hand the worker its own copy: processing can replace the model's
            # pattern while the calculation is running.
            self.swe_worker = SWEWorker(self.current_pattern.copy(), frequencies,
                                        r=radius, nmax=nmax, mmax=mmax)

            # Connect signals
            self.swe_worker.finished.connect(self.on_swe_finished)
            self.swe_worker.error.connect(self.on_swe_error)
            self.swe_worker.progress.connect(self.on_swe_progress)

            # Release the QThread once it is done, so quitting the app does
            # not report "QThread: Destroyed while thread is still running".
            self.swe_worker.finished.connect(self.swe_worker.deleteLater)

            # Start the calculation in background
            self.swe_worker.start()

        except Exception as e:
            self.swe_results.setText(f"Error: {str(e)}")
            self.calculate_swe_btn.setEnabled(True)
            self.calculate_swe_btn.setText("Calculate SWE Coefficients")

    def on_swe_finished(self, swe_obj):
        """Handle successful SWE calculation."""
        # Store SWE data in pattern
        pattern = self.current_pattern
        if not hasattr(pattern, 'swe'):
            pattern.swe = {}
        for frequency in swe_obj.frequencies:
            pattern.swe[float(frequency)] = swe_obj

        # Display results
        self.display_swe_results(swe_obj)

        # Re-enable button
        self.calculate_swe_btn.setEnabled(True)
        self.calculate_swe_btn.setText("Calculate SWE Coefficients")

    def on_swe_error(self, error_msg):
        """Handle SWE calculation error."""
        self.swe_results.setText(f"Error: {error_msg}")
        self.calculate_swe_btn.setEnabled(True)
        self.calculate_swe_btn.setText("Calculate SWE Coefficients")

    def on_swe_progress(self, message):
        """Handle SWE calculation progress updates."""
        self.swe_results.setText(message)

    def on_calculate_nearfield(self):
        """Handle near field calculation request."""
        if self.current_pattern is None or not self.swe_calculated:
            return

        try:
            from swe import cartesian_to_spherical

            surface_type = self.get_nf_surface_type()

            # Get the SWE object from the pattern
            pattern = self.current_pattern

            # Use the frequency the combo selects, not an arbitrary dict key
            freq = self.resolve_swe_frequency(pattern)
            if freq is None:
                self.nf_results.setText("No spherical wave expansion available.")
                return
            swe = pattern.swe[freq]

            if surface_type == "spherical":
                # Get spherical parameters
                params = self.get_nf_sphere_params()

                # Create theta and phi arrays (in degrees)
                theta_deg = np.linspace(0, 180, params['theta_points'])
                phi_deg = np.linspace(0, 360, params['phi_points'])

                # Convert to radians
                theta_rad = np.radians(theta_deg)
                phi_rad = np.radians(phi_deg)

                # Create meshgrid
                THETA, PHI = np.meshgrid(theta_rad, phi_rad, indexing='ij')
                R = np.full_like(THETA, params['radius'])

                # Evaluate near field
                (E_r, E_theta, E_phi), (H_r, H_theta, H_phi) = swe.near_field(
                    R.ravel(), THETA.ravel(), PHI.ravel(), freq
                )

                # Reshape to grid
                shape = THETA.shape
                nf_data = {
                    'E_r': E_r.reshape(shape),
                    'E_theta': E_theta.reshape(shape),
                    'E_phi': E_phi.reshape(shape),
                    'H_r': H_r.reshape(shape),
                    'H_theta': H_theta.reshape(shape),
                    'H_phi': H_phi.reshape(shape),
                    'theta': theta_deg,
                    'phi': phi_deg,
                    'radius': params['radius'],
                    'is_spherical': True,
                    'frequency': freq
                }

            else:  # planar
                # Get planar parameters
                params = self.get_nf_plane_params()

                # Create x and y arrays
                x = np.linspace(-params['x_extent'], params['x_extent'], params['x_points'])
                y = np.linspace(-params['y_extent'], params['y_extent'], params['y_points'])

                # Create meshgrid
                X, Y = np.meshgrid(x, y, indexing='ij')
                Z = np.full_like(X, params['z_distance'])

                # Convert to spherical coordinates
                r, theta, phi = cartesian_to_spherical(X.ravel(), Y.ravel(), Z.ravel())

                # Evaluate near field in spherical coordinates
                (E_r, E_theta, E_phi), (H_r, H_theta, H_phi) = swe.near_field(r, theta, phi, freq)

                # Reshape to grid
                shape = X.shape
                nf_data = {
                    'E_r': E_r.reshape(shape),
                    'E_theta': E_theta.reshape(shape),
                    'E_phi': E_phi.reshape(shape),
                    'H_r': H_r.reshape(shape),
                    'H_theta': H_theta.reshape(shape),
                    'H_phi': H_phi.reshape(shape),
                    'x': x,
                    'y': y,
                    'x_extent': params['x_extent'],
                    'y_extent': params['y_extent'],
                    'z_distance': params['z_distance'],
                    'is_spherical': False,
                    'frequency': freq
                }

            # Store data
            self.nearfield_data = nf_data

            # Display results
            self.display_nearfield_results(nf_data)

            # Emit signal
            self.nearfield_calculated.emit(nf_data)

        except Exception as e:
            import traceback
            error_msg = f"Error: {str(e)}\n{traceback.format_exc()}"
            self.nf_results.setText(error_msg)
            logger.error(f"Near field calculation failed: {e}", exc_info=True)

    def display_swe_results(self, swe):
        """Display SWE calculation results with power-per-mode analysis."""
        self.swe_calculated = True
        self.calculate_nf_btn.setEnabled(True)

        frequencies = list(swe.frequencies)
        freq = frequencies[0]
        result_text = "SWE Coefficients calculated:\n"
        result_text += f"{len(frequencies)} frequenc{'y' if len(frequencies) == 1 else 'ies'}:\n"
        for frequency in frequencies:
            q1 = swe.Q1_coeffs(frequency)
            q2 = swe.Q2_coeffs(frequency)
            total_modes = len(q1) + len(q2)
            total_power = sum(abs(q)**2 for q in q1.values())
            total_power += sum(abs(q)**2 for q in q2.values())
            result_text += (
                f"  {frequency/1e9:.3f} GHz: MMAX={swe.MMAX(frequency)}, "
                f"NMAX={swe.NMAX(frequency)}, {total_modes} coefficients, "
                f"power={total_power:.6e} W\n"
            )

        self.swe_results.setText(result_text)

        # Compute and plot power distributions
        power_per_n, power_per_m = self._compute_power_distributions(swe, freq)
        self._plot_power_distributions(power_per_n, power_per_m)

    def _compute_power_distributions(self, swe, frequency):
        """Compute power aggregated by n and by |m|."""
        q1_dict = swe.Q1_coeffs(frequency)
        q2_dict = swe.Q2_coeffs(frequency)
        all_modes = set(q1_dict.keys()) | set(q2_dict.keys())

        power_per_n = {}
        power_per_m = {}
        for (n, m) in all_modes:
            q1 = q1_dict.get((n, m), 0)
            q2 = q2_dict.get((n, m), 0)
            mode_power = abs(q1)**2 + abs(q2)**2
            power_per_n[n] = power_per_n.get(n, 0) + mode_power
            power_per_m[abs(m)] = power_per_m.get(abs(m), 0) + mode_power

        return power_per_n, power_per_m

    def _plot_power_distributions(self, power_per_n, power_per_m):
        """Plot cumulative power vs n and power per |m|."""
        self.power_figure.clear()

        # Top subplot: Cumulative power vs n
        ax1 = self.power_figure.add_subplot(2, 1, 1)
        n_values = sorted(power_per_n.keys())
        powers_n = np.array([power_per_n[n] for n in n_values])
        total_power = powers_n.sum()
        if total_power > 0:
            cumulative = np.cumsum(powers_n) / total_power * 100.0
        else:
            cumulative = np.zeros_like(powers_n)

        ax1.plot(n_values, cumulative, 'b-', linewidth=1.5)
        ax1.axhline(y=99.9, color='r', linestyle='--', alpha=0.7, label='99.9%')
        ax1.set_xlabel('Mode order n')
        ax1.set_ylabel('Cumulative power (%)')
        ax1.set_title('Power convergence', fontsize=9)
        ax1.legend(fontsize=7)
        ax1.grid(True, alpha=0.3)
        if len(cumulative) > 0:
            ax1.set_ylim([max(0, cumulative[0] - 5), 100.5])

        # Bottom subplot: Power per |m|
        ax2 = self.power_figure.add_subplot(2, 1, 2)
        m_values = sorted(power_per_m.keys())
        powers_m = np.array([power_per_m[m] for m in m_values])
        if total_power > 0:
            powers_m_db = 10 * np.log10(np.maximum(powers_m / total_power, 1e-15))
        else:
            powers_m_db = np.full_like(powers_m, -150.0)

        ax2.bar(m_values, powers_m_db, color='steelblue', alpha=0.8)
        ax2.set_xlabel('Azimuthal index |m|')
        ax2.set_ylabel('Relative power (dB)')
        ax2.set_title('Power per azimuthal mode', fontsize=9)
        ax2.grid(True, alpha=0.3, axis='y')

        self.power_figure.tight_layout()
        self.power_canvas.setVisible(True)
        self.power_canvas.draw()

    def display_nearfield_results(self, nf_data):
        """Display near field calculation results."""
        surface_type = "spherical" if nf_data.get('is_spherical', True) else "planar"
        result_text = f"Near Field Calculated ({surface_type}):\n"
        if nf_data.get('frequency'):
            result_text += f"Frequency: {nf_data['frequency'] / 1e9:.3f} GHz\n"

        if surface_type == "spherical":
            result_text += f"Radius: {nf_data['radius']:.4f} m\n"
            result_text += f"Theta points: {len(nf_data['theta'])}\n"
            result_text += f"Phi points: {len(nf_data['phi'])}\n"
        else:
            result_text += f"X extent: +/-{nf_data['x_extent']:.3f} m\n"
            result_text += f"Y extent: +/-{nf_data['y_extent']:.3f} m\n"
            result_text += f"Z distance: {nf_data['z_distance']:.4f} m\n"
            result_text += f"Grid: {len(nf_data['x'])} x {len(nf_data['y'])} points\n"

        self.nf_results.setText(result_text)

    def _display_loaded_swe_data(self):
        """Display SWE data that was loaded from file."""
        if not hasattr(self.current_pattern, 'swe') or not self.current_pattern.swe:
            return

        num_frequencies = len(self.current_pattern.swe)
        swe_for_plot = None

        if num_frequencies == 1:
            # Single frequency - display detailed info
            freq = list(self.current_pattern.swe.keys())[0]
            swe = self.current_pattern.swe[freq]
            swe_for_plot = swe

            freq = swe.frequencies[0]
            q1 = swe.Q1_coeffs(freq)
            q2 = swe.Q2_coeffs(freq)

            result_text = "SWE Coefficients (loaded from file):\n"
            result_text += f"Frequency: {freq/1e9:.3f} GHz\n"

            # Calculate wavelength
            wavelength = 299792458.0 / freq if freq else 0
            if hasattr(swe, 'radius'):
                result_text += f"Radius: {swe.radius:.4f} m ({swe.radius/wavelength:.2f} lambda)\n"

            result_text += f"Mode indices: MMAX={swe.MMAX(freq)}, NMAX={swe.NMAX(freq)}\n"

            # Calculate total modes
            total_modes = len(q1) + len(q2)
            result_text += f"Total coefficients: {total_modes}\n"

            # Calculate total power if possible
            total_power = sum(abs(q)**2 for q in q1.values())
            total_power += sum(abs(q)**2 for q in q2.values())
            result_text += f"Total power: {total_power:.6e} W\n"

        else:
            # Multiple frequencies - display summary, use first for plot
            swe_for_plot = list(self.current_pattern.swe.values())[0]

            result_text = "SWE Coefficients (loaded from file):\n"
            result_text += f"{num_frequencies} frequencies with SWE data:\n\n"

            for freq, swe in self.current_pattern.swe.items():
                result_text += f"  - {freq/1e9:.3f} GHz: "
                result_text += f"MMAX={swe.MMAX(freq)}, NMAX={swe.NMAX(freq)}"

                if hasattr(swe, 'radius'):
                    wavelength = 299792458.0 / freq
                    result_text += f", R={swe.radius:.4f} m ({swe.radius/wavelength:.2f} lambda)"
                result_text += "\n"

        self.swe_results.setText(result_text)

        # Plot power distributions
        if swe_for_plot is not None:
            plot_freq = swe_for_plot.frequencies[0]
            power_per_n, power_per_m = self._compute_power_distributions(swe_for_plot, plot_freq)
            self._plot_power_distributions(power_per_n, power_per_m)

    # === CROSS-POLARIZATION METRICS ===

    def _on_crosspol_check_toggled(self, checked):
        self.xp_req_widget.setEnabled(checked)

    def _clear_crosspol_results(self):
        self.crosspol_report = None
        self.crosspol_table.setRowCount(0)
        self.crosspol_summary.setText("")
        self.crosspol_summary.setStyleSheet("")
        self.export_crosspol_btn.setEnabled(False)

    @staticmethod
    def parse_bands_ghz(text):
        """
        Parse "lo-hi, lo-hi" in GHz into a list of (lo_hz, hi_hz) tuples.

        Blank text returns None (all frequencies in band).

        Raises:
            ValueError: on a malformed entry
        """
        text = (text or "").strip()
        if not text:
            return None
        bands = []
        for chunk in text.split(","):
            chunk = chunk.strip()
            if not chunk:
                continue
            parts = chunk.split("-")
            if len(parts) != 2:
                raise ValueError(f"Band '{chunk}' must be of the form lo-hi (GHz).")
            try:
                lo, hi = float(parts[0]), float(parts[1])
            except ValueError:
                raise ValueError(f"Band '{chunk}' must be of the form lo-hi (GHz).")
            if hi < lo:
                raise ValueError(f"Band '{chunk}': upper edge is below lower edge.")
            bands.append((lo * 1e9, hi * 1e9))
        return bands or None

    def get_crosspol_requirements(self):
        """Requirement dict for check_requirements, or None when checking is off."""
        if not self.xp_check_req.isChecked():
            return None
        return {
            "xpd_int_min_db": self.xp_xpd_min_spin.value(),
            "n0_min_db": self.xp_n0_min_spin.value(),
            "bands_hz": self.parse_bands_ghz(self.xp_bands_edit.text()),
        }

    def on_compute_crosspol(self):
        """Emit a request to compute cross-pol metrics on the current (processed) pattern."""
        if self.data_model.pattern is None:
            return
        try:
            requirements = self.get_crosspol_requirements()
        except ValueError as e:
            self.show_crosspol_error(str(e))
            return
        self.compute_crosspol_signal.emit(
            float(self.xp_theta_e_spin.value()),
            int(self.xp_n_max_spin.value()),
            requirements)

    def show_crosspol_error(self, msg):
        """Clear the results table and show an error message in the summary label."""
        self.crosspol_report = None
        self.crosspol_table.setRowCount(0)
        self.crosspol_summary.setStyleSheet("color: #c00000;")
        self.crosspol_summary.setText(f"Error: {msg}")
        self.export_crosspol_btn.setEnabled(False)

    def display_crosspol_results(self, report):
        """
        Populate the table and summary from a crosspol_report Dataset
        (optionally passed through check_requirements).
        """
        self.crosspol_report = report
        checked = "in_band" in report

        freqs = report["frequency"].values
        self.crosspol_table.setRowCount(len(freqs))
        pass_color = QColor(200, 240, 200)
        fail_color = QColor(250, 200, 200)
        margin_vars = {"xpd_int_db": ("xpd_int_margin_db", "xpd_int_pass"),
                       "n0_level_db": ("n0_margin_db", "n0_pass")}

        for i, f in enumerate(freqs):
            for col, (_, var) in enumerate(self.CROSSPOL_COLUMNS):
                if var is None:
                    item = QTableWidgetItem(f"{f / 1e9:.3f}")
                elif var == "in_band":
                    if checked:
                        item = QTableWidgetItem("Yes" if bool(report["in_band"].values[i]) else "No")
                    else:
                        item = QTableWidgetItem("\u2014")
                else:
                    value = float(report[var].values[i])
                    text = f"{value:.2f}"
                    if var in margin_vars and margin_vars[var][0] in report:
                        margin_var, pass_var = margin_vars[var]
                        margin = float(report[margin_var].values[i])
                        text += f" ({margin:+.2f})"
                        item = QTableWidgetItem(text)
                        item.setBackground(pass_color if bool(report[pass_var].values[i])
                                           else fail_color)
                    else:
                        item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.crosspol_table.setItem(i, col, item)

        self.crosspol_summary.setStyleSheet("")
        self.crosspol_summary.setText(self._crosspol_summary_text(report))
        self.export_crosspol_btn.setEnabled(True)

    @staticmethod
    def _crosspol_summary_text(report):
        theta_e = report.attrs.get("theta_e_deg")
        pol = report.attrs.get("polarization", "?")
        lines = [f"\u03b8e = {theta_e:g}\u00b0, polarization '{pol}', "
                 f"n_max = {report.attrs.get('n_max', '?')}"]
        if "in_band" in report:
            in_band = report["in_band"].values
            if in_band.any():
                worst_xpd = float(report["xpd_int_db"].values[in_band].min())
                worst_n0 = float(report["n0_level_db"].values[in_band].min())
                lines.append(f"Worst in-band: XPD_int {worst_xpd:.2f} dB, "
                             f"n=0 level {worst_n0:.2f} dB")
            else:
                lines.append("No frequencies are in band.")
            verdict = "PASS" if report.attrs.get("all_pass") else "FAIL"
            lines.append(f"Requirements: {verdict}")
        else:
            worst_xpd = float(report["xpd_int_db"].values.min())
            worst_n0 = float(report["n0_level_db"].values.min())
            lines.append(f"Worst over all frequencies: XPD_int {worst_xpd:.2f} dB, "
                         f"n=0 level {worst_n0:.2f} dB")
        return "\n".join(lines)

    def crosspol_dataframe(self):
        """Flat per-frequency DataFrame of the last report, with one column per azimuthal mode."""
        report = self.crosspol_report
        if report is None:
            return None
        scalars = report.drop_vars("mode_power_rel_db")
        if "n" in scalars.coords:
            scalars = scalars.drop_vars("n")
        df = scalars.to_dataframe()
        modes = report["mode_power_rel_db"]
        for n in modes["n"].values:
            df[f"mode_n{int(n)}_rel_db"] = modes.sel(n=n).values
        df.attrs = {}
        return df

    def on_export_crosspol_csv(self):
        """Write the last report to CSV via a save dialog."""
        df = self.crosspol_dataframe()
        if df is None:
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Cross-Pol Metrics", "crosspol_metrics.csv", "CSV Files (*.csv)")
        if not path:
            return
        try:
            df.to_csv(path)
        except OSError as e:
            self.show_crosspol_error(f"Could not write {path}: {e}")
            logger.error("Cross-pol CSV export failed: %s", e)

    # Getter methods
    def _set_all_swe_frequencies(self, state):
        """Set the checked state of every SWE frequency."""
        for index in range(self.swe_freq_list.count()):
            self.swe_freq_list.item(index).setCheckState(state)

    def get_swe_frequencies(self):
        """Get all frequencies checked for SWE calculation."""
        return [
            float(self.swe_freq_list.item(index).data(Qt.ItemDataRole.UserRole))
            for index in range(self.swe_freq_list.count())
            if self.swe_freq_list.item(index).checkState() == Qt.CheckState.Checked
        ]

    def resolve_swe_frequency(self, pattern):
        """
        The SWE frequency to use, honouring the frequency combo.

        Near-field evaluation and SPH export used to take an arbitrary first
        dictionary key, so selecting a frequency had no effect on either.
        """
        if not getattr(pattern, 'swe', None):
            return None
        available = list(pattern.swe.keys())
        wanted = self.get_swe_frequency()
        if wanted is None:
            return available[0]
        import numpy as np
        return available[int(np.argmin(np.abs(np.asarray(available, float) - float(wanted))))]

    def get_swe_frequency(self):
        """Get the first selected frequency for backwards compatibility."""
        frequencies = self.get_swe_frequencies()
        return frequencies[0] if frequencies else None

    def get_nf_surface_type(self):
        """Get near field surface type."""
        text = self.nf_surface_combo.currentText()
        return "spherical" if "Spherical" in text else "planar"

    def get_nf_sphere_params(self):
        """Get spherical surface parameters."""
        return {
            'radius': self.nf_sphere_radius_spin.value(),
            'theta_points': self.nf_theta_points_spin.value(),
            'phi_points': self.nf_phi_points_spin.value()
        }

    def get_nf_plane_params(self):
        """Get planar surface parameters."""
        return {
            'x_extent': self.nf_x_extent_spin.value(),
            'y_extent': self.nf_y_extent_spin.value(),
            'z_distance': self.nf_z_distance_spin.value(),
            'x_points': self.nf_x_points_spin.value(),
            'y_points': self.nf_y_points_spin.value()
        }
