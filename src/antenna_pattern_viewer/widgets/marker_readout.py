"""
The marker readout: a live table under the plot strip with one row per
marker reading (marker, trace, what, position, value and the difference
from a reference marker). Fixed height with a scrollbar so many traces
cannot crowd the plot; a toggle collapses it to its header, and Copy puts
the table on the clipboard as tab-separated text.
"""
from typing import List, Sequence

from PyQt6.QtCore import QSettings
from PyQt6.QtWidgets import (QAbstractItemView, QApplication, QHBoxLayout, QHeaderView,
                             QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

COLUMNS = ['Marker', 'Trace', 'Reading', 'Position', 'Value', 'Δ position', 'Δ value']


class MarkerReadout(QWidget):
    MAX_HEIGHT = 130

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rows: List[List[str]] = []
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        self.toggle = QToolButton()
        self.toggle.setCheckable(True)
        self.toggle.setStyleSheet("QToolButton { border: none; font-size: 9pt; color: #444; }")
        self.toggle.toggled.connect(self._apply_collapsed)
        header.addWidget(self.toggle)
        header.addStretch()
        self.copy_btn = QToolButton()
        self.copy_btn.setText("Copy")
        self.copy_btn.setToolTip("Copy the marker readings as tab-separated text")
        self.copy_btn.clicked.connect(self.copy_to_clipboard)
        header.addWidget(self.copy_btn)
        layout.addLayout(header)
        self.table = QTableWidget(0, len(COLUMNS))
        self.table.setHorizontalHeaderLabels(COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setMaximumHeight(self.MAX_HEIGHT)
        self.table.setStyleSheet("font-size: 9pt;")
        self.table.verticalHeader().setDefaultSectionSize(18)
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        collapsed = False
        try:
            collapsed = QSettings('AntennaPatternViewer', 'PlotStyle').value(
                'marker_readout/collapsed', False, type=bool)
        except Exception:
            pass
        self.toggle.setChecked(bool(collapsed))
        self._apply_collapsed(bool(collapsed))

    def rows(self) -> List[List[str]]:
        return [list(r) for r in self._rows]

    def set_rows(self, rows: Sequence[Sequence[str]], note: str = ""):
        self._rows = [list(r) for r in rows]
        self._note = note
        self.table.setRowCount(len(self._rows))
        for i, row in enumerate(self._rows):
            for j, text in enumerate(row):
                self.table.setItem(i, j, QTableWidgetItem(text))
        self._update_header()

    def copy_to_clipboard(self):
        lines = ["\t".join(COLUMNS)] + ["\t".join(r) for r in self._rows]
        QApplication.clipboard().setText("\n".join(lines))

    def _update_header(self):
        n = len(self._rows)
        note = f"  {getattr(self, '_note', '')}" if getattr(self, '_note', '') else ''
        arrow = "▸" if self.toggle.isChecked() else "▾"
        self.toggle.setText(f"{arrow} Markers ({n} reading{'s' if n != 1 else ''}){note}")

    def _apply_collapsed(self, collapsed: bool):
        self.table.setVisible(not collapsed)
        self._update_header()
        try:
            QSettings('AntennaPatternViewer', 'PlotStyle').setValue('marker_readout/collapsed',
                                                                    bool(collapsed))
        except Exception:
            pass
