"""
Plot markers: a list of markers, each placed on the traces it targets.

A ``Marker`` is one row of the marker table:

- ``point``: the trace value at a chosen x (theta in degrees, or a
  frequency, stored in Hz and shown in the plot's frequency unit),
  interpolated between samples.
- ``max`` / ``min``: the highest or lowest sample of the trace, over the
  whole trace or within an x range, so it follows the data rather than a
  fixed angle (peak gain within +/-30 degrees, minimum gain over a band).
- ``analysis``: the beam analysis of a gain cut against theta: peak,
  beamwidth at chosen levels, first sidelobe, first nulls. The numbers come
  from the library's metrics module, so a marker, a sweep and a script agree.

Every marker says which x axis it belongs to (``theta``, ``frequency`` or
``any``), so a point at 10 means 10 degrees on a cut and is not drawn on a
frequency response. Positions of frequency markers are kept in Hz and
shown and typed in the current frequency unit (units.py); an ``any``
marker's position is in whatever units the plot is drawn in. It targets all traces, the traces of one
pattern, or one named trace, and may be read relative to another marker
(``reference``): its readout then also gives the difference in x and in
value from that marker. Colour, drawing on the plot, the text label and
the readout row are set per marker.

Markers are drawn with scatter, hlines and annotate, never Line2D, so the
data export, the Series table and the cursors do not see them.
"""
from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field, fields
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

from farfield_spherical.metrics import CutMetrics, analyze_cut as _analyze_cut, value_at

# Kept for callers and tests that import the analysis from here.
CutAnalysis = CutMetrics

MARKER_KINDS: Dict[str, str] = {
    'point': 'Point at x',
    'max': 'Maximum',
    'min': 'Minimum',
    'analysis': 'Beam analysis',
}
MARKER_AXES: Dict[str, str] = {'theta': 'Theta', 'frequency': 'Frequency', 'gain': 'Gain level',
                               'any': 'Any'}
X_UNITS: Dict[str, str] = {'theta': '°', 'frequency': ' MHz', 'gain': ' dBi'}


def x_unit_text(x_axis: str) -> str:
    """The unit suffix for x values on ``x_axis`` (frequency follows units.py)."""
    if x_axis == 'frequency':
        from .units import frequency_unit
        return f" {frequency_unit()}"
    return X_UNITS.get(x_axis, '')


def _scale(marker) -> float:
    """Stored units per displayed unit for a marker's positions."""
    if marker.axis == 'frequency':
        from .units import freq_scale
        return freq_scale()
    return 1.0
ALL_TRACES = '*'
DEFAULT_TRACE_LIMIT = 8


def analyze_cut(theta, values, level_db: float = 3.0, levels_db=None) -> Optional[CutMetrics]:
    """The library's analyze_cut with the viewer's old single-level signature."""
    levels = tuple(levels_db) if levels_db else (float(level_db),)
    if 3.0 not in levels:
        levels = (3.0, *levels)
    return _analyze_cut(theta, values, levels)


def _new_id() -> str:
    return uuid.uuid4().hex[:8]


@dataclass
class Marker:
    name: str = 'M1'
    kind: str = 'point'                 # a MARKER_KINDS key
    axis: str = 'theta'                 # a MARKER_AXES key: the plots it applies to
    x: Optional[float] = None           # point: where to read the trace
    x_min: Optional[float] = None       # max/min: search range (None = open end)
    x_max: Optional[float] = None
    target: str = ALL_TRACES            # '*', 'pattern:<name>' or 'trace:<name>'
    reference: Optional[str] = None     # id of the marker this one is read relative to
    color: Optional[str] = None         # None: the trace's colour
    show: bool = True                   # draw on the plot
    label: bool = True                  # text next to the symbol
    readout: bool = True                # a row in the readout table
    # beam analysis
    peak: bool = True
    beamwidth: bool = True
    levels_db: List[float] = field(default_factory=lambda: [3.0])
    sidelobe: bool = True
    nulls: bool = False
    id: str = field(default_factory=_new_id)

    def applies_to_axis(self, x_axis: str) -> bool:
        if self.kind == 'analysis':
            return x_axis == 'theta'
        return self.axis in ('any', x_axis)

    def position_text(self) -> str:
        """The Position column of the marker table, in displayed units."""
        k = _scale(self)
        if self.kind == 'point':
            return '' if self.x is None else f"{self.x / k:.10g}"
        if self.kind in ('max', 'min'):
            if self.x_min is None and self.x_max is None:
                return ''
            lo = '' if self.x_min is None else f"{self.x_min / k:.10g}"
            hi = '' if self.x_max is None else f"{self.x_max / k:.10g}"
            return f"{lo} : {hi}"
        return ", ".join(f"{v:g}" for v in self.levels_db)

    def set_position_text(self, text: str) -> None:
        """Parse the Position column (displayed units); raises ValueError on bad input."""
        text = (text or '').strip()
        k = _scale(self)
        if self.kind == 'point':
            self.x = float(text) * k if text else None
        elif self.kind in ('max', 'min'):
            if not text:
                self.x_min = self.x_max = None
                return
            for sep in (':', ' to ', ','):
                if sep in text:
                    lo, hi = text.split(sep, 1)
                    break
            else:
                raise ValueError("A range is 'low : high' (either end may be blank)")
            self.x_min = float(lo) * k if lo.strip() else None
            self.x_max = float(hi) * k if hi.strip() else None
            if self.x_min is not None and self.x_max is not None and self.x_min > self.x_max:
                self.x_min, self.x_max = self.x_max, self.x_min
        else:
            levels = [float(t) for t in text.replace(';', ',').replace(' ', ',').split(',') if t]
            self.levels_db = levels or [3.0]

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> 'Marker':
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in known}
        if clean.get('kind') not in MARKER_KINDS:
            clean['kind'] = 'point'
        if clean.get('axis') not in MARKER_AXES:
            clean['axis'] = 'theta'
        clean['levels_db'] = [float(v) for v in clean.get('levels_db', [3.0])] or [3.0]
        for key in ('x', 'x_min', 'x_max'):
            if clean.get(key) is not None:
                clean[key] = float(clean[key])
        return cls(**clean)

    def copy(self) -> 'Marker':
        return Marker.from_dict(self.to_dict())


def default_markers() -> List[Marker]:
    """Beam analysis on theta cuts and the maximum of each frequency trace."""
    return [Marker(name='M1', kind='analysis', axis='theta'),
            Marker(name='M2', kind='max', axis='frequency')]


@dataclass
class MarkerConfig:
    markers: List[Marker] = field(default_factory=default_markers)
    trace_limit: int = DEFAULT_TRACE_LIMIT      # traces evaluated per marker

    def by_id(self, marker_id: Optional[str]) -> Optional[Marker]:
        for marker in self.markers:
            if marker.id == marker_id:
                return marker
        return None

    def next_name(self) -> str:
        taken = {m.name for m in self.markers}
        n = 1
        while f"M{n}" in taken:
            n += 1
        return f"M{n}"

    def add(self, kind: str, axis: str = 'theta', **values) -> Marker:
        marker = Marker(name=self.next_name(), kind=kind,
                        axis='theta' if kind == 'analysis' else axis, **values)
        self.markers.append(marker)
        return marker

    def remove(self, marker_id: str) -> None:
        self.markers = [m for m in self.markers if m.id != marker_id]
        for marker in self.markers:
            if marker.reference == marker_id:
                marker.reference = None

    def to_dict(self) -> Dict[str, Any]:
        # Version 3: frequency marker positions in Hz (version 2 had MHz)
        return {'version': 3, 'markers': [m.to_dict() for m in self.markers],
                'trace_limit': int(self.trace_limit)}

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> 'MarkerConfig':
        data = data or {}
        if 'markers' not in data and any(k in data for k in ('default', 'per_pattern', 'disabled')):
            return _migrate_v1(data)
        if 'markers' not in data:
            return cls()
        markers = [Marker.from_dict(m) for m in data.get('markers') or []]
        if int(data.get('version', 2)) < 3:
            for m in markers:                       # MHz, as version 2 stored them
                if m.axis == 'frequency':
                    m.x, m.x_min, m.x_max = (None if v is None else v * 1e6
                                             for v in (m.x, m.x_min, m.x_max))
        return cls(markers=markers,
                   trace_limit=int(data.get('trace_limit', DEFAULT_TRACE_LIMIT)))

    def copy(self) -> 'MarkerConfig':
        return MarkerConfig.from_dict(self.to_dict())


def _migrate_v1(data: Dict[str, Any]) -> MarkerConfig:
    """
    The first marker system (a default set plus per-pattern sets) as markers.

    The default set becomes a beam-analysis marker on every trace, each
    custom angle a point marker; a pattern's own set becomes markers that
    target that pattern. The old "every pattern without its own set"
    cannot be expressed, so the default markers target all traces.
    """
    config = MarkerConfig(markers=[])

    def add_set(raw, target):
        raw = raw or {}
        if any(raw.get(k, d) for k, d in (('peak', True), ('beamwidth', True),
                                           ('sidelobe', True), ('nulls', False))):
            config.add('analysis', target=target, label=bool(raw.get('labels', True)),
                       peak=bool(raw.get('peak', True)), beamwidth=bool(raw.get('beamwidth', True)),
                       levels_db=[float(v) for v in raw.get('levels_db', [3.0])] or [3.0],
                       sidelobe=bool(raw.get('sidelobe', True)), nulls=bool(raw.get('nulls', False)))
        for angle in raw.get('custom_thetas', []) or []:
            config.add('point', axis='theta', x=float(angle), target=target,
                       label=bool(raw.get('labels', True)))

    add_set(data.get('default'), ALL_TRACES)
    for name, raw in (data.get('per_pattern') or {}).items():
        add_set(raw, f"pattern:{name}")
    return config


# ---------------------------------------------------------------- evaluation

@dataclass
class Trace:
    """A plotted line as the markers see it."""
    name: str                   # unique on the plot, panel-prefixed on multi-panel plots
    pattern: Optional[str]      # the pattern's name (the line's gid)
    x: np.ndarray
    y: np.ndarray
    color: Any = 'black'
    axes_index: int = 0
    cross: bool = False
    gain: bool = True           # dB gain values (beam analysis needs them)
    y_unit: str = ''


@dataclass
class Reading:
    """A marker evaluated on one trace."""
    marker: Marker
    trace: Trace
    x: Optional[float] = None           # the marker's position (the peak for an analysis)
    y: Optional[float] = None
    metrics: Optional[CutMetrics] = None
    dx: Optional[float] = None          # relative to the reference marker
    dy: Optional[float] = None
    reference_name: Optional[str] = None


def targets(marker: Marker, trace: Trace) -> bool:
    if marker.target.startswith('trace:'):
        return trace.name == marker.target[len('trace:'):]
    if trace.cross:
        return False            # cross-pol traces only when named explicitly
    if marker.target.startswith('pattern:'):
        return trace.pattern == marker.target[len('pattern:'):]
    return True


def _clean(x, y) -> Tuple[np.ndarray, np.ndarray]:
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    keep = np.isfinite(x) & np.isfinite(y)
    return x[keep], y[keep]


def _locate(marker: Marker, trace: Trace) -> Tuple[Optional[float], Optional[float]]:
    x, y = _clean(trace.x, trace.y)
    if x.size == 0:
        return None, None
    k = _scale(marker)                  # traces are in displayed units
    if marker.kind == 'point':
        if marker.x is None:
            return None, None
        at = float(marker.x) / k
        order = np.argsort(x)
        value = value_at(x[order], y[order], at)
        return (at, float(value)) if value is not None else (None, None)
    inside = np.ones(x.shape, dtype=bool)
    if marker.x_min is not None:
        inside &= x >= marker.x_min / k
    if marker.x_max is not None:
        inside &= x <= marker.x_max / k
    if not inside.any():
        return None, None
    xs, ys = x[inside], y[inside]
    i = int(np.argmax(ys) if marker.kind == 'max' else np.argmin(ys))
    return float(xs[i]), float(ys[i])


def evaluate(config: MarkerConfig, traces: Sequence[Trace], x_axis: str) -> List[Reading]:
    """
    Every applicable marker on every trace it targets, in table order, with
    the references resolved. A marker reaches at most ``trace_limit`` traces.
    """
    readings: List[Reading] = []
    for marker in config.markers:
        if not marker.applies_to_axis(x_axis):
            continue
        count = 0
        for trace in traces:
            if not targets(marker, trace):
                continue
            if marker.kind == 'analysis':
                if not trace.gain:
                    continue
                levels = tuple(float(v) for v in marker.levels_db) or (3.0,)
                metrics = analyze_cut(trace.x, trace.y, levels_db=levels)
                if metrics is None:
                    continue
                reading = Reading(marker, trace, metrics.peak_theta, metrics.peak_value, metrics)
            else:
                x, y = _locate(marker, trace)
                if x is None:
                    continue
                reading = Reading(marker, trace, x, y)
            readings.append(reading)
            count += 1
            if count >= max(int(config.trace_limit), 1):
                break

    # Relative readings: the reference on the same trace, else its first reading
    by_marker: Dict[str, List[Reading]] = {}
    for reading in readings:
        by_marker.setdefault(reading.marker.id, []).append(reading)
    for reading in readings:
        ref_id = reading.marker.reference
        if not ref_id or ref_id == reading.marker.id or ref_id not in by_marker:
            continue
        candidates = by_marker[ref_id]
        ref = next((r for r in candidates if r.trace.name == reading.trace.name), candidates[0])
        reading.reference_name = ref.marker.name
        if None not in (reading.x, ref.x, reading.y, ref.y):
            reading.dx = reading.x - ref.x
            reading.dy = reading.y - ref.y
    return readings


# ---------------------------------------------------------------- readout

def _f(value: float, spec: str) -> str:
    """Format without a negative zero."""
    return format(round(float(value), 2) + 0.0, spec)


def readout_rows(readings: Sequence[Reading], x_axis: str) -> List[List[str]]:
    """
    Rows for the readout table: marker, trace, reading, position, value,
    delta position, delta value. A beam analysis gives one row per quantity.
    """
    unit = x_unit_text(x_axis)
    rows = []
    for r in readings:
        if not r.marker.readout:
            continue
        vu = f" {r.trace.y_unit}" if r.trace.y_unit else ''
        name, trace = r.marker.name, r.trace.name
        delta = (f"{_f(r.dx, '+.2f')}{unit}" if r.dx is not None else '',
                 f"{_f(r.dy, '+.2f')}{vu}" if r.dy is not None else '')
        if r.metrics is None:
            what = {'point': 'Value', 'max': 'Maximum', 'min': 'Minimum'}[r.marker.kind]
            if r.reference_name:
                what += f" (Δ vs {r.reference_name})"
            rows.append([name, trace, what, f"{_f(r.x, '.2f')}{unit}", f"{_f(r.y, '.2f')}{vu}", *delta])
            continue
        m, ms = r.metrics, r.marker
        if ms.peak:
            what = 'Peak' + (f" (Δ vs {r.reference_name})" if r.reference_name else '')
            rows.append([name, trace, what, f"{_f(m.peak_theta, '.2f')}{unit}", f"{_f(m.peak_value, '.2f')}{vu}",
                         *delta])
        if ms.beamwidth:
            for level in sorted(m.beamwidths):
                bw = m.beamwidths[level]
                if bw.width is None or level not in [float(v) for v in ms.levels_db]:
                    continue
                label = "HPBW" if level == 3.0 else f"BW {level:g} dB"
                sym = " (sym.)" if bw.symmetric_assumed else ''
                rows.append([name, trace, label + sym, f"{_f(bw.left, '.2f')} to {_f(bw.right, '.2f')}{unit}",
                             f"{_f(bw.width, '.2f')}{unit}", '', ''])
        if ms.sidelobe and m.sidelobe_level is not None:
            rows.append([name, trace, 'First sidelobe', f"{_f(m.sidelobe_theta, '.2f')}{unit}",
                         f"{_f(m.sidelobe_level, '+.2f')} dB", '', ''])
        if ms.nulls and m.null_depth is not None:
            where = ", ".join(f"{_f(a, '.2f')}" for a in (m.null_left, m.null_right) if a is not None)
            rows.append([name, trace, 'First null', f"{where}{unit}", f"{_f(m.null_depth, '+.2f')} dB",
                         '', ''])
    return rows


def readout_text(rows: Sequence[Sequence[str]]) -> str:
    """The readout table as text, one line per row (for copying and tests)."""
    lines = []
    for marker, trace, what, position, value, dpos, dval in rows:
        line = f"{trace} — {marker} {what}: {value} @ {position}"
        deltas = [d for d in (dpos, dval) if d]
        if deltas:
            line += f" (Δ {', '.join(deltas)})"
        lines.append(line)
    return "\n".join(lines)


# ---------------------------------------------------------------- drawing

SYMBOLS = {'point': 'D', 'max': 'v', 'min': '^'}


def draw_reading(ax, reading: Reading, fontsize=8) -> List:
    """Draw one reading; returns the artists so they can be removed."""
    marker = reading.marker
    color = marker.color or reading.trace.color
    artists: List = []
    if reading.metrics is not None:
        return _draw_analysis(ax, reading.metrics, marker, color, fontsize)
    if reading.x is None or reading.y is None:
        return artists
    offset = {'max': (0, 8), 'min': (0, -14)}.get(marker.kind, (6, 6))
    artists.append(ax.scatter([reading.x], [reading.y], marker=SYMBOLS[marker.kind], s=48,
                              color=color, edgecolor='white', linewidth=0.7, zorder=6))
    if marker.label:
        text = marker.name
        if reading.dy is not None:
            text += f" Δ{reading.dy:+.2f}"
        else:
            text += f" {reading.y:.2f}"
        artists.append(ax.annotate(text, (reading.x, reading.y), xytext=offset,
                                   textcoords='offset points', fontsize=fontsize, color=color,
                                   ha='center' if marker.kind in ('max', 'min') else 'left',
                                   zorder=7))
    return artists


def _draw_analysis(ax, m: CutMetrics, marker: Marker, color, fontsize) -> List:
    artists: List = []
    text = marker.label
    if marker.peak:
        artists.append(ax.scatter([m.peak_theta], [m.peak_value], s=36, color=color, zorder=5,
                                  edgecolor='white', linewidth=0.6))
        if text:
            artists.append(ax.annotate(f"{marker.name} {m.peak_value:.1f} @ {m.peak_theta:.1f}°",
                                       (m.peak_theta, m.peak_value), xytext=(4, 6),
                                       textcoords='offset points', fontsize=fontsize,
                                       color=color, zorder=6))
    if marker.beamwidth:
        wanted = [float(v) for v in marker.levels_db]
        for level, bw in m.beamwidths.items():
            if bw.width is None or level not in wanted:
                continue
            y = m.peak_value - level
            artists.append(ax.hlines(y, bw.left, bw.right, colors=color, linewidth=1.2, zorder=4))
            artists.append(ax.scatter([bw.left, bw.right], [y, y], marker='|', s=60,
                                      color=color, zorder=5))
            if text:
                name = "HPBW" if level == 3.0 else f"BW{level:g}dB"
                artists.append(ax.annotate(f"{name} {bw.width:.1f}°", ((bw.left + bw.right) / 2, y),
                                           xytext=(0, -10), textcoords='offset points',
                                           ha='center', fontsize=fontsize, color=color, zorder=6))
    if marker.sidelobe and m.sidelobe_level is not None:
        y = m.peak_value + m.sidelobe_level
        artists.append(ax.scatter([m.sidelobe_theta], [y], marker='v', s=40, color=color,
                                  zorder=5, edgecolor='white', linewidth=0.6))
        if text:
            artists.append(ax.annotate(f"SLL {m.sidelobe_level:+.1f} dB", (m.sidelobe_theta, y),
                                       xytext=(4, 4), textcoords='offset points',
                                       fontsize=fontsize, color=color, zorder=6))
    if marker.nulls:
        for angle in (m.null_left, m.null_right):
            if angle is None:
                continue
            artists.append(ax.scatter([angle], [m.peak_value + (m.null_depth or 0.0)], marker='^',
                                      s=30, color=color, zorder=5, edgecolor='white', linewidth=0.6))
    return artists
