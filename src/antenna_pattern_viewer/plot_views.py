"""
The plot views the 2D plot tab can show, and what each one supports.

A view is a layout (a single line plot, amplitude over phase, small
multiples, ...) drawn against an independent variable, the *x axis*:

- ``theta``: the classic pattern cut. Traces are the selected
  frequencies x phi cuts, plotted against theta.
- ``frequency``: the response in fixed directions. Traces are the selected
  theta x phi directions, plotted against frequency. The metric sweep (cut
  metrics such as HPBW, and whole-pattern metrics such as directivity,
  feed efficiencies and coverage statistics) lives here too.
- ``gain``: the coverage distribution, the share of a coverage region at
  or above each gain level, one trace per selected frequency.

Every view has its own key. The key is what the ``plot_type`` view
parameter holds, and what plot styles, remembered axis limits and session
files are stored under, so a theta cut and a frequency response keep
separate titles, tick steps and limits. The theta keys are the ones the
viewer has always used, so existing styles and sessions load unchanged.

The flags say which plot-strip tools apply. The plot widget, the 2D plot
tab and the View panel all read them from here rather than keeping their
own lists of format names.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

X_AXES: Dict[str, str] = {'theta': 'Theta', 'frequency': 'Frequency', 'gain': 'Gain level'}

def x_axis_label(x_axis: str) -> str:
    """The axis label x values are drawn with (frequency follows units.py)."""
    if x_axis == 'frequency':
        from .units import freq_axis_label
        return freq_axis_label()
    return {'theta': 'Theta (degrees)', 'gain': 'Gain (dBi)'}.get(x_axis, x_axis)


@dataclass(frozen=True)
class PlotView:
    key: str                    # plot_type value; style, limit and session key
    name: str                   # shown in the View panel's Format combo
    x_axis: str                 # 'theta' or 'frequency'
    layout: str                 # 'cut', '2d_polar', 'polar_cut', 'amp_phase', 'small_multiples',
                                # 'sweep', 'ccdf'
    polar: bool = False         # draws on polar axes
    multi_axes: bool = False    # creates its own axes
    markers: bool = False       # the marker table (point, max/min, beam analysis on theta)
    cursors: bool = True        # data tips and A/B cursors
    masks: bool = False         # specification masks (each against theta or frequency)
    statistics: bool = False    # the Statistics group replaces the traces
    comparison: bool = False    # comparison patterns are overlaid

    @property
    def style_name(self) -> str:
        """Name for the Plot Style dialog, which must tell the two axes apart."""
        if self.x_axis == 'theta' or self.layout in ('cut', 'sweep'):
            return self.name
        return f"{self.name} (vs frequency)"


VIEWS: Dict[str, PlotView] = {view.key: view for view in (
    # --- against theta
    PlotView('1d_cut', '1D Cut', 'theta', 'cut',
             markers=True, masks=True, statistics=True, comparison=True),
    PlotView('2d_polar', '2D Map', 'theta', '2d_polar',
             polar=True, cursors=False, statistics=True),
    PlotView('polar_cut', 'Polar Cut', 'theta', 'polar_cut', polar=True, cursors=False),
    PlotView('amp_phase', 'Amplitude + Phase', 'theta', 'amp_phase',
             multi_axes=True, markers=True, masks=True),
    PlotView('small_multiples', 'Small Multiples', 'theta', 'small_multiples',
             multi_axes=True, markers=True, masks=True),
    # --- against frequency
    PlotView('freq_cut', 'Frequency Response', 'frequency', 'cut',
             markers=True, masks=True, statistics=True, comparison=True),
    PlotView('freq_amp_phase', 'Amplitude + Phase', 'frequency', 'amp_phase',
             multi_axes=True, markers=True, masks=True),
    PlotView('freq_small_multiples', 'Small Multiples', 'frequency', 'small_multiples',
             multi_axes=True, markers=True, masks=True),
    PlotView('sweep', 'Metrics', 'frequency', 'sweep', markers=True, comparison=True),
    # --- against gain level
    PlotView('coverage_ccdf', 'Coverage Distribution', 'gain', 'ccdf',
             markers=True, comparison=True),
)}

DEFAULT_VIEW: Dict[str, str] = {'theta': '1d_cut', 'frequency': 'freq_cut',
                                'gain': 'coverage_ccdf'}


def get_view(key: Optional[str]) -> PlotView:
    """The view for a plot_type key; unknown keys fall back to the 1D cut."""
    return VIEWS.get(key or '1d_cut', VIEWS['1d_cut'])


def views_for_axis(x_axis: str) -> List[PlotView]:
    """The views drawn against ``x_axis``, in menu order."""
    return [view for view in VIEWS.values() if view.x_axis == x_axis]


def x_axis_of(key: Optional[str]) -> str:
    return get_view(key).x_axis


def view_for(x_axis: str, layout: str) -> Optional[PlotView]:
    """The view with ``layout`` on ``x_axis`` (switching axes keeps the layout)."""
    for view in VIEWS.values():
        if view.x_axis == x_axis and view.layout == layout:
            return view
    return None
