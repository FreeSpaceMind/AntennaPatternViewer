"""
A selection control for frequencies or angles.

Shows a one-line summary of what is selected ("3 of 21: 8.0, 10.0, 12.0
GHz"), a field to type a selection, quick buttons, and the full list,
which can be folded away. Typed selections accept single values, lists and
ranges with an optional step, in the displayed units::

    0, 45, 90            the nearest samples to each value
    8-12   8 to 12       every sample in the range (inclusive)
    8:12:0.5             every 0.5 from 8 to 12, at the nearest samples
    8 to 12 step 0.5     the same
    all                  everything

The frequency selector can show MHz or GHz (remembered between sessions;
the main window draws its plots in the same unit)
and has a stepper: previous / next frequency, a slider, and play, which
steps through the band on a timer.
"""
from __future__ import annotations

import re
from typing import List, Optional, Sequence

import numpy as np
from PyQt6.QtCore import QSettings, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QGroupBox, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QPushButton, QSlider, QToolButton,
                             QVBoxLayout, QWidget)

SETTINGS = ('AntennaPatternViewer', 'ViewPanel')
FREQ_UNITS = {'MHz': 1e6, 'GHz': 1e9}
_NUM = r'[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?'
_RANGE = re.compile(rf'^\s*({_NUM})\s*(?:-|to|\.\.|:)\s*({_NUM})\s*'
                    rf'(?:(?::|step)\s*({_NUM}))?\s*$', re.IGNORECASE)


def parse_selection(text: str, available: Sequence[float]) -> List[int]:
    """
    Indices into ``available`` (in display units) that ``text`` selects;
    raises ValueError on text it cannot read.
    """
    values = np.asarray(available, dtype=float)
    if values.size == 0:
        return []
    text = (text or '').strip()
    if not text:
        return []
    if text.lower() == 'all':
        return list(range(values.size))
    chosen: List[int] = []

    def nearest(v):
        return int(np.argmin(np.abs(values - v)))

    for token in re.split(r'[;,]', text):
        token = token.strip()
        if not token:
            continue
        match = _RANGE.match(token)
        if match and not re.fullmatch(_NUM, token):
            lo, hi = sorted((float(match.group(1)), float(match.group(2))))
            step = match.group(3)
            if step is not None:
                step = abs(float(step))
                if step == 0:
                    raise ValueError("A step must not be zero")
                count = int(np.floor((hi - lo) / step + 1e-9)) + 1
                if count > 10000:
                    raise ValueError("That range has too many steps")
                picks = [nearest(lo + k * step) for k in range(count)]
            else:
                tol = 1e-9 * max(1.0, abs(hi))
                picks = [int(i) for i in np.nonzero((values >= lo - tol) & (values <= hi + tol))[0]]
            chosen.extend(picks)
        else:
            try:
                chosen.append(nearest(float(token)))
            except ValueError:
                raise ValueError(f"'{token}' is not a value or a range") from None
    out = []
    for i in chosen:
        if i not in out:
            out.append(i)
    return sorted(out)


class ValueSelector(QGroupBox):
    """
    ``kind`` is 'frequency' (values in Hz), 'theta' or 'phi' (degrees).
    ``list`` is the underlying QListWidget.
    """
    selection_changed = pyqtSignal()
    unit_changed = pyqtSignal(str)          # the frequency selector's unit, 'MHz' or 'GHz'

    def __init__(self, title: str, kind: str, parent=None):
        super().__init__(title, parent)
        self.kind = kind
        self._values = np.array([])
        self._unit = 'MHz'
        if kind == 'frequency':
            self._unit = str(QSettings(*SETTINGS).value('frequency_unit', 'GHz'))
            if self._unit not in FREQ_UNITS:
                self._unit = 'GHz'
        layout = QVBoxLayout(self)
        layout.setSpacing(4)

        # Summary and the list toggle
        top = QHBoxLayout()
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet("color: #333;")
        top.addWidget(self.summary, 1)
        if kind == 'frequency':
            self.unit_combo = QComboBox()
            self.unit_combo.addItems(list(FREQ_UNITS))
            self.unit_combo.setCurrentText(self._unit)
            self.unit_combo.setToolTip("Units for this list and for typed frequencies")
            self.unit_combo.currentTextChanged.connect(self.set_unit)
            top.addWidget(self.unit_combo)
        self.list_toggle = QToolButton()
        self.list_toggle.setCheckable(True)
        self.list_toggle.setToolTip("Show or hide the full list")
        self.list_toggle.toggled.connect(self._set_list_visible)
        top.addWidget(self.list_toggle)
        layout.addLayout(top)

        # Typed selection
        self.entry = QLineEdit()
        examples = {'frequency': "e.g. 8-12, 9.5, or 8:12:0.5",
                    'theta': "e.g. 0, 15, 30 or -30:30:10",
                    'phi': "e.g. 0, 90 or 0:180:45"}[kind]
        self.entry.setPlaceholderText(f"Type a selection: {examples}")
        self.entry.setToolTip("Values, ranges (a-b, a to b), stepped ranges (a:b:step or "
                              "a to b step s), separated by commas; 'all' selects everything. "
                              "Each value picks the nearest sample.")
        self.entry.returnPressed.connect(self.apply_entry)
        layout.addWidget(self.entry)
        self.message = QLabel("")
        self.message.setStyleSheet("color: #d62728;")
        self.message.setVisible(False)
        layout.addWidget(self.message)

        # The list
        self.list = QListWidget()
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMaximumHeight(110)
        self.list.itemSelectionChanged.connect(self._on_list_changed)
        layout.addWidget(self.list)

        # Quick buttons
        buttons = QHBoxLayout()
        self.quick_buttons = {}
        quick = {'frequency': [('All', 'all'), ('Clear', 'clear')],
                 'theta': [('Boresight', 'boresight'), ('Clear', 'clear')],
                 'phi': [('0/90', '0, 90'), ('0/45/90/135', '0, 45, 90, 135'),
                         ('All', 'all'), ('Clear', 'clear')]}[kind]
        for label, action in quick:
            button = QPushButton(label)
            button.clicked.connect(lambda _c=False, a=action: self._quick(a))
            buttons.addWidget(button)
            self.quick_buttons[label] = button
        layout.addLayout(buttons)

        # Frequency stepper
        self.stepper = None
        if kind == 'frequency':
            self.stepper = QWidget()
            row = QHBoxLayout(self.stepper)
            row.setContentsMargins(0, 0, 0, 0)
            self.prev_btn = QToolButton()
            self.prev_btn.setText("◀")
            self.prev_btn.setToolTip("Previous frequency (Alt+Left)")
            self.prev_btn.clicked.connect(lambda: self.step(-1))
            self.slider = QSlider(Qt.Orientation.Horizontal)
            self.slider.setToolTip("Step through the frequencies one at a time")
            self.slider.valueChanged.connect(self._on_slider)
            self.next_btn = QToolButton()
            self.next_btn.setText("▶")
            self.next_btn.setToolTip("Next frequency (Alt+Right)")
            self.next_btn.clicked.connect(lambda: self.step(1))
            self.play_btn = QToolButton()
            self.play_btn.setCheckable(True)
            self.play_btn.setText("⏵ Play")
            self.play_btn.setToolTip("Step through the band repeatedly (Alt+P)")
            self.play_btn.toggled.connect(self._on_play)
            for w in (self.prev_btn, self.slider, self.next_btn, self.play_btn):
                row.addWidget(w)
            row.setStretch(1, 1)
            layout.addWidget(self.stepper)
            self.timer = QTimer(self)
            self.timer.setInterval(600)
            self.timer.timeout.connect(lambda: self.step(1, wrap=True))

        shown = QSettings(*SETTINGS).value(f'{kind}_list_visible', True, type=bool)
        self.list_toggle.setChecked(bool(shown))
        self._set_list_visible(bool(shown))
        self._update_summary()

    # ---------------------------------------------------------------- values
    def values(self) -> np.ndarray:
        return self._values

    def _display(self, values) -> np.ndarray:
        values = np.asarray(values, dtype=float)
        return values / FREQ_UNITS[self._unit] if self.kind == 'frequency' else values

    def _label(self, v: float) -> str:
        if self.kind == 'frequency':
            return f"{v:.4g}" if self._unit == 'GHz' else f"{v:.2f}"
        return f"{v:.1f}"

    def set_values(self, values, select_rows: Optional[Sequence[int]] = None):
        """Fill the list (base units) without announcing it."""
        self._values = np.asarray(values if values is not None else [], dtype=float)
        self.list.blockSignals(True)
        try:
            self.list.clear()
            unit = f" {self._unit}" if self.kind == 'frequency' else '°'
            for v in self._display(self._values):
                self.list.addItem(f"{self._label(v)}{unit}")
            for row in (select_rows or []):
                if 0 <= row < self.list.count():
                    self.list.item(row).setSelected(True)
        finally:
            self.list.blockSignals(False)
        if self.stepper is not None:
            self.slider.blockSignals(True)
            self.slider.setRange(0, max(len(self._values) - 1, 0))
            self.slider.blockSignals(False)
            self.stepper.setEnabled(len(self._values) > 1)
        self._update_summary()

    def selected_rows(self) -> List[int]:
        return sorted(self.list.row(item) for item in self.list.selectedItems())

    def selected_values(self) -> List[float]:
        return [float(self._values[i]) for i in self.selected_rows()]

    def select_rows(self, rows: Sequence[int], announce: bool = True):
        wanted = set(int(r) for r in rows)
        self.list.blockSignals(True)
        try:
            for row in range(self.list.count()):
                self.list.item(row).setSelected(row in wanted)
            if wanted:
                self.list.scrollToItem(self.list.item(min(wanted)))
        finally:
            self.list.blockSignals(False)
        self._update_summary()
        if announce:
            self.selection_changed.emit()

    def select_nearest(self, values, announce: bool = False):
        """Select the samples nearest each of ``values`` (base units)."""
        if self._values.size == 0 or values is None or len(values) == 0:
            return
        rows = {int(np.argmin(np.abs(self._values - float(v)))) for v in values}
        self.select_rows(rows, announce=announce)

    # ---------------------------------------------------------------- units
    def unit(self) -> str:
        return self._unit

    def set_unit(self, unit: str):
        if unit not in FREQ_UNITS or unit == self._unit:
            return
        rows = self.selected_rows()
        self._unit = unit
        QSettings(*SETTINGS).setValue('frequency_unit', unit)
        if hasattr(self, 'unit_combo') and self.unit_combo.currentText() != unit:
            self.unit_combo.blockSignals(True)
            self.unit_combo.setCurrentText(unit)
            self.unit_combo.blockSignals(False)
        self.set_values(self._values, rows)
        self.unit_changed.emit(unit)

    # ---------------------------------------------------------------- actions
    def apply_entry(self):
        try:
            rows = parse_selection(self.entry.text(), self._display(self._values))
        except ValueError as e:
            self.message.setText(str(e))
            self.message.setVisible(True)
            return
        self.message.setVisible(False)
        if rows:
            self.select_rows(rows)

    def _quick(self, action: str):
        if action == 'clear':
            self.select_rows([])
        elif action == 'all':
            self.select_rows(range(len(self._values)))
        elif action == 'boresight':
            if self._values.size:
                self.select_rows([int(np.argmin(np.abs(self._values)))])
        else:
            self.select_rows(parse_selection(action, self._display(self._values)))

    def step(self, direction: int, wrap: bool = False):
        """Select the single next (or previous) value after the current one."""
        n = len(self._values)
        if n == 0:
            return
        rows = self.selected_rows()
        current = rows[0] if rows else 0
        if direction > 0 and len(rows) > 1:
            current = rows[-1]
        target = current + direction if rows else 0
        if wrap:
            target %= n
        target = min(max(target, 0), n - 1)
        self.select_rows([target])

    def _on_slider(self, value: int):
        if value != (self.selected_rows() or [None])[0] or len(self.selected_rows()) != 1:
            self.select_rows([value])

    def _on_play(self, playing: bool):
        self.play_btn.setText("⏸ Pause" if playing else "⏵ Play")
        if playing:
            self.timer.start()
        else:
            self.timer.stop()

    def toggle_play(self):
        if self.stepper is not None:
            self.play_btn.setChecked(not self.play_btn.isChecked())

    # ---------------------------------------------------------------- display
    def _on_list_changed(self):
        self._update_summary()
        self.selection_changed.emit()

    def _set_list_visible(self, shown: bool):
        self.list.setVisible(shown)
        self.list_toggle.setText("Hide list" if shown else "Show list")
        QSettings(*SETTINGS).setValue(f'{self.kind}_list_visible', bool(shown))

    def _update_summary(self):
        n = len(self._values)
        rows = self.selected_rows()
        unit = f" {self._unit}" if self.kind == 'frequency' else '°'
        if n == 0:
            self.summary.setText("Nothing loaded")
            return
        shown = self._display(self._values)
        span = f"{self._label(shown.min())}–{self._label(shown.max())}{unit}"
        if not rows:
            default = {'frequency': 'the first', 'theta': 'boresight', 'phi': 'the first'}[self.kind]
            self.summary.setText(f"None of {n} selected ({span}); {default} is used")
        elif len(rows) <= 4:
            listed = ", ".join(self._label(shown[i]) for i in rows)
            self.summary.setText(f"{len(rows)} of {n}: {listed}{unit}")
        else:
            lo, hi = shown[rows[0]], shown[rows[-1]]
            self.summary.setText(f"{len(rows)} of {n}: {self._label(lo)}–{self._label(hi)}{unit}")
        if self.stepper is not None and len(rows) == 1:
            self.slider.blockSignals(True)
            self.slider.setValue(rows[0])
            self.slider.blockSignals(False)
