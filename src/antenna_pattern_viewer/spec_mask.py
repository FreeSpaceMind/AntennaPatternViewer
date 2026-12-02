"""
Specification masks for 1D plots, against theta or against frequency.

A mask is a piecewise-linear limit in (x, value): an *upper* mask the trace
must stay below (a sidelobe envelope), or a *lower* mask it must stay above
(a minimum gain over the coverage, or over the band). ``axis`` says what x
is: theta in degrees (the default, and every mask saved before masks had
an axis) or frequency, stored in Hz and drawn and typed in the plot's
frequency unit (units.py). A mask is drawn only on plots against its axis.
Mask sets saved when frequency points were MHz load converted. Masks come from a CSV file with two columns, x and value, or from
points typed into the mask dialog. A theta mask can be mirrored about
theta = 0 so only one side needs defining.

Masks are drawn as a shaded region with a boundary line built from
collections, not Line2D, so the data export, the Series table, markers and
cursors do not see them. Their legend entries are added by the style
module's legend rebuild, which picks up labelled collections.
"""
from __future__ import annotations

import csv
import json
from dataclasses import dataclass, field, asdict, fields
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np

MASK_KINDS = ('upper', 'lower')
MASK_AXES = {'theta': 'Theta (deg)', 'frequency': 'Frequency'}
X_TEXT = {'theta': ('θ', '°'), 'frequency': ('f', ' MHz')}
CSV_UNITS = {'hz': 1.0, 'khz': 1e3, 'mhz': 1e6, 'ghz': 1e9}


def axis_title(axis: str) -> str:
    """'Theta (deg)' or 'Frequency (GHz)' in the current unit."""
    if axis == 'frequency':
        from .units import freq_axis_label
        return freq_axis_label()
    return MASK_AXES.get(axis, axis)


def display_scale(axis: str) -> float:
    """Stored x per displayed x: Hz per frequency unit, or 1 for theta."""
    if axis == 'frequency':
        from .units import freq_scale
        return freq_scale()
    return 1.0
DEFAULT_COLORS = ['#d62728', '#ff7f0e', '#9467bd', '#8c564b']


@dataclass
class SpecMask:
    name: str = 'Mask'
    kind: str = 'upper'                    # 'upper': trace must stay below; 'lower': above
    points: List[Tuple[float, float]] = field(default_factory=list)   # (x, value)
    mirror: bool = False                   # mirror the points about theta = 0 (theta masks)
    color: str = DEFAULT_COLORS[0]
    visible: bool = True
    axis: str = 'theta'                    # a MASK_AXES key: what the x of the points is

    # ---- geometry ------------------------------------------------------
    def curve(self, scale: float = 1.0) -> Tuple[np.ndarray, np.ndarray]:
        """
        The mask as sorted x and value arrays, mirrored if asked; x is
        divided by ``scale`` (Hz per displayed unit for a frequency mask).
        """
        pts = [(float(t), float(v)) for t, v in self.points]
        if self.mirror and self.axis == 'theta':
            pts += [(-t, v) for t, v in pts if t != 0.0]
        if not pts:
            return np.array([]), np.array([])
        pts.sort()
        theta = np.array([p[0] for p in pts]) / float(scale)
        value = np.array([p[1] for p in pts])
        # Duplicate theta (a vertical step) is kept as-is; interpolation
        # below handles it by taking the later value.
        return theta, value

    def evaluate(self, theta, scale: float = 1.0) -> np.ndarray:
        """The mask value at x ``theta`` (displayed units); NaN outside the mask's span."""
        mask_theta, mask_value = self.curve(scale)
        theta = np.asarray(theta, dtype=float)
        if mask_theta.size == 0:
            return np.full(theta.shape, np.nan)
        out = np.interp(theta, mask_theta, mask_value)
        out[(theta < mask_theta[0]) | (theta > mask_theta[-1])] = np.nan
        return out

    def violation(self, theta, values, scale: float = 1.0) -> Optional[Tuple[float, float]]:
        """
        Worst violation of the mask by a trace: (margin_db, theta) where
        margin is how far the trace crosses the limit (positive = violated).
        None when the trace never crosses inside the mask span.
        """
        limit = self.evaluate(theta, scale)
        values = np.asarray(values, dtype=float)
        with np.errstate(invalid='ignore'):
            excess = (values - limit) if self.kind == 'upper' else (limit - values)
        ok = np.isfinite(excess)
        if not ok.any():
            return None
        i = int(np.nanargmax(np.where(ok, excess, -np.inf)))
        if excess[i] <= 0:
            return None
        return float(excess[i]), float(np.asarray(theta, dtype=float)[i])

    def margin(self, theta, values, scale: float = 1.0) -> Optional[float]:
        """Smallest clearance to the mask (negative when violated), or None."""
        limit = self.evaluate(theta, scale)
        values = np.asarray(values, dtype=float)
        with np.errstate(invalid='ignore'):
            clearance = (limit - values) if self.kind == 'upper' else (values - limit)
        ok = np.isfinite(clearance)
        return float(np.min(clearance[ok])) if ok.any() else None

    # ---- serialisation -------------------------------------------------
    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data['points'] = [[float(t), float(v)] for t, v in self.points]
        if self.axis == 'frequency':
            data['x_unit'] = 'Hz'
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'SpecMask':
        known = {f.name for f in fields(cls)}
        clean = {k: v for k, v in (data or {}).items() if k in known}
        clean['points'] = [(float(p[0]), float(p[1])) for p in clean.get('points', [])]
        if clean.get('kind') not in MASK_KINDS:
            clean['kind'] = 'upper'
        if clean.get('axis') not in MASK_AXES:
            clean['axis'] = 'theta'
        if clean['axis'] == 'frequency' and (data or {}).get('x_unit') != 'Hz':
            # Saved when frequency masks were in MHz
            clean['points'] = [(t * 1e6, v) for t, v in clean['points']]
        return cls(**clean)


# ---------------------------------------------------------------- CSV I/O

def read_mask_csv(path, name: Optional[str] = None, kind: str = 'upper',
                  mirror: bool = False, axis: str = 'theta', unit: str = 'MHz') -> SpecMask:
    """
    Read a mask from a CSV/whitespace file with columns x, value: theta in
    degrees, or a frequency for ``axis='frequency'``, in ``unit`` (Hz, kHz,
    MHz or GHz) unless the header names one (e.g. ``frequency_ghz``).

    A header line is skipped if its first field is not numeric. Comment
    lines starting with '#' are ignored. Commas, semicolons, tabs and
    spaces all separate columns.
    """
    path = Path(path)
    points: List[Tuple[float, float]] = []
    factor = CSV_UNITS.get(str(unit).lower(), 1e6)
    with open(path, 'r', encoding='utf-8-sig', newline='') as handle:
        for raw in handle:
            line = raw.strip()
            if not line or line.startswith('#'):
                continue
            for sep in (',', ';', '\t'):
                line = line.replace(sep, ' ')
            parts = line.split()
            if len(parts) < 2:
                continue
            try:
                points.append((float(parts[0]), float(parts[1])))
            except ValueError:
                if points:
                    raise ValueError(f"{path.name}: non-numeric row {raw.strip()!r}")
                head = parts[0].lower()
                for name_, f in sorted(CSV_UNITS.items(), key=lambda kv: -len(kv[0])):
                    if head.endswith(name_) or f"({name_})" in head or f"[{name_}]" in head:
                        factor = f
                        break
                continue            # header
    if len(points) < 2:
        raise ValueError(f"{path.name}: a mask needs at least two x, value rows")
    if axis == 'frequency':
        points = [(t * factor, v) for t, v in points]
    return SpecMask(name=name or path.stem, kind=kind, points=points, mirror=mirror, axis=axis)


def write_mask_csv(mask: SpecMask, path, unit: str = 'MHz') -> None:
    """Write x, value; a frequency mask's x in ``unit``, named in the header."""
    factor = CSV_UNITS.get(str(unit).lower(), 1e6) if mask.axis == 'frequency' else 1.0
    with open(path, 'w', encoding='utf-8', newline='') as handle:
        writer = csv.writer(handle)
        writer.writerow([f"frequency_{unit.lower()}" if mask.axis == 'frequency' else 'theta_deg',
                         'value'])
        for theta, value in mask.points:
            writer.writerow([theta / factor, value])


def masks_to_json(masks: Sequence[SpecMask]) -> str:
    return json.dumps([m.to_dict() for m in masks], indent=2)


def masks_from_json(text: str) -> List[SpecMask]:
    return [SpecMask.from_dict(item) for item in json.loads(text)]


# ---------------------------------------------------------------- drawing

def draw_masks(ax, masks: Sequence[SpecMask], alpha=0.15, scale: float = 1.0) -> List:
    """
    Draw every visible mask on ``ax`` and return the artists.

    The shaded side is the forbidden side: above an upper mask, below a
    lower one. The boundary is a LineCollection carrying the legend label.
    """
    from matplotlib.collections import LineCollection

    artists = []
    if ax is None or hasattr(ax, 'set_theta_zero_location'):
        return artists
    ymin, ymax = ax.get_ylim()
    xlim = ax.get_xlim()
    for mask in masks:
        if not mask.visible:
            continue
        theta, value = mask.curve(scale)
        if theta.size < 2:
            continue
        fill_to = ymax if mask.kind == 'upper' else ymin
        artists.append(ax.fill_between(theta, value, fill_to, color=mask.color, alpha=alpha,
                                       linewidth=0, zorder=1, label='_mask_fill'))
        segments = [np.column_stack([theta, value])]
        boundary = LineCollection(segments, colors=[mask.color], linewidths=1.5,
                                  linestyles='--', zorder=3,
                                  label=f"{mask.name} ({'max' if mask.kind == 'upper' else 'min'})")
        ax.add_collection(boundary)
        artists.append(boundary)
    ax.set_ylim(ymin, ymax)          # the fill must not stretch the axes
    ax.set_xlim(xlim)
    return artists


def masks_for_axis(masks: Sequence[SpecMask], x_axis: str) -> List[SpecMask]:
    """The masks drawn on a plot against ``x_axis``."""
    return [m for m in masks if m.axis == x_axis]


def mask_report(masks: Sequence[SpecMask], traces, x_axis: str = 'theta',
                scale: float = 1.0) -> List[str]:
    """
    One line per (mask, trace) pair that violates, plus a pass line per
    mask that nothing violates. ``traces`` is a sequence of
    (label, theta, values).
    """
    lines = []
    for mask in masks:
        if not mask.visible:
            continue
        hits = []
        for label, theta, values in traces:
            worst = mask.violation(theta, values, scale)
            if worst is not None:
                symbol, unit = X_TEXT.get(x_axis, X_TEXT['theta'])
                if x_axis == 'frequency':
                    from .units import frequency_unit
                    unit = f" {frequency_unit()}"
                hits.append(f"{label} by {worst[0]:.2f} dB at {symbol}={worst[1]:.1f}{unit}")
        if hits:
            lines.append(f"Mask '{mask.name}' violated: " + "; ".join(hits))
        else:
            margins = [m for m in (mask.margin(t, v, scale) for _l, t, v in traces) if m is not None]
            if margins:
                lines.append(f"Mask '{mask.name}' passed, margin {min(margins):.2f} dB")
    return lines
