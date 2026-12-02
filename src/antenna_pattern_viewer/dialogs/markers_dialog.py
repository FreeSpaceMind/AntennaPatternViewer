"""
Non-modal Markers dialog: the marker table.

One row per marker: whether it is drawn, its name, type, the x axis it
belongs to, its position (a point's x, a max/min search range, or a beam
analysis's beamwidth levels), the traces it targets, the marker it is read
relative to, its colour, and whether it gets a text label and readout rows.
Edits apply live; the markers stay on the plot when the dialog is closed.
The Markers checkbox on the plot strip turns drawing on and off.
"""
from __future__ import annotations

from typing import List, Optional

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QAction, QColor
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QDialog, QGroupBox, QHBoxLayout,
                             QHeaderView, QLabel, QLineEdit, QMenu, QPushButton, QSpinBox,
                             QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
                             QAbstractItemView)

from ..pattern_markers import (ALL_TRACES, MARKER_AXES, MARKER_KINDS, Marker, MarkerConfig,
                               default_markers)

COLUMNS = ['Show', 'Name', 'Type', 'Axis', 'Position', 'Target', 'Relative to', 'Colour',
           'Label', 'Readout']
C_SHOW, C_NAME, C_KIND, C_AXIS, C_POS, C_TARGET, C_REF, C_COLOR, C_LABEL, C_READOUT = range(10)

POSITION_HINTS = {
    'point': "Position: the x to read the trace at ({unit}).",
    'max': "Position: a search range 'low : high' in {unit}; blank searches the whole trace.",
    'min': "Position: a search range 'low : high' in {unit}; blank searches the whole trace.",
    'analysis': "Position: beamwidth levels below the peak in dB, e.g. 3, 10. "
                "Beam analysis applies to gain cuts against theta.",
}
AXIS_UNITS = {'theta': 'degrees', 'frequency': 'MHz', 'gain': 'dBi', 'any': 'the plot’s x units'}


def _axis_units(axis: str) -> str:
    if axis == 'frequency':
        from ..units import frequency_unit
        return frequency_unit()
    return AXIS_UNITS[axis]


def _centered(widget: QWidget) -> QWidget:
    holder = QWidget()
    layout = QHBoxLayout(holder)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
    layout.addWidget(widget)
    return holder


class MarkersDialog(QDialog):
    config_changed = pyqtSignal(object)      # MarkerConfig

    def __init__(self, config: MarkerConfig, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Markers")
        self.setModal(False)
        self.setWindowFlag(Qt.WindowType.Tool, True)
        self.resize(900, 360)
        self._config = config.copy()
        self._x_axis = 'theta'
        self._patterns: List[str] = []
        self._traces: List[str] = []
        self._default_x: Optional[float] = None
        self._updating = False
        self._build_ui()
        self._rebuild()

    # ------------------------------------------------------------------ UI
    def _build_ui(self):
        layout = QVBoxLayout(self)

        buttons = QHBoxLayout()
        self.add_btn = QToolButton()
        self.add_btn.setText("Add marker ▾")
        self.add_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.add_btn)
        self.add_actions = {}
        for kind, name in MARKER_KINDS.items():
            action = QAction(name, self)
            action.triggered.connect(lambda _c=False, k=kind: self.add_marker(k))
            menu.addAction(action)
            self.add_actions[kind] = action
        self.add_btn.setMenu(menu)
        buttons.addWidget(self.add_btn)
        self.duplicate_btn = QPushButton("Duplicate")
        self.remove_btn = QPushButton("Remove")
        self.up_btn = QPushButton("▲")
        self.down_btn = QPushButton("▼")
        for b in (self.up_btn, self.down_btn):
            b.setMaximumWidth(30)
        self.up_btn.setToolTip("Move up (table and readout order)")
        self.down_btn.setToolTip("Move down")
        for b in (self.duplicate_btn, self.remove_btn, self.up_btn, self.down_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        buttons.addWidget(QLabel("Traces per marker:"))
        self.limit_spin = QSpinBox()
        self.limit_spin.setRange(1, 99)
        self.limit_spin.setToolTip("A marker targeting many traces is evaluated on at most this many")
        buttons.addWidget(self.limit_spin)
        layout.addLayout(buttons)

        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(C_TARGET, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table, 1)

        self.hint_label = QLabel("")
        self.hint_label.setWordWrap(True)
        self.hint_label.setStyleSheet("color: #666; font-size: 9pt;")
        layout.addWidget(self.hint_label)

        self.analysis_group = QGroupBox("Beam analysis shows")
        row = QHBoxLayout(self.analysis_group)
        self.peak_check = QCheckBox("Peak")
        self.beamwidth_check = QCheckBox("Beamwidths")
        self.sidelobe_check = QCheckBox("First sidelobe")
        self.nulls_check = QCheckBox("First nulls")
        for check in (self.peak_check, self.beamwidth_check, self.sidelobe_check, self.nulls_check):
            row.addWidget(check)
            check.toggled.connect(self._analysis_changed)
        row.addStretch()
        layout.addWidget(self.analysis_group)

        bottom = QHBoxLayout()
        self.defaults_btn = QPushButton("Restore defaults")
        self.defaults_btn.setToolTip("Replace the table with the default markers")
        self.close_btn = QPushButton("Close")
        bottom.addWidget(self.defaults_btn)
        bottom.addStretch()
        bottom.addWidget(self.close_btn)
        layout.addLayout(bottom)

        self.duplicate_btn.clicked.connect(self.duplicate_selected)
        self.remove_btn.clicked.connect(self.remove_selected)
        self.up_btn.clicked.connect(lambda: self._move(-1))
        self.down_btn.clicked.connect(lambda: self._move(1))
        self.limit_spin.valueChanged.connect(self._limit_changed)
        self.defaults_btn.clicked.connect(self.restore_defaults)
        self.close_btn.clicked.connect(self.hide)
        self.table.itemChanged.connect(self._item_changed)
        self.table.itemSelectionChanged.connect(self._selection_changed)

    # --------------------------------------------------------------- state
    def config(self) -> MarkerConfig:
        return self._config.copy()

    def set_config(self, config: MarkerConfig):
        self._config = config.copy()
        self._rebuild()

    def set_context(self, x_axis: str, patterns: List[str], traces: List[str],
                    default_x: Optional[float] = None):
        """What is on the plot: its x axis, pattern and trace names, a sensible new x."""
        self._default_x = default_x
        patterns = [p for p in patterns if p]
        traces = [t for t in traces if t]
        if (x_axis, patterns, traces) == (self._x_axis, self._patterns, self._traces):
            return                  # nothing the table shows changed; keep any edit in progress
        self._x_axis = x_axis
        self._patterns = [p for p in patterns if p]
        self._traces = [t for t in traces if t]
        self._default_x = default_x
        self._rebuild()

    # Kept for callers of the first marker dialog
    def set_patterns(self, names: List[str]):
        self.set_context(self._x_axis, names, self._traces, self._default_x)

    def selected_marker(self) -> Optional[Marker]:
        rows = self.table.selectionModel().selectedRows() if self.table.selectionModel() else []
        if not rows:
            return None
        row = rows[0].row()
        return self._config.markers[row] if row < len(self._config.markers) else None

    # ------------------------------------------------------------- actions
    def add_marker(self, kind: str) -> Marker:
        axis = 'theta' if kind == 'analysis' else self._x_axis
        values = {}
        if kind == 'point':
            values['x'] = self._default_x_stored(axis)
        marker = self._config.add(kind, axis=axis, **values)
        self._rebuild(select=len(self._config.markers) - 1)
        self._emit()
        return marker

    def _default_x_stored(self, axis: str) -> float:
        """The plot's suggested x (displayed units) as a stored position."""
        x = self._default_x if self._default_x is not None else 0.0
        if axis == 'frequency':
            from ..units import freq_scale
            x *= freq_scale()
        return x

    def duplicate_selected(self):
        marker = self.selected_marker()
        if marker is None:
            return
        twin = marker.copy()
        from ..pattern_markers import _new_id
        twin.id = _new_id()
        twin.name = self._config.next_name()
        index = self._config.markers.index(marker) + 1
        self._config.markers.insert(index, twin)
        self._rebuild(select=index)
        self._emit()

    def remove_selected(self):
        marker = self.selected_marker()
        if marker is None:
            return
        index = self._config.markers.index(marker)
        self._config.remove(marker.id)
        self._rebuild(select=min(index, len(self._config.markers) - 1))
        self._emit()

    def restore_defaults(self):
        self._config.markers = default_markers()
        self._rebuild()
        self._emit()

    def _move(self, step: int):
        marker = self.selected_marker()
        if marker is None:
            return
        markers = self._config.markers
        i = markers.index(marker)
        j = i + step
        if 0 <= j < len(markers):
            markers[i], markers[j] = markers[j], markers[i]
            self._rebuild(select=j)
            self._emit()

    def _limit_changed(self, value):
        if self._updating:
            return
        self._config.trace_limit = int(value)
        self._emit()

    # --------------------------------------------------------------- table
    def _rebuild(self, select: Optional[int] = None):
        if select is None:
            current = self.selected_marker()
            select = self._config.markers.index(current) if current in self._config.markers else None
        self._updating = True
        try:
            self.limit_spin.setValue(int(self._config.trace_limit))
            # Replaced cell widgets are deleted later by Qt; hide them now so a
            # rebuild never shows a stale one over the new row.
            for r in range(self.table.rowCount()):
                for c in range(self.table.columnCount()):
                    old = self.table.cellWidget(r, c)
                    if old is not None:
                        old.hide()
                        self.table.removeCellWidget(r, c)
            self.table.setRowCount(len(self._config.markers))
            for row, marker in enumerate(self._config.markers):
                self._fill_row(row, marker)
            if select is not None and 0 <= select < self.table.rowCount():
                self.table.selectRow(select)
        finally:
            self._updating = False
        self._selection_changed()

    def _fill_row(self, row: int, marker: Marker):
        def check(value, attr):
            box = QCheckBox()
            box.setChecked(bool(value))
            box.toggled.connect(lambda v, m=marker, a=attr: self._set(m, a, bool(v)))
            return _centered(box)

        self.table.setCellWidget(row, C_SHOW, check(marker.show, 'show'))
        self.table.setCellWidget(row, C_LABEL, check(marker.label, 'label'))
        self.table.setCellWidget(row, C_READOUT, check(marker.readout, 'readout'))

        item = QTableWidgetItem(marker.name)
        self.table.setItem(row, C_NAME, item)

        kind = QComboBox()
        for key, name in MARKER_KINDS.items():
            kind.addItem(name, key)
        kind.setCurrentIndex(kind.findData(marker.kind))
        kind.currentIndexChanged.connect(lambda _i, m=marker, w=kind: self._kind_changed(m, w))
        self.table.setCellWidget(row, C_KIND, kind)

        axis = QComboBox()
        for key, name in MARKER_AXES.items():
            axis.addItem(name, key)
        axis.setCurrentIndex(axis.findData('theta' if marker.kind == 'analysis' else marker.axis))
        axis.setEnabled(marker.kind != 'analysis')
        axis.setToolTip("The plots this marker appears on: against theta, against frequency, "
                        "or any (max/min only make sense on any axis without a range)")
        axis.currentIndexChanged.connect(lambda _i, m=marker, w=axis: self._set(m, 'axis', w.currentData()))
        self.table.setCellWidget(row, C_AXIS, axis)

        pos = QLineEdit(marker.position_text())
        pos.setPlaceholderText({'point': 'x', 'max': 'whole trace', 'min': 'whole trace',
                                'analysis': '3'}[marker.kind])
        pos.editingFinished.connect(lambda m=marker, w=pos: self._position_changed(m, w))
        self.table.setCellWidget(row, C_POS, pos)

        target = QComboBox()
        target.addItem("All traces", ALL_TRACES)
        for name in self._patterns:
            target.addItem(f"Pattern: {name}", f"pattern:{name}")
        for name in self._traces:
            target.addItem(f"Trace: {name}", f"trace:{name}")
        index = target.findData(marker.target)
        if index < 0:
            shown = marker.target.split(':', 1)[-1]
            target.addItem(f"{shown} (not on plot)", marker.target)
            index = target.count() - 1
        target.setCurrentIndex(index)
        target.currentIndexChanged.connect(lambda _i, m=marker, w=target: self._set(m, 'target', w.currentData()))
        self.table.setCellWidget(row, C_TARGET, target)

        ref = QComboBox()
        ref.addItem("—", None)
        for other in self._config.markers:
            if other.id != marker.id:
                ref.addItem(other.name, other.id)
        ref.setCurrentIndex(max(ref.findData(marker.reference), 0) if marker.reference else 0)
        ref.setToolTip("Read this marker relative to another: the readout adds Δ position and Δ value")
        ref.currentIndexChanged.connect(lambda _i, m=marker, w=ref: self._set(m, 'reference', w.currentData()))
        self.table.setCellWidget(row, C_REF, ref)

        color = QPushButton()
        self._paint_color_button(color, marker.color)
        color_menu = QMenu(color)
        choose = color_menu.addAction("Choose…")
        choose.triggered.connect(lambda _c=False, m=marker, b=color: self._choose_color(m, b))
        trace = color_menu.addAction("Use the trace colour")
        trace.triggered.connect(lambda _c=False, m=marker, b=color: self._apply_color(m, b, None))
        color.setMenu(color_menu)
        self.table.setCellWidget(row, C_COLOR, color)

    @staticmethod
    def _paint_color_button(button: QPushButton, color: Optional[str]):
        if color:
            button.setText("")
            button.setStyleSheet(f"background-color: {QColor(color).name()};")
        else:
            button.setText("Trace")
            button.setStyleSheet("")

    def _choose_color(self, marker: Marker, button: QPushButton):
        start = QColor(marker.color) if marker.color else QColor('black')
        chosen = QColorDialog.getColor(start, self, f"Colour for {marker.name}")
        if chosen.isValid():
            self._apply_color(marker, button, chosen.name())

    def _apply_color(self, marker: Marker, button: QPushButton, color: Optional[str]):
        marker.color = color
        self._paint_color_button(button, color)
        self._emit()

    # ------------------------------------------------------------- editing
    def _set(self, marker: Marker, attr: str, value):
        if self._updating:
            return
        setattr(marker, attr, value)
        self._emit()

    def _item_changed(self, item: QTableWidgetItem):
        if self._updating or item.column() != C_NAME:
            return
        marker = self._config.markers[item.row()]
        name = item.text().strip() or marker.name
        if name != marker.name and name in {m.name for m in self._config.markers}:
            name = marker.name            # names must stay unique
        marker.name = name
        self._rebuild(select=item.row())      # the Relative-to lists show names
        self._emit()

    def _kind_changed(self, marker: Marker, combo: QComboBox):
        if self._updating:
            return
        marker.kind = combo.currentData()
        if marker.kind == 'analysis':
            marker.axis = 'theta'
        if marker.kind == 'point' and marker.x is None:
            marker.x = self._default_x_stored(marker.axis)
        self._rebuild(select=self._config.markers.index(marker))
        self._emit()

    def _position_changed(self, marker: Marker, edit: QLineEdit):
        if self._updating:
            return
        try:
            marker.set_position_text(edit.text())
        except ValueError as e:
            edit.setStyleSheet("border: 1px solid #d62728;")
            edit.setToolTip(str(e) or "Not a number")
            return
        edit.setStyleSheet("")
        edit.setToolTip("")
        edit.setText(marker.position_text())
        self._emit()

    def _selection_changed(self):
        marker = self.selected_marker()
        has = marker is not None
        for b in (self.duplicate_btn, self.remove_btn, self.up_btn, self.down_btn):
            b.setEnabled(has)
        is_analysis = has and marker.kind == 'analysis'
        self.analysis_group.setVisible(is_analysis)
        if is_analysis:
            self._updating = True
            try:
                self.peak_check.setChecked(marker.peak)
                self.beamwidth_check.setChecked(marker.beamwidth)
                self.sidelobe_check.setChecked(marker.sidelobe)
                self.nulls_check.setChecked(marker.nulls)
            finally:
                self._updating = False
        if has:
            axis = 'theta' if marker.kind == 'analysis' else marker.axis
            self.hint_label.setText(POSITION_HINTS[marker.kind].format(unit=_axis_units(axis)))
        else:
            self.hint_label.setText("Add a marker, or select one to see what its Position means. "
                                    f"The plot on screen is against {self._x_axis}.")

    def _analysis_changed(self, *_args):
        marker = self.selected_marker()
        if self._updating or marker is None or marker.kind != 'analysis':
            return
        marker.peak = self.peak_check.isChecked()
        marker.beamwidth = self.beamwidth_check.isChecked()
        marker.sidelobe = self.sidelobe_check.isChecked()
        marker.nulls = self.nulls_check.isChecked()
        self._emit()

    def _emit(self):
        self.config_changed.emit(self.config())
