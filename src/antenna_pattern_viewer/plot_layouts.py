"""
Plot layouts beyond the single 1D cut and the 2D polar image:

- ``plot_polar_cut``: a true polar line plot of one or more cuts, angle
  = theta, radius = value (dB with a dynamic-range floor).
- ``plot_amplitude_phase``: gain over phase in two stacked axes that share
  theta.
- ``plot_small_multiples``: one panel per frequency, shared axes.
- ``plot_frequency_sweep``: a pattern metric (peak or boresight gain, HPBW,
  first sidelobe, squint, boresight XPD) against frequency, one trace per
  phi cut.

Amplitude + phase and small multiples take ``x_axis``: against theta they
show cuts; against frequency they show the response in the selected
(theta, phi) directions, small multiples then giving one panel per phi.

They reuse plot_pattern_cut and the pattern markers analysis so a cut looks
the same wherever it appears.
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

import numpy as np
from matplotlib.figure import Figure

from farfield_spherical import FarFieldSpherical, find_nearest

from .pattern_markers import analyze_cut
from .plotting import _component_values, _line_colors, finish_layout, plot_pattern_cut
from .units import freq_axis_label, freq_scale, freq_text

SWEEP_METRICS: Dict[str, str] = {
    'peak_gain': 'Peak gain (dBi)',
    'boresight_gain': 'Boresight gain (dBi)',
    'hpbw': 'Half-power beamwidth (deg)',
    'sidelobe_level': 'First sidelobe level (dB)',
    'squint': 'Peak angle (deg)',
    'xpd_boresight': 'Boresight XPD (dB)',
    'null_depth': 'First null depth (dB)',
}


def _phi_indices(pattern, phi) -> List[int]:
    if phi is None:
        return list(range(len(pattern.phi_angles)))
    wanted = np.atleast_1d(np.asarray(phi, dtype=float))
    seen, indices = set(), []
    for value in wanted:
        _val, idx = find_nearest(pattern.phi_angles, value)
        if idx not in seen:
            seen.add(idx)
            indices.append(int(idx))
    return indices


def _freq_indices(pattern, frequencies) -> List[int]:
    if frequencies is None:
        return [0]
    wanted = np.atleast_1d(np.asarray(frequencies, dtype=float))
    seen, indices = set(), []
    for value in wanted:
        _val, idx = find_nearest(pattern.frequencies, value)
        if idx not in seen:
            seen.add(idx)
            indices.append(int(idx))
    return indices


# ---------------------------------------------------------------- polar cut

def plot_polar_cut(pattern: FarFieldSpherical, frequencies, phi, value_type='gain',
                   component='e_co', show_cross_pol=False, unwrap_phase=True,
                   normalize=False, ax=None, dynamic_range=40.0, colors=None,
                   title: Optional[str] = None):
    """
    Draw the selected cuts on a polar axes with theta as the angle.

    A sided pattern is converted to central on a copy so that each phi cut
    is a full great circle (theta -180..180) and the plot is a full ring;
    a phi at or above 180 selects the same circle as phi - 180. Boresight is
    at the top and positive theta runs clockwise. For gain the radial axis
    is dB from the peak down to ``dynamic_range`` below it.
    """
    if ax is None:
        fig = Figure(figsize=(7, 7))
        ax = fig.add_subplot(111, projection='polar')
    if not hasattr(ax, 'set_theta_zero_location'):
        raise ValueError("plot_polar_cut needs a polar axes")

    work = pattern
    theta = np.asarray(pattern.theta_angles, dtype=float)
    if theta.min() >= -0.5:                       # sided: close the circles
        work = pattern.copy()
        work.transform_coordinates('central')
    theta = np.asarray(work.theta_angles, dtype=float)

    # Map requested phi onto the central cut that contains it
    span = float(np.max(work.phi_angles)) - float(np.min(work.phi_angles))
    requested = np.atleast_1d(np.asarray(phi if phi is not None else work.phi_angles, dtype=float))
    if span < 190.0:                               # central phi covers 0..180
        requested = np.mod(requested, 180.0)
    phi_idx = _phi_indices(work, requested)
    freq_idx = _freq_indices(work, frequencies)

    main = component
    cross = 'e_cx' if component == 'e_co' else 'e_co'
    kind = value_type
    data_main = _component_values(work, main, kind, freq_idx, unwrap_phase)
    data_cross = (_component_values(work, cross, kind, freq_idx, unwrap_phase)
                  if show_cross_pol and kind != 'axial_ratio' else None)

    if normalize and kind == 'gain':
        peak = np.nanmax(data_main[freq_idx])
        data_main = data_main - peak
        if data_cross is not None:
            data_cross = data_cross - peak

    n_traces = len(freq_idx) * len(phi_idx)
    palette = _line_colors(colors, len(phi_idx) if len(freq_idx) == 1 else len(freq_idx))
    angle = np.radians(theta)
    for i, fi in enumerate(freq_idx):
        for j, pj in enumerate(phi_idx):
            color = palette[j if len(freq_idx) == 1 else i]
            phi_value = float(work.phi_angles[pj])
            if len(freq_idx) == 1:
                label = f"φ={phi_value:.1f}°"
            else:
                label = f"{freq_text(work.frequencies[fi])}, φ={phi_value:.1f}°"
            ax.plot(angle, data_main[fi, :, pj], '-', color=color, label=label)
            if data_cross is not None:
                ax.plot(angle, data_cross[fi, :, pj], ':', color=color, label=f"{label} (cross)")

    ax.set_theta_zero_location('N')
    ax.set_theta_direction(-1)
    grid_angles = np.arange(0, 360, 30)
    ax.set_thetagrids(grid_angles, labels=[f"{a if a <= 180 else a - 360:g}°" for a in grid_angles])

    finite = data_main[freq_idx][np.isfinite(data_main[freq_idx])]
    if kind == 'gain' and finite.size:
        top = float(np.ceil(finite.max() / 5.0) * 5.0)
        ax.set_rlim(top - dynamic_range, top)
        ax.set_rlabel_position(22.5)
        units = 'dB' if normalize else 'dBi'
        ax.set_title(title or f"Polar cut, {units}", pad=18)
    elif kind == 'phase':
        ax.set_title(title or "Polar cut, phase (deg)", pad=18)
    elif kind == 'group_delay':
        ax.set_title(title or "Polar cut, group delay (ns)", pad=18)
    else:
        ax.set_title(title or "Polar cut, axial ratio (dB)", pad=18)
    if n_traces:
        ax.legend(loc='lower left', bbox_to_anchor=(1.0, 0.0), fontsize=8)
    return ax


# ------------------------------------------------------- amplitude + phase

def plot_amplitude_phase(pattern, frequencies, phi, component='e_co', show_cross_pol=False,
                         unwrap_phase=True, normalize=False, fig=None, colors=None,
                         x_axis='theta', theta=None):
    """
    Gain over phase for the same traces, sharing the x axis (theta, or
    frequency in the directions ``theta`` x ``phi``).

    Returns (amplitude_axes, phase_axes).
    """
    if fig is None:
        fig = Figure(figsize=(10, 8))
    fig.clear()
    ax_amp, ax_phase = fig.subplots(2, 1, sharex=True, gridspec_kw={'height_ratios': [2, 1]})
    plot_pattern_cut(pattern, frequency=frequencies, phi=phi, show_cross_pol=show_cross_pol,
                     value_type='gain', component=component, ax=ax_amp,
                     unwrap_phase=unwrap_phase, normalize=normalize, colors=colors,
                     x_axis=x_axis, theta=theta)
    plot_pattern_cut(pattern, frequency=frequencies, phi=phi, show_cross_pol=show_cross_pol,
                     value_type='phase', component=component, ax=ax_phase,
                     unwrap_phase=unwrap_phase, normalize=False, colors=colors,
                     x_axis=x_axis, theta=theta)
    ax_amp.set_xlabel('')
    ax_phase.set_title('')
    legend = ax_phase.get_legend()
    if legend is not None:
        legend.remove()
    finish_layout(fig)
    return ax_amp, ax_phase


# ---------------------------------------------------------- small multiples

def plot_small_multiples(pattern, frequencies, phi, value_type='gain', component='e_co',
                         show_cross_pol=False, unwrap_phase=True, normalize=False,
                         fig=None, colors=None, ncols: Optional[int] = None,
                         x_axis='theta', theta=None):
    """
    Shared-axis panels, returned as the list of axes in order.

    Against theta: one panel per selected frequency, each showing the
    selected phi cuts. Against frequency: one panel per selected phi cut,
    each showing the response at the selected theta angles.
    """
    if fig is None:
        fig = Figure(figsize=(12, 8))
    fig.clear()
    if x_axis == 'frequency':
        panels = [float(pattern.phi_angles[j]) for j in _phi_indices(
            pattern, [0.0] if phi is None else phi)]
    else:
        panels = [float(pattern.frequencies[i]) for i in _freq_indices(pattern, frequencies)]
    n = max(len(panels), 1)
    ncols = ncols or int(math.ceil(math.sqrt(n)))
    nrows = int(math.ceil(n / ncols))
    axes = fig.subplots(nrows, ncols, sharex=True, sharey=True, squeeze=False)
    flat = list(axes.ravel())
    for k, ax in enumerate(flat):
        if k >= n:
            ax.set_visible(False)
            continue
        if x_axis == 'frequency':
            plot_pattern_cut(pattern, phi=panels[k], theta=theta, x_axis='frequency',
                             show_cross_pol=show_cross_pol, value_type=value_type,
                             component=component, ax=ax, unwrap_phase=unwrap_phase,
                             normalize=normalize, colors=colors, title=f"φ={panels[k]:.1f}°")
        else:
            frequency = panels[k]
            plot_pattern_cut(pattern, frequency=frequency, phi=phi, show_cross_pol=show_cross_pol,
                             value_type=value_type, component=component, ax=ax,
                             unwrap_phase=unwrap_phase, normalize=normalize, colors=colors,
                             title=f"{freq_text(frequency)}")
        ax.title.set_fontsize(10)
        if k != 0 and ax.get_legend() is not None:
            ax.get_legend().remove()
        ax.label_outer()
    used = flat[:n]
    finish_layout(fig)
    return used


# --------------------------------------------------------- frequency sweep

def sweep_metrics(pattern, phi, component='e_co') -> Dict[str, np.ndarray]:
    """
    Every sweep metric for the selected phi cuts, as arrays shaped
    (n_frequency, n_phi). Values that do not exist (no sidelobe) are NaN.
    """
    phi_idx = _phi_indices(pattern, phi)
    n_freq = len(pattern.frequencies)
    cross = 'e_cx' if component == 'e_co' else 'e_co'
    all_idx = list(range(n_freq))
    main = _component_values(pattern, component, 'gain', all_idx)
    cx = _component_values(pattern, cross, 'gain', all_idx)
    out = {key: np.full((n_freq, len(phi_idx)), np.nan) for key in SWEEP_METRICS}
    for fi in range(n_freq):
        for j, pj in enumerate(phi_idx):
            theta = np.asarray(pattern.get_theta_for_phi(pj) if hasattr(pattern, 'get_theta_for_phi')
                               else pattern.theta_angles, dtype=float)
            values = main[fi, :, pj]
            analysis = analyze_cut(theta, values)
            if analysis is None:
                continue
            out['peak_gain'][fi, j] = analysis.peak_value
            out['squint'][fi, j] = analysis.peak_theta
            if analysis.hpbw is not None:
                out['hpbw'][fi, j] = analysis.hpbw
            if analysis.sidelobe_level is not None:
                out['sidelobe_level'][fi, j] = analysis.sidelobe_level
            if analysis.null_depth is not None:
                out['null_depth'][fi, j] = analysis.null_depth
            i0 = int(np.argmin(np.abs(theta)))
            out['boresight_gain'][fi, j] = values[i0]
            xpd = values[i0] - cx[fi, i0, pj]
            out['xpd_boresight'][fi, j] = xpd if np.isfinite(xpd) else np.nan
    return out


# Whole-pattern metrics: one value per frequency for the pattern as a whole,
# grouped by what they are for (METRIC_CATEGORIES)
POINTING_METRICS: Dict[str, str] = {
    'peak_direction': 'Beam direction, azimuth and elevation (deg)',
    'pointing_error': 'Pointing error from the target (deg)',
    'pattern_squint': 'Squint between patterns (deg)',
    'xpd_contour': 'Worst XPD within the contour (dB)',
}
GAIN_METRICS: Dict[str, str] = {
    'directivity': 'Peak directivity (dBi)',
    'peak_gain_total': 'Peak gain, total field (dBi)',
    'radiation_efficiency': 'Radiation efficiency (%)',
    'reflector_aperture_efficiency': 'Aperture efficiency, G / (πD/λ)² (%)',
    'main_beam_efficiency': 'Main-beam efficiency (%)',
}
FEED_LABELS: Dict[str, str] = {
    'feed_efficiencies': 'Feed efficiencies, all five (%)',
    'aperture_efficiency': 'Predicted aperture efficiency (%)',
    'spillover_efficiency': 'Spillover efficiency (%)',
    'taper_efficiency': 'Taper efficiency (%)',
    'phase_efficiency': 'Phase efficiency (%)',
    'polarization_efficiency': 'Polarization efficiency (%)',
}
COVERAGE_LABELS: Dict[str, str] = {
    'coverage_min_gain': 'Minimum gain over region (dBi)',
    'coverage_mean_gain': 'Mean gain over region (dBi)',
    'coverage_fraction': 'Region at or above threshold (%)',
}
PATTERN_METRICS: Dict[str, str] = {**POINTING_METRICS, **GAIN_METRICS, **FEED_LABELS,
                                   **COVERAGE_LABELS}
FEED_METRICS = tuple(FEED_LABELS)
COVERAGE_METRICS = tuple(COVERAGE_LABELS)
ALL_METRICS: Dict[str, str] = {**SWEEP_METRICS, **PATTERN_METRICS}

# key: (title, what it is for, metrics). The View panel shows the title in
# its Category list and the purpose under it.
METRIC_CATEGORIES = {
    'beam_shape': ("Beam shape (per φ cut)",
                   "Read from each selected φ cut, one trace per cut: beamwidth, sidelobes, "
                   "nulls, peak angle, boresight values. Any antenna.",
                   SWEEP_METRICS),
    'pointing': ("Beam pointing & polarization",
                 "Where the beam points and how pure its polarization is, from the whole "
                 "sphere (the peak is refined between samples). Any antenna; made for "
                 "high-gain reflectors whose beam is not at θ = 0.",
                 POINTING_METRICS),
    'gain': ("Gain & efficiency",
             "How much gain the antenna achieves and where its power goes. Radiation and "
             "aperture efficiency need a file holding calibrated gain. Aperture efficiency "
             "is the figure for a reflector's (or any aperture antenna's) own pattern.",
             GAIN_METRICS),
    'feed': ("Feed illumination",
             "For a feed's own pattern: predicts how well it would illuminate a prime-focus "
             "paraboloid of half-angle θ₀. Not for a reflector's far field: use Gain & "
             "efficiency → Aperture efficiency for that.",
             FEED_LABELS),
    'coverage': ("Coverage",
                 "Gain statistics over the coverage region set in Metric Settings.",
                 COVERAGE_LABELS),
}


def metric_category(metric: str) -> str:
    """The METRIC_CATEGORIES key a metric belongs to."""
    for key, (_title, _purpose, metrics) in METRIC_CATEGORIES.items():
        if metric in metrics:
            return key
    return 'beam_shape'


DEFAULT_OPTIONS = {
    'reflector_half_angle': 60.0,       # degrees, for the feed efficiencies
    'coverage_region': None,            # farfield_spherical region dict; None = 20 deg cone
    'coverage_threshold': 0.0,          # dBi, for coverage_fraction
    'reflector_diameter': 1.0,          # metres, for the aperture efficiency
    'target_theta': 0.0,                # degrees, for the pointing error
    'target_phi': 0.0,
    'xpd_contour_db': 1.0,              # dB below the co-pol peak, for the XPD contour
    'main_beam_half_angle': 0.0,        # degrees; 0 = the first-null cone
}


def _options(options) -> dict:
    merged = dict(DEFAULT_OPTIONS)
    merged.update({k: v for k, v in (options or {}).items() if v is not None})
    return merged


def pattern_metric(pattern, metric: str, component: str = 'e_co', options=None):
    """
    A whole-pattern metric against frequency, as a list of (name, values)
    series (one, or the five feed efficiencies for 'feed_efficiencies').
    Efficiencies are in percent. ``options``: see DEFAULT_OPTIONS.
    """
    import farfield_spherical as ffs

    opts = _options(options)
    if metric == 'directivity':
        return [('Directivity', ffs.peak_directivity(pattern))]
    if metric == 'peak_gain_total':
        return [('Peak gain', ffs.peak_gain_total(pattern))]
    if metric == 'radiation_efficiency':
        return [('Radiation efficiency', 100.0 * ffs.radiation_efficiency(pattern))]
    if metric in FEED_METRICS:
        eff = ffs.feed_efficiencies(pattern, float(opts['reflector_half_angle']))
        names = (ffs.EFFICIENCY_NAMES if metric == 'feed_efficiencies'
                 else (metric[:-len('_efficiency')],))
        return [(name.capitalize(), 100.0 * getattr(eff, name)) for name in names]
    if metric == 'peak_direction':
        beam = ffs.peak_direction(pattern, component)
        return [('Azimuth', beam.azimuth), ('Elevation', beam.elevation)]
    if metric == 'pointing_error':
        return [('Pointing error', ffs.pointing_error(pattern, float(opts['target_theta']),
                                                      float(opts['target_phi']), component))]
    if metric == 'xpd_contour':
        result = ffs.xpd_within_contour(pattern, float(opts['xpd_contour_db']))
        return [('Worst XPD', result.worst_xpd)]
    if metric == 'reflector_aperture_efficiency':
        return [('Aperture efficiency',
                 100.0 * ffs.aperture_efficiency(pattern, float(opts['reflector_diameter'])))]
    if metric == 'main_beam_efficiency':
        cone = float(opts['main_beam_half_angle'] or 0.0)
        result = ffs.main_beam_efficiency(pattern, cone if cone > 0 else None)
        return [('Main-beam efficiency', 100.0 * result.efficiency)]
    if metric == 'pattern_squint':
        raise ValueError("Squint between patterns compares the active pattern with the "
                         "patterns ticked for comparison: tick one in the pattern list (for "
                         "example the measurement with the other polarization)")
    if metric in COVERAGE_METRICS:
        region = ffs.region_from_dict(opts['coverage_region'])
        stats = ffs.coverage_statistics(pattern, region, component,
                                        threshold=float(opts['coverage_threshold']))
        if metric == 'coverage_min_gain':
            return [('Minimum', stats.min_gain)]
        if metric == 'coverage_mean_gain':
            return [('Mean', stats.mean_gain)]
        return [(f"≥ {stats.threshold:g} dBi", 100.0 * stats.fraction_above)]
    raise ValueError(f"Unknown pattern metric {metric!r}")


def _metric_title(metric: str, options) -> str:
    opts = _options(options)
    title = f"{ALL_METRICS[metric]} vs frequency"
    if metric in FEED_METRICS:
        title += f" (θ₀ = {float(opts['reflector_half_angle']):g}°)"
    elif metric == 'reflector_aperture_efficiency':
        title += f" (D = {float(opts['reflector_diameter']):g} m)"
    elif metric == 'pointing_error':
        title += (f" (target θ = {float(opts['target_theta']):g}°, "
                  f"φ = {float(opts['target_phi']):g}°)")
    elif metric == 'xpd_contour':
        title += f" (−{abs(float(opts['xpd_contour_db'])):g} dB contour)"
    elif metric == 'main_beam_efficiency':
        cone = float(opts['main_beam_half_angle'] or 0.0)
        title += f" (cone {cone:g}°)" if cone > 0 else " (first-null cone)"
    elif metric in COVERAGE_METRICS:
        import farfield_spherical as ffs
        title += f"\nRegion: {ffs.region_from_dict(opts['coverage_region']).describe()}"
    return title


LINESTYLES = ['-', '--', ':', '-.']


def plot_metric_sweep(patterns, labels, phi=None, metric='peak_gain', component='e_co',
                      options=None, ax=None, colors=None, title: Optional[str] = None):
    """
    A metric against frequency for one or more patterns.

    Cut metrics (SWEEP_METRICS) give one trace per phi cut; whole-pattern
    metrics (PATTERN_METRICS) one per pattern, or one per efficiency for
    'feed_efficiencies'. With several patterns each has its own colour
    (and, for the feed efficiencies, its own line style).
    """
    from .plotting import set_trace_name

    if metric not in ALL_METRICS:
        raise ValueError(f"Unknown sweep metric {metric!r}; choose from {list(ALL_METRICS)}")
    if ax is None:
        ax = Figure(figsize=(10, 6)).add_subplot(111)
    multi = len(patterns) > 1
    if metric == 'pattern_squint':
        # Inherently between patterns: the active one against each other
        if len(patterns) < 2:
            pattern_metric(patterns[0], metric, component, options)     # raises the reason
        import farfield_spherical as ffs
        palette = _line_colors(colors, len(patterns))
        for k in range(1, len(patterns)):
            freqs, squint = ffs.beam_squint(patterns[0], patterns[k], component)
            label = f"{labels[0]} vs {labels[k]}"
            line = ax.plot(freqs / freq_scale(), squint, 'o-', color=palette[k], markersize=4,
                           label=label, gid=labels[k])[0]
            set_trace_name(line, label)
        patterns = []                  # drawn; skip the per-pattern loop
    for k, (pattern, name) in enumerate(zip(patterns, labels)):
        x = np.asarray(pattern.frequencies, dtype=float) / freq_scale()
        if metric in SWEEP_METRICS:
            phi_idx = _phi_indices(pattern, phi)
            data = sweep_metrics(pattern, phi, component)[metric]
            palette = _line_colors(colors, len(patterns) if multi else len(phi_idx))
            for j, pj in enumerate(phi_idx):
                cut = f"φ={float(pattern.phi_angles[pj]):.1f}°"
                label = f"{name}, {cut}" if multi else cut
                line = ax.plot(x, data[:, j], 'o', color=palette[k if multi else j], markersize=4,
                               linestyle=LINESTYLES[j % len(LINESTYLES)] if multi else '-',
                               label=label, gid=name)[0]
                set_trace_name(line, label)
            continue
        series = pattern_metric(pattern, metric, component, options)
        # Several quantities per pattern: one colour per quantity (the
        # pattern colours would collide), one line style per pattern
        palette = (_line_colors(None if multi else colors, len(series)) if len(series) > 1
                   else _line_colors(colors, len(patterns)))
        for j, (quantity, values) in enumerate(series):
            if len(series) > 1:
                color, style = palette[j], LINESTYLES[k % len(LINESTYLES)]
                label = f"{name}: {quantity}" if multi else quantity
            else:
                color, style = palette[k], '-'
                label = name if multi else quantity
            line = ax.plot(x, values, 'o', linestyle=style, color=color, markersize=4,
                           label=label, gid=name)[0]
            set_trace_name(line, label)
    ax.set_xlabel(freq_axis_label())
    ax.set_ylabel(ALL_METRICS[metric])
    shown_title = title or _metric_title(metric, options)
    if title is None and metric in ('reflector_aperture_efficiency', 'radiation_efficiency'):
        values = np.concatenate([np.asarray(l.get_ydata(), float) for l in ax.get_lines()] or [[]])
        if values.size and np.nanmax(values) > 100.0:
            check = ("the diameter and the gain calibration"
                     if metric == 'reflector_aperture_efficiency' else "the gain calibration")
            shown_title += f"\nAbove 100 %: check {check}"
    ax.set_title(shown_title)
    ax.grid(True, alpha=0.3)
    if ax.get_lines():
        ax.legend(loc='best')
    return ax


def plot_frequency_sweep(pattern, phi, metric='peak_gain', component='e_co', ax=None,
                         colors=None, title: Optional[str] = None, options=None,
                         pattern_name: Optional[str] = None):
    """One pattern's metric against frequency (see plot_metric_sweep)."""
    return plot_metric_sweep([pattern], [pattern_name or 'Pattern'], phi, metric, component,
                             options, ax=ax, colors=colors, title=title)


# ------------------------------------------------------ coverage distribution

def plot_coverage_ccdf(patterns, labels, frequencies=None, component='e_co', options=None,
                       ax=None, colors=None, title: Optional[str] = None):
    """
    The coverage curve: the percentage of the coverage region with gain at
    or above each level, one trace per selected frequency (and pattern).
    """
    import farfield_spherical as ffs
    from .plotting import comparison_style, set_trace_name

    if ax is None:
        ax = Figure(figsize=(10, 6)).add_subplot(111)
    region = ffs.region_from_dict(_options(options)['coverage_region'])
    multi = len(patterns) > 1
    legend = []
    for k, (pattern, name) in enumerate(zip(patterns, labels)):
        freq_idx = _freq_indices(pattern, frequencies)
        palette = _line_colors(colors, len(patterns) if multi else len(freq_idx))
        for j, fi in enumerate(freq_idx):
            f = float(pattern.frequencies[fi])
            levels, fraction = ffs.gain_ccdf(pattern, region, f, component)
            where = f"{freq_text(f)}"
            trace = f"{name}: {where}" if multi else where
            several = multi and len(freq_idx) > 1
            label = (f"{name}, {where}" if several else name) if multi else where
            if multi and not several and j > 0:
                label = '_nolegend_'
            # With several patterns: colour per pattern, line style per frequency
            line = ax.step(levels, 100.0 * fraction, where='post',
                           color=palette[k if multi else j], label=label, gid=name,
                           linestyle=comparison_style(j) if several else '-')[0]
            set_trace_name(line, trace)
    comp = {'e_co': 'co-pol', 'e_cx': 'cross-pol', 'e_theta': 'E-θ', 'e_phi': 'E-φ',
            'total': 'total'}.get(component, component)
    ax.set_xlabel(f'Gain, {comp} (dBi)')
    ax.set_ylabel('Region at or above gain (%)')
    ax.set_ylim(-2, 102)
    ax.set_title(title or f"Coverage: {region.describe()}")
    ax.grid(True, alpha=0.3)
    if ax.get_lines():
        ax.legend(loc='best')
    return ax
