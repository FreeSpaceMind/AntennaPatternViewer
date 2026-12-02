"""
Metric settings in the View panel, each shown only when the chosen metric
or view uses it:

- reflector half-angle θ₀ (feed illumination metrics),
- reflector diameter D (aperture efficiency of a reflector's pattern),
- target direction (pointing error),
- contour level (worst XPD within the contour),
- main-beam cone: the first null, or a fixed half-angle (main-beam efficiency),
- coverage region and gain threshold (coverage metrics, the coverage
  distribution, the region outline on the 2D map).

Values travel as view parameters: 'reflector_half_angle',
'reflector_diameter', 'target_theta', 'target_phi', 'xpd_contour_db',
'main_beam_half_angle' (0 = first null), 'coverage_region' (a
farfield_spherical region dict) and 'coverage_threshold'.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout,
                             QLabel, QLineEdit, QStackedWidget, QVBoxLayout, QWidget)

REGION_NAMES = {'cone': 'Cone', 'box': 'θ/φ box', 'uv_polygon': 'u-v polygon'}


def _spin(lo, hi, value, suffix='°', step=1.0, decimals=1):
    box = QDoubleSpinBox()
    box.setRange(lo, hi)
    box.setDecimals(decimals)
    box.setSingleStep(step)
    box.setValue(value)
    box.setSuffix(suffix)
    box.setKeyboardTracking(False)          # one change when typing is finished
    return box


def parse_vertices(text: str) -> List[Tuple[float, float]]:
    """'u, v; u, v; ...' as (u, v) pairs; raises ValueError."""
    vertices = []
    for chunk in text.replace('\n', ';').split(';'):
        chunk = chunk.strip()
        if not chunk:
            continue
        parts = chunk.replace(',', ' ').split()
        if len(parts) != 2:
            raise ValueError(f"'{chunk}' is not a u, v pair")
        vertices.append((float(parts[0]), float(parts[1])))
    if len(vertices) < 3:
        raise ValueError("A polygon needs at least three vertices")
    return vertices


class AnalysisSettings(QGroupBox):
    changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__("Metric Settings", parent)
        layout = QVBoxLayout(self)

        # Reflector
        self.feed_row = QWidget()
        feed = QHBoxLayout(self.feed_row)
        feed.setContentsMargins(0, 0, 0, 0)
        feed.addWidget(QLabel("Reflector half-angle θ₀ (seen from the feed):"))
        self.half_angle = _spin(1.0, 179.0, 60.0)
        self.half_angle.setToolTip("Half the angle the reflector rim subtends at the focus; "
                                   "the feed's boresight (θ = 0) points at the vertex")
        feed.addWidget(self.half_angle)
        feed.addStretch()
        layout.addWidget(self.feed_row)

        # Reflector diameter (aperture efficiency)
        self.diameter_row = QWidget()
        row = QHBoxLayout(self.diameter_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Aperture diameter D:"))
        self.diameter = _spin(0.001, 1000.0, 1.0, suffix=' m', step=0.1, decimals=3)
        self.diameter.setToolTip("The projected aperture diameter, for G / (πD/λ)²")
        row.addWidget(self.diameter)
        row.addStretch()
        layout.addWidget(self.diameter_row)

        # Target direction (pointing error)
        self.target_row = QWidget()
        row = QHBoxLayout(self.target_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Pointing target θ:"))
        self.target_theta = _spin(0.0, 180.0, 0.0, decimals=3, step=0.1)
        row.addWidget(self.target_theta)
        row.addWidget(QLabel("φ:"))
        self.target_phi = _spin(-360.0, 360.0, 0.0, decimals=3, step=1.0)
        row.addWidget(self.target_phi)
        row.addStretch()
        self.target_row.setToolTip("The direction the beam should point")
        layout.addWidget(self.target_row)

        # Contour level (XPD within the contour)
        self.contour_row = QWidget()
        row = QHBoxLayout(self.contour_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("XPD contour: within"))
        self.contour_level = _spin(0.1, 20.0, 1.0, suffix=' dB', step=0.5)
        self.contour_level.setToolTip("The region where the co-polar gain is within this of its "
                                      "peak (−1 dB and −3 dB contours are common)")
        row.addWidget(self.contour_level)
        row.addWidget(QLabel("of the co-pol peak"))
        row.addStretch()
        layout.addWidget(self.contour_row)

        # Main-beam cone
        self.cone_row = QWidget()
        row = QHBoxLayout(self.cone_row)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(QLabel("Main-beam cone:"))
        self.cone_mode = QComboBox()
        self.cone_mode.addItem("First null", 'first_null')
        self.cone_mode.addItem("Half-angle", 'fixed')
        self.cone_mode.setToolTip("About the beam axis: out to the first null of the "
                                  "azimuthally averaged pattern, or to a fixed half-angle")
        row.addWidget(self.cone_mode)
        self.cone_angle = _spin(0.01, 180.0, 1.0, decimals=3, step=0.1)
        self.cone_angle.setEnabled(False)
        row.addWidget(self.cone_angle)
        row.addStretch()
        layout.addWidget(self.cone_row)

        # Coverage region
        self.region_box = QWidget()
        region = QVBoxLayout(self.region_box)
        region.setContentsMargins(0, 0, 0, 0)
        row = QHBoxLayout()
        row.addWidget(QLabel("Coverage region:"))
        self.region_type = QComboBox()
        for key, name in REGION_NAMES.items():
            self.region_type.addItem(name, key)
        row.addWidget(self.region_type)
        row.addStretch()
        region.addLayout(row)

        self.region_stack = QStackedWidget()
        cone = QWidget()
        form = QFormLayout(cone)
        form.setContentsMargins(0, 0, 0, 0)
        self.cone_theta = _spin(0.0, 180.0, 0.0)
        self.cone_phi = _spin(-360.0, 360.0, 0.0)
        self.cone_half = _spin(0.1, 180.0, 20.0)
        form.addRow("Centre θ:", self.cone_theta)
        form.addRow("Centre φ:", self.cone_phi)
        form.addRow("Half-angle:", self.cone_half)
        self.region_stack.addWidget(cone)

        box = QWidget()
        form = QFormLayout(box)
        form.setContentsMargins(0, 0, 0, 0)
        self.box_theta_min = _spin(0.0, 180.0, 0.0)
        self.box_theta_max = _spin(0.0, 180.0, 30.0)
        self.box_phi_min = _spin(-360.0, 360.0, 0.0)
        self.box_phi_max = _spin(-360.0, 360.0, 360.0)
        form.addRow("θ from:", self.box_theta_min)
        form.addRow("θ to:", self.box_theta_max)
        form.addRow("φ from:", self.box_phi_min)
        form.addRow("φ to:", self.box_phi_max)
        self.box_note = QLabel("φ from > φ to wraps through 0°")
        self.box_note.setStyleSheet("color: gray; font-style: italic;")
        form.addRow(self.box_note)
        self.region_stack.addWidget(box)

        poly = QWidget()
        form = QFormLayout(poly)
        form.setContentsMargins(0, 0, 0, 0)
        self.vertices_edit = QLineEdit("-0.2, -0.2; 0.2, -0.2; 0.2, 0.2; -0.2, 0.2")
        self.vertices_edit.setToolTip("Vertices in sine space, u = sin θ cos φ, v = sin θ sin φ, "
                                      "as 'u, v; u, v; …' (front hemisphere)")
        form.addRow("Vertices (u, v; …):", self.vertices_edit)
        self.region_stack.addWidget(poly)
        region.addWidget(self.region_stack)
        layout.addWidget(self.region_box)

        self.threshold_row = QWidget()
        thr = QHBoxLayout(self.threshold_row)
        thr.setContentsMargins(0, 0, 0, 0)
        thr.addWidget(QLabel("Gain threshold:"))
        self.threshold = _spin(-100.0, 100.0, 0.0, suffix=' dBi', step=0.5)
        thr.addWidget(self.threshold)
        thr.addStretch()
        layout.addWidget(self.threshold_row)

        self.message = QLabel("")
        self.message.setStyleSheet("color: #d62728;")
        self.message.setWordWrap(True)
        self.message.setVisible(False)
        layout.addWidget(self.message)

        self.region_type.currentIndexChanged.connect(self._type_changed)
        self.cone_mode.currentIndexChanged.connect(self._cone_mode_changed)
        for spin in (self.half_angle, self.cone_theta, self.cone_phi, self.cone_half,
                     self.box_theta_min, self.box_theta_max, self.box_phi_min, self.box_phi_max,
                     self.threshold, self.diameter, self.target_theta, self.target_phi,
                     self.contour_level, self.cone_angle):
            spin.valueChanged.connect(self.changed.emit)
        self.vertices_edit.editingFinished.connect(self._vertices_changed)
        self._last_vertices = parse_vertices(self.vertices_edit.text())

    # ----------------------------------------------------------------- parts
    def show_parts(self, feed: bool = False, region: bool = False, threshold: bool = False,
                   diameter: bool = False, target: bool = False, contour: bool = False,
                   cone: bool = False):
        """Show only the settings the current metric or view uses (hide the group if none)."""
        parts = {self.feed_row: feed, self.region_box: region, self.threshold_row: threshold,
                 self.diameter_row: diameter, self.target_row: target,
                 self.contour_row: contour, self.cone_row: cone}
        for widget, shown in parts.items():
            widget.setVisible(bool(shown))
        self.setVisible(any(parts.values()))

    # ----------------------------------------------------------------- values
    def region(self) -> Dict:
        kind = self.region_type.currentData()
        if kind == 'box':
            return {'kind': 'box', 'theta_min': self.box_theta_min.value(),
                    'theta_max': self.box_theta_max.value(), 'phi_min': self.box_phi_min.value(),
                    'phi_max': self.box_phi_max.value()}
        if kind == 'uv_polygon':
            return {'kind': 'uv_polygon', 'vertices': [list(v) for v in self._last_vertices]}
        return {'kind': 'cone', 'theta': self.cone_theta.value(), 'phi': self.cone_phi.value(),
                'half_angle': self.cone_half.value()}

    def values(self) -> Dict:
        return {'reflector_half_angle': self.half_angle.value(),
                'coverage_region': self.region(),
                'coverage_threshold': self.threshold.value(),
                'reflector_diameter': self.diameter.value(),
                'target_theta': self.target_theta.value(),
                'target_phi': self.target_phi.value(),
                'xpd_contour_db': self.contour_level.value(),
                'main_beam_half_angle': (self.cone_angle.value()
                                         if self.cone_mode.currentData() == 'fixed' else 0.0)}

    def set_values(self, params: Dict):
        """Restore from values(); missing keys are left as they are. Emits nothing."""
        widgets = [self.half_angle, self.region_type, self.cone_theta, self.cone_phi,
                   self.cone_half, self.box_theta_min, self.box_theta_max, self.box_phi_min,
                   self.box_phi_max, self.threshold, self.vertices_edit, self.diameter,
                   self.target_theta, self.target_phi, self.contour_level, self.cone_mode,
                   self.cone_angle]
        for w in widgets:
            w.blockSignals(True)
        try:
            if params.get('reflector_half_angle') is not None:
                self.half_angle.setValue(float(params['reflector_half_angle']))
            if params.get('coverage_threshold') is not None:
                self.threshold.setValue(float(params['coverage_threshold']))
            for key, spin in (('reflector_diameter', self.diameter),
                              ('target_theta', self.target_theta),
                              ('target_phi', self.target_phi),
                              ('xpd_contour_db', self.contour_level)):
                if params.get(key) is not None:
                    spin.setValue(float(params[key]))
            if params.get('main_beam_half_angle') is not None:
                cone = float(params['main_beam_half_angle'])
                self.cone_mode.setCurrentIndex(1 if cone > 0 else 0)
                self.cone_angle.setEnabled(cone > 0)
                if cone > 0:
                    self.cone_angle.setValue(cone)
            region = params.get('coverage_region')
            if region:
                kind = region.get('kind', 'cone')
                self.region_type.setCurrentIndex(max(self.region_type.findData(kind), 0))
                self.region_stack.setCurrentIndex(self.region_type.currentIndex())
                if kind == 'box':
                    self.box_theta_min.setValue(float(region.get('theta_min', 0.0)))
                    self.box_theta_max.setValue(float(region.get('theta_max', 30.0)))
                    self.box_phi_min.setValue(float(region.get('phi_min', 0.0)))
                    self.box_phi_max.setValue(float(region.get('phi_max', 360.0)))
                elif kind == 'uv_polygon':
                    self._last_vertices = [(float(u), float(v)) for u, v in region.get('vertices', [])]
                    self.vertices_edit.setText("; ".join(f"{u:g}, {v:g}" for u, v in self._last_vertices))
                else:
                    self.cone_theta.setValue(float(region.get('theta', 0.0)))
                    self.cone_phi.setValue(float(region.get('phi', 0.0)))
                    self.cone_half.setValue(float(region.get('half_angle', 20.0)))
        finally:
            for w in widgets:
                w.blockSignals(False)

    # ----------------------------------------------------------------- slots
    def _cone_mode_changed(self, _index):
        self.cone_angle.setEnabled(self.cone_mode.currentData() == 'fixed')
        self.changed.emit()

    def _type_changed(self, index):
        self.region_stack.setCurrentIndex(index)
        self.changed.emit()

    def _vertices_changed(self):
        try:
            vertices = parse_vertices(self.vertices_edit.text())
        except ValueError as e:
            self.message.setText(str(e))
            self.message.setVisible(True)
            return
        self.message.setVisible(False)
        if vertices != self._last_vertices:
            self._last_vertices = vertices
            self.changed.emit()
