"""
Analysis settings in the View panel: the reflector half-angle for the feed
efficiencies, and the coverage region and gain threshold for the coverage
metrics, the coverage distribution and the region outline on the 2D map.

The View panel shows only the parts the current view uses. Values travel
as the view parameters 'reflector_half_angle', 'coverage_region' (a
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
        super().__init__("Analysis Settings", parent)
        layout = QVBoxLayout(self)

        # Reflector
        self.feed_row = QWidget()
        feed = QHBoxLayout(self.feed_row)
        feed.setContentsMargins(0, 0, 0, 0)
        feed.addWidget(QLabel("Reflector half-angle θ₀:"))
        self.half_angle = _spin(1.0, 179.0, 60.0)
        self.half_angle.setToolTip("Half the angle the reflector rim subtends at the focus; "
                                   "the feed's boresight (θ = 0) points at the vertex")
        feed.addWidget(self.half_angle)
        feed.addStretch()
        layout.addWidget(self.feed_row)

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
        for spin in (self.half_angle, self.cone_theta, self.cone_phi, self.cone_half,
                     self.box_theta_min, self.box_theta_max, self.box_phi_min, self.box_phi_max,
                     self.threshold):
            spin.valueChanged.connect(self.changed.emit)
        self.vertices_edit.editingFinished.connect(self._vertices_changed)
        self._last_vertices = parse_vertices(self.vertices_edit.text())

    # ----------------------------------------------------------------- parts
    def show_parts(self, feed: bool, region: bool, threshold: bool):
        self.feed_row.setVisible(feed)
        self.region_box.setVisible(region)
        self.threshold_row.setVisible(threshold)
        self.setVisible(feed or region or threshold)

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
                'coverage_threshold': self.threshold.value()}

    def set_values(self, params: Dict):
        """Restore from values(); missing keys are left as they are. Emits nothing."""
        widgets = [self.half_angle, self.region_type, self.cone_theta, self.cone_phi,
                   self.cone_half, self.box_theta_min, self.box_theta_max, self.box_phi_min,
                   self.box_phi_max, self.threshold, self.vertices_edit]
        for w in widgets:
            w.blockSignals(True)
        try:
            if params.get('reflector_half_angle') is not None:
                self.half_angle.setValue(float(params['reflector_half_angle']))
            if params.get('coverage_threshold') is not None:
                self.threshold.setValue(float(params['coverage_threshold']))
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
