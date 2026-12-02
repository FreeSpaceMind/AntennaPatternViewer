"""
The frequency unit plots are drawn in.

Frequencies are stored in Hz everywhere (patterns, marker positions, mask
points); only their display uses a unit, MHz or GHz. The viewer sets the
unit from the frequency selector (remembered between sessions); the
plotting functions read it, so scripts that never set it keep MHz.

Positions typed against frequency (marker positions, mask points) are
entered and shown in the current unit and converted to Hz when stored.
"""
from __future__ import annotations

FREQ_UNITS = {'MHz': 1e6, 'GHz': 1e9}
_state = {'unit': 'MHz'}


def frequency_unit() -> str:
    return _state['unit']


def set_frequency_unit(unit: str) -> None:
    if unit not in FREQ_UNITS:
        raise ValueError(f"Frequency unit must be one of {list(FREQ_UNITS)}, not {unit!r}")
    _state['unit'] = unit


def freq_scale() -> float:
    """Hz per display unit: divide Hz by this to draw."""
    return FREQ_UNITS[_state['unit']]


def to_display(hz):
    return hz / freq_scale()


def from_display(value):
    return value * freq_scale()


def freq_text(hz) -> str:
    """A frequency for labels: '8000.0 MHz' or '8 GHz'."""
    if _state['unit'] == 'GHz':
        return f"{float(hz) / 1e9:.6g} GHz"
    return f"{float(hz) / 1e6:.1f} MHz"


def freq_axis_label() -> str:
    return f"Frequency ({_state['unit']})"
