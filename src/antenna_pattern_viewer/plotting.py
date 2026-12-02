"""
Plotting functions for antenna radiation patterns.
"""
import numpy as np
import matplotlib.pyplot as plt
from typing import Optional, Union, List, Tuple, Literal, Any, Dict

from farfield_spherical import FarFieldSpherical, find_nearest
from .units import freq_axis_label, freq_scale, freq_text
import logging

logger = logging.getLogger(__name__)


def finish_layout(fig):
    """
    Tighten a figure that has no layout engine of its own.

    matplotlib's ``tight_layout()`` runs once and then leaves a placeholder
    engine behind, which silently switched off the tight engine the plot
    widget sets on its figure. A figure with a real engine re-lays itself
    out on every draw and must be left alone.
    """
    from matplotlib.layout_engine import PlaceHolderLayoutEngine

    engine = fig.get_layout_engine()
    if engine is None or isinstance(engine, PlaceHolderLayoutEngine):
        fig.tight_layout()


def _component_values(pattern, component, value_type, frequency_indices, unwrap_phase=True):
    """
    dB gain, phase in degrees, axial ratio (dB) or group delay (ns, from
    the phase slope across all frequencies) for the selected frequencies only.

    Returns an array shaped like the full (frequency, theta, phi) cube so that
    callers can keep indexing it with the pattern's own frequency indices, but
    only the selected frequency slabs are computed; the rest are NaN. The
    pattern accessors convert the whole cube (and unwrap phase over all of it)
    before the caller indexes down to one or two cuts, which dominates redraw
    time on a multi-frequency pattern.
    """
    from farfield_spherical.pattern_operations import unwrap_phase as _unwrap
    from farfield_spherical.polarization import polarization_tp2rl

    freq_idx = np.unique(np.asarray(frequency_indices, dtype=int))
    shape = pattern.data.e_theta.shape
    out = np.full(shape, np.nan, dtype=float)

    if value_type == 'axial_ratio':
        if pattern.polarization in ('rhcp', 'lhcp'):
            right = pattern.data.e_co.values if pattern.polarization == 'rhcp' else pattern.data.e_cx.values
            left = pattern.data.e_cx.values if pattern.polarization == 'rhcp' else pattern.data.e_co.values
            right, left = right[freq_idx], left[freq_idx]
        else:
            right, left = polarization_tp2rl(pattern.phi_angles,
                                             pattern.data.e_theta.values[freq_idx],
                                             pattern.data.e_phi.values[freq_idx])
        out[freq_idx] = _axial_ratio_db(right, left)
        return out

    if value_type == 'group_delay':
        from farfield_spherical import group_delay
        out[freq_idx] = group_delay(pattern, component)[freq_idx] * 1e9     # ns
        return out

    field = pattern.data[component].values[freq_idx]
    if value_type == 'phase':
        phase = np.angle(field)
        if unwrap_phase:
            phase = _unwrap(phase, axis=1)
        out[freq_idx] = np.degrees(phase)
    else:
        with np.errstate(divide='ignore'):
            out[freq_idx] = 20 * np.log10(np.abs(field))
    return out


def _line_colors(colors, count):
    """``count`` line colours: the caller's sequence cycled, or the tab10 default."""
    count = max(int(count), 1)
    if colors:
        colors = list(colors)
        return [colors[i % len(colors)] for i in range(count)]
    return list(plt.cm.tab10(np.linspace(0, 1, count)))


CROSS_COMPONENT = {'e_co': 'e_cx', 'e_cx': 'e_co', 'e_theta': 'e_phi', 'e_phi': 'e_theta'}

VALUE_TYPES = ('gain', 'phase', 'axial_ratio', 'group_delay')

# Line styles that tell apart the frequencies (or directions) of one pattern
# in a comparison, where colour already means the pattern
COMPARISON_STYLES = ['-', '--', '-.', ':', (0, (5, 1, 1, 1)), (0, (1, 1)),
                     (0, (3, 1, 1, 1, 1, 1))]


def comparison_style(index: int):
    return COMPARISON_STYLES[index % len(COMPARISON_STYLES)]
VALUE_LABELS = {'gain': 'Gain (dBi)', 'phase': 'Phase (degrees)', 'axial_ratio': 'Axial Ratio (dB)',
                'group_delay': 'Group Delay (ns)'}
VALUE_PREFIX = {'gain': 'Gain', 'phase': 'Phase', 'axial_ratio': 'AR', 'group_delay': 'Group Delay'}


def _axial_ratio_db(right, left):
    min_val = 1e-15
    r_mag = np.maximum(np.abs(right), min_val)
    l_mag = np.maximum(np.abs(left), min_val)
    return 20 * np.log10((r_mag + l_mag) / np.maximum(np.abs(r_mag - l_mag), min_val))


def set_trace_name(line, name: str) -> None:
    """
    Give a line a descriptive name that tools can address it by even when
    its legend label is hidden (comparison plots label one trace per
    pattern). Read back with trace_name().
    """
    line.apv_trace_name = str(name)


def trace_name(line) -> str:
    """The name cursors and markers use for a line: set_trace_name's, else its label."""
    name = getattr(line, 'apv_trace_name', None)
    if name:
        return name
    label = line.get_label() or ''
    return '' if label.startswith('_') else label


def _draw_contours(ax, x, y, data, absolute_levels):
    """Contour lines at the requested levels, labelled as entered (dB below peak or value)."""
    levels, values, relative = absolute_levels
    finite = np.isfinite(data)
    if not finite.any():
        return
    lo, hi = np.nanmin(data[finite]), np.nanmax(data[finite])
    keep = [(lv, v) for lv, v in zip(levels, values) if lo < v < hi]
    if not keep:
        return
    cs = ax.contour(x, y, np.ma.masked_invalid(data), levels=[v for _l, v in keep],
                    colors='black', linewidths=0.9)
    names = {v: (f"{lv:g} dB" if relative else f"{lv:g}") for lv, v in keep}
    ax.clabel(cs, fmt=lambda v: names.get(v, f"{v:g}"), fontsize=8, inline=True)


def _plot_map_cartesian(ax, fig_size, theta, phi, data, projection, value_type, cmap, vmin,
                        vmax, title, colorbar, units, cbar_label, absolute_levels, region,
                        extent=None):
    """The 2D map on Cartesian axes in a theta-phi, u-v or az/el projection."""
    from farfield_spherical import resample_to_projection
    from farfield_spherical.projections import azel_to_theta_phi, uv_to_theta_phi

    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size)
    else:
        fig = ax.figure
        if ax.name == 'polar':
            raise ValueError("A Cartesian map projection needs a plain (non-polar) axes")

    # Unique phi in [0, 360), as the sided grid may repeat 0 and 360
    phi_mod = np.mod(np.asarray(phi, float), 360.0)
    phi_u, idx = np.unique(np.round(phi_mod, 9), return_index=True)
    data = np.asarray(data, float)[:, idx]
    method = 'nearest' if value_type == 'phase' else 'linear'
    x, y, grid, x_label, y_label = resample_to_projection(
        theta, phi_u, data, projection, method=method,
        extent=extent if projection in ('uv', 'azel') else None)
    im = ax.pcolormesh(x, y, grid, cmap=cmap, vmin=vmin, vmax=vmax, shading='auto',
                       rasterized=True)
    if absolute_levels is not None:
        _draw_contours(ax, x, y, grid, absolute_levels)
    if region is not None:
        xx, yy = np.meshgrid(x, y)
        if projection == 'uv':
            t, p = uv_to_theta_phi(xx, yy)
        elif projection == 'azel':
            t, p = azel_to_theta_phi(xx, yy)
        else:
            t, p = yy, xx
        with np.errstate(invalid='ignore'):
            inside = np.where(np.isfinite(t), region.contains(np.nan_to_num(t), p), False)
        ax.contour(x, y, inside.astype(float), levels=[0.5], colors='white', linewidths=1.5,
                   linestyles='--')
    ax.set_xlabel(x_label)
    ax.set_ylabel(y_label)
    if projection in ('uv', 'azel'):
        ax.set_aspect('equal')
    ax.set_title(title)
    cbar = None
    if colorbar:
        cbar = fig.colorbar(im, ax=ax, shrink=0.8, pad=0.03, format='%.1f')
        cbar.set_label(cbar_label)
        cbar.ax.tick_params(labelsize=9)
    finish_layout(fig)
    return fig, cbar


def statistic_reduce(stack, value_type: str, statistic: str,
                     percentile_range: Tuple[float, float] = (25, 75)):
    """
    Reduce ``stack`` along its first axis to one statistic.

    Returns (values, name, is_spread). Mean and RMS of gain are taken on
    linear power and converted back to dB; median and percentiles are order
    statistics; 'std' and 'percentile' return a spread (sigma, or upper
    minus lower percentile) rather than a level.
    """
    stack = np.asarray(stack, dtype=float)
    with np.errstate(invalid='ignore', divide='ignore'):
        return _statistic_reduce(stack, value_type, statistic, percentile_range)


def _statistic_reduce(stack, value_type, statistic, percentile_range):
    if statistic == 'mean':
        if value_type == 'gain':
            with np.errstate(divide='ignore'):
                return 10.0 * np.log10(np.mean(10.0 ** (stack / 10.0), axis=0)), 'Mean', False
        return np.mean(stack, axis=0), 'Mean', False
    if statistic == 'rms':
        if value_type == 'gain':
            power = 10.0 ** (stack / 10.0)
            with np.errstate(divide='ignore'):
                return 10.0 * np.log10(np.sqrt(np.mean(power ** 2, axis=0))), 'RMS', False
        return np.sqrt(np.mean(stack ** 2, axis=0)), 'RMS', False
    if statistic == 'median':
        return np.median(stack, axis=0), 'Median', False
    if statistic == 'std':
        return np.std(stack, axis=0), 'Std dev of', True
    if statistic == 'percentile':
        lo, hi = percentile_range
        spread = np.percentile(stack, hi, axis=0) - np.percentile(stack, lo, axis=0)
        return spread, f"{lo:g}–{hi:g} percentile spread of", True
    raise ValueError(f"Invalid statistic: {statistic}")


def resolve_directions(pattern, theta, phi) -> List[Tuple[int, int, float, float]]:
    """
    Grid directions nearest to every requested (theta, phi) pair.

    Returns ``(theta_index, phi_index, theta, phi)`` tuples, phi-major in the
    order requested, without duplicates. Theta is matched within each phi
    cut's own grid, so patterns with per-cut theta sampling work too.
    ``theta=None`` means boresight; ``phi=None`` means the first cut.
    """
    thetas = [0.0] if theta is None else [float(t) for t in np.atleast_1d(theta)]
    phis = ([float(pattern.phi_angles[0])] if phi is None
            else [float(p) for p in np.atleast_1d(phi)])
    out, seen = [], set()
    for p in phis:
        phi_value, pj = find_nearest(pattern.phi_angles, p)
        cut_theta = np.asarray(pattern.get_theta_for_phi(int(pj)), dtype=float)
        for t in thetas:
            theta_value, ti = find_nearest(cut_theta, t)
            key = (int(ti), int(pj))
            if key not in seen:
                seen.add(key)
                out.append((int(ti), int(pj), float(theta_value), float(phi_value)))
    return out


def frequency_response(pattern, theta=None, phi=None, component: str = 'e_co',
                       value_type: str = 'gain', unwrap_phase: bool = True):
    """
    A pattern value against frequency in fixed directions.

    Args:
        pattern: FarFieldSpherical object
        theta, phi: angle or list of angles in degrees; every theta is taken
            in every phi cut, at the nearest grid point
        component: 'e_co', 'e_cx', 'e_theta' or 'e_phi' (ignored for axial ratio)
        value_type: 'gain' (dBi), 'phase' (degrees), 'axial_ratio' (dB) or
            'group_delay' (ns)
        unwrap_phase: unwrap the phase along frequency

    Returns:
        (frequencies_hz, [(theta, phi, values), ...]) with one values array of
        length n_frequency per direction, in resolve_directions() order.
    """
    from farfield_spherical.polarization import polarization_tp2rl

    directions = resolve_directions(pattern, theta, phi)
    series = []
    for ti, pj, theta_value, phi_value in directions:
        if value_type == 'axial_ratio':
            if pattern.polarization in ('rhcp', 'lhcp'):
                co = pattern.data.e_co.values[:, ti, pj]
                cx = pattern.data.e_cx.values[:, ti, pj]
                right, left = (co, cx) if pattern.polarization == 'rhcp' else (cx, co)
            else:
                right, left = polarization_tp2rl(float(pattern.phi_angles[pj]),
                                                 pattern.data.e_theta.values[:, ti, pj],
                                                 pattern.data.e_phi.values[:, ti, pj])
            values = _axial_ratio_db(right, left)
        elif value_type == 'group_delay':
            if len(pattern.frequencies) < 2:
                raise ValueError("Group delay needs at least two frequencies")
            phase = np.unwrap(np.angle(pattern.data[component].values[:, ti, pj]))
            values = -np.gradient(phase, np.asarray(pattern.frequencies, float)) / (2 * np.pi) * 1e9
        else:
            field = pattern.data[component].values[:, ti, pj]
            if value_type == 'phase':
                phase = np.angle(field)
                if unwrap_phase:
                    phase = np.unwrap(phase)
                values = np.degrees(phase)
            else:
                with np.errstate(divide='ignore'):
                    values = 20 * np.log10(np.abs(field))
        series.append((theta_value, phi_value, np.asarray(values, dtype=float)))
    return np.asarray(pattern.frequencies, dtype=float), series


def direction_label(theta: float, phi: float) -> str:
    return f"θ={theta:.1f}°, φ={phi:.1f}°"


def _plot_frequency_cut(pattern, theta, phi, show_cross_pol, value_type, unwrap_phase,
                        normalize, component, ax, title, colors, pattern_name):
    """plot_pattern_cut against frequency: one trace per (theta, phi) direction."""
    if value_type == 'axial_ratio':
        show_cross_pol = False
    main = component if component in CROSS_COMPONENT else 'e_co'
    freqs, co = frequency_response(pattern, theta, phi, main, value_type, unwrap_phase)
    cx = (frequency_response(pattern, theta, phi, CROSS_COMPONENT[main], value_type,
                             unwrap_phase)[1] if show_cross_pol else None)

    # Normalize: gain to the highest plotted co-pol value, phase to the first
    # trace's lowest frequency (the frequency-axis analogue of boresight)
    offset = 0.0
    if normalize and co:
        if value_type == 'gain':
            stacked = np.concatenate([s[2] for s in co])
            finite = stacked[np.isfinite(stacked)]
            offset = float(finite.max()) if finite.size else 0.0
        elif value_type == 'phase':
            offset = float(co[0][2][0])

    x = freqs / freq_scale()
    palette = _line_colors(colors, len(co))
    for k, (t, p, values) in enumerate(co):
        label = direction_label(t, p)
        ax.plot(x, values - offset, '-', color=palette[k], label=label, gid=pattern_name)
        if cx is not None:
            ax.plot(x, cx[k][2] - offset, ':', color=palette[k], label=f"{label} (cross)",
                    gid=pattern_name)

    ax.set_xlabel(freq_axis_label())
    ax.set_ylabel(VALUE_LABELS.get(value_type, VALUE_LABELS['gain']))
    if title is None:
        where = direction_label(co[0][0], co[0][1]) if len(co) == 1 else "Multiple Directions"
        title = f"Antenna {VALUE_PREFIX.get(value_type, 'Gain')} vs Frequency: {where}"
    ax.set_title(title)
    ax.grid(True)
    if co:
        ax.legend(loc='best')
    finish_layout(ax.figure)
    return ax.figure


def plot_pattern_cut(
    pattern: FarFieldSpherical,
    frequency: Optional[float] = None,
    phi: Optional[Union[float, List[float]]] = None,
    show_cross_pol: bool = True,
    value_type: Literal['gain', 'phase', 'axial_ratio'] = 'gain',
    unwrap_phase: bool = True,
    normalize: bool = False,
    component: str = 'e_co',
    ax: Optional[plt.Axes] = None,
    fig_size: Tuple[float, float] = (10, 6),
    title: Optional[str] = None,
    colors: Optional[List[Any]] = None,
    pattern_name: Optional[str] = None,
    x_axis: Literal['theta', 'frequency'] = 'theta',
    theta: Optional[Union[float, List[float]]] = None,
) -> plt.Figure:
    """
    Plot antenna pattern cuts with selectable value type.

    ``x_axis`` chooses the independent variable. ``'theta'`` (the default)
    draws one trace per selected frequency and phi cut against theta.
    ``'frequency'`` draws one trace per selected direction (every ``theta``
    in every ``phi`` cut) against frequency (in units.frequency_unit()), using every frequency in
    the pattern; ``frequency`` is then ignored and phase is unwrapped along
    frequency.

    ``pattern_name`` is stored as each line's gid, so tools that configure
    per pattern (markers) can tell whose trace a line is.

    ``colors`` optionally supplies the sequence of line colours (one per
    frequency when there are many lines, otherwise one per phi cut); it is
    cycled if shorter than needed. The default is matplotlib's tab10.
    
    Args:
        pattern: FarFieldSpherical object
        frequency: Specific frequency to plot in Hz, or None to use first frequency
        phi: Specific phi angle(s) to plot in degrees, or None to use all phi
        show_cross_pol: If True, plot both co-pol and cross-pol components (ignored for axial_ratio)
        value_type: Type of value to plot ('gain', 'phase', or 'axial_ratio')
        unwrap_phase: If True and value_type is 'phase', unwrap phase to avoid 2π discontinuities
        normalize: If True, normalize peak to 0 dB
        component: Component to plot ('e_co', 'e_cx', 'e_theta', 'e_phi') 
        ax: Optional matplotlib axes to plot on
        fig_size: Figure size as (width, height) in inches
        title: Optional title for the plot
        
    Returns:
        matplotlib.Figure: The created figure object
    """
    # Create new figure and axes if not provided
    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size)
    else:
        fig = ax.figure

    if x_axis == 'frequency':
        return _plot_frequency_cut(pattern, theta, phi, show_cross_pol, value_type,
                                   unwrap_phase, normalize, component, ax, title, colors,
                                   pattern_name)
    if x_axis != 'theta':
        raise ValueError(f"x_axis must be 'theta' or 'frequency', not {x_axis!r}")

    # Handle frequency selection
    frequencies = pattern.frequencies
    if frequency is None:
        frequency_indices = [0]  # Default to first frequency
        selected_frequencies = [frequencies[0]]
    elif np.isscalar(frequency):
        # Find nearest frequency
        nearest_freq, freq_idx = find_nearest(frequencies, frequency)
        frequency_indices = [freq_idx]
        selected_frequencies = [nearest_freq]
    else:
        # Multiple frequencies
        frequency_indices = []
        selected_frequencies = []
        for f in frequency:
            nearest_freq, freq_idx = find_nearest(frequencies, f)
            frequency_indices.append(freq_idx)
            selected_frequencies.append(nearest_freq)
    
    # Handle phi selection
    phi_angles = pattern.phi_angles
    if phi is None:
        phi_indices = list(range(len(phi_angles)))
        selected_phi = phi_angles
    elif np.isscalar(phi):
        # Find nearest phi
        nearest_phi, phi_idx = find_nearest(phi_angles, phi)
        phi_indices = [phi_idx]
        selected_phi = [nearest_phi]
    else:
        # Multiple phi angles
        phi_indices = []
        selected_phi = []
        for p in phi:
            nearest_phi, phi_idx = find_nearest(phi_angles, p)
            phi_indices.append(phi_idx)
            selected_phi.append(nearest_phi)
    
    # Get data arrays based on value_type
    # For non-uniform theta patterns, we'll get theta per-phi when plotting
    has_uniform_theta = pattern.has_uniform_theta
    if has_uniform_theta:
        theta_angles = pattern.theta_angles
    else:
        # Will get theta per phi cut during plotting
        theta_angles = None

    # Determine which component to use
    # For e_co, cross-pol is e_cx; for e_theta, cross-pol is e_phi, etc.
    if component == 'e_co':
        main_component = 'e_co'
        cross_component = 'e_cx'
    elif component == 'e_cx':
        main_component = 'e_cx'
        cross_component = 'e_co'
    elif component == 'e_theta':
        main_component = 'e_theta'
        cross_component = 'e_phi'
    elif component == 'e_phi':
        main_component = 'e_phi'
        cross_component = 'e_theta'
    else:
        # Default to co-pol
        main_component = 'e_co'
        cross_component = 'e_cx'

    # Convert only the selected frequencies (see _component_values)
    if value_type == 'axial_ratio':
        show_cross_pol = False
        data_co = _component_values(pattern, main_component, 'axial_ratio', frequency_indices)
        data_cx = None
        y_label = 'Axial Ratio (dB)'
        plot_prefix = 'AR'
    elif value_type == 'phase':
        data_co = _component_values(pattern, main_component, 'phase', frequency_indices, unwrap_phase)
        data_cx = (_component_values(pattern, cross_component, 'phase', frequency_indices, unwrap_phase)
                   if show_cross_pol else None)
        y_label = 'Phase (degrees)'
        plot_prefix = 'Phase'
    elif value_type == 'group_delay':
        data_co = _component_values(pattern, main_component, 'group_delay', frequency_indices)
        data_cx = (_component_values(pattern, cross_component, 'group_delay', frequency_indices)
                   if show_cross_pol else None)
        y_label = VALUE_LABELS['group_delay']
        plot_prefix = 'Group Delay'
    else:  # Default to gain
        data_co = _component_values(pattern, main_component, 'gain', frequency_indices)
        data_cx = _component_values(pattern, cross_component, 'gain', frequency_indices) if show_cross_pol else None
        y_label = 'Gain (dBi)'
        plot_prefix = 'Gain'

    # normalize if requested
    if normalize and value_type == 'gain':
        # Normalize peak gain to zero
        peak_value = np.max(data_co[frequency_indices, :, :][:, :, phi_indices])
        data_co = data_co - peak_value
        if data_cx is not None:
            data_cx = data_cx - peak_value
    elif normalize and value_type == 'phase':
        # Normalize phase to boresight (theta=0)
        if phi_indices:
            ref_phi_idx = phi_indices[0]
            ref_freq_idx = frequency_indices[0]
            # Find the theta index closest to boresight (theta=0)
            if has_uniform_theta:
                boresight_idx = np.argmin(np.abs(theta_angles))
            else:
                # For non-uniform theta, use the theta array for this phi cut
                phi_theta = pattern.get_theta_for_phi(ref_phi_idx)
                boresight_idx = np.argmin(np.abs(phi_theta))
            ref_phase = data_co[ref_freq_idx, boresight_idx, ref_phi_idx]
            data_co = data_co - ref_phase
            if data_cx is not None:
                data_cx = data_cx - ref_phase
    
    # Determine total number of lines to plot
    num_lines = len(frequency_indices) * len(phi_indices) * (2 if show_cross_pol else 1)
    
    # Define line styles
    co_pol_style = '-'
    cx_pol_style = ':'
    
    # Define color mappings
    # If more than 8 lines, use a color per (frequency, polarization) group
    if num_lines > 8:
        # Use color cycle for frequencies
        color_cycle = _line_colors(colors, len(frequency_indices))

        # Plot with frequency-grouped colors
        for i, freq_idx in enumerate(frequency_indices):
            freq_value = selected_frequencies[i]
            color = color_cycle[i % len(color_cycle)]

            # Group by frequency - plot all phi angles with same color
            for phi_idx in phi_indices:
                # Get theta array for this phi (per-phi for non-uniform, shared for uniform)
                if has_uniform_theta:
                    phi_theta = theta_angles
                else:
                    phi_theta = pattern.get_theta_for_phi(phi_idx)

                # Plot co-pol
                if value_type == 'axial_ratio':
                    label = f"{freq_text(freq_value)}" if phi_idx == phi_indices[0] else None
                else:
                    label = f"{freq_text(freq_value)} (co-pol)" if phi_idx == phi_indices[0] else None

                ax.plot(
                    phi_theta,
                    data_co[freq_idx, :, phi_idx],
                    co_pol_style,
                    color=color,
                    alpha=0.8,
                    label=label
                )

                # Plot cross-pol
                if show_cross_pol and data_cx is not None:
                    ax.plot(
                        phi_theta,
                        data_cx[freq_idx, :, phi_idx],
                        cx_pol_style,
                        color=color,
                        alpha=0.8,
                        label=f"{freq_text(freq_value)} (cross-pol)" if phi_idx == phi_indices[0] else None
                    )
    else:
        # Less than 8 lines, use a color per phi angle
        color_cycle = _line_colors(colors, len(phi_indices))

        # Plot with detailed labels
        for i, freq_idx in enumerate(frequency_indices):
            freq_value = selected_frequencies[i]

            for j, phi_idx in enumerate(phi_indices):
                phi_value = selected_phi[j]
                color = color_cycle[j % len(color_cycle)]

                # Get theta array for this phi (per-phi for non-uniform, shared for uniform)
                if has_uniform_theta:
                    phi_theta = theta_angles
                else:
                    phi_theta = pattern.get_theta_for_phi(phi_idx)

                # Create labels based on value type and frequencies
                if len(frequency_indices) > 1:
                    label = f"φ={phi_value:.1f}°, f={freq_text(freq_value)}"
                else:
                    label = f"φ={phi_value:.1f}°"

                # Plot co-pol
                ax.plot(
                    phi_theta,
                    data_co[freq_idx, :, phi_idx],
                    co_pol_style,
                    color=color,
                    label=label
                )

                # Plot cross-pol if enabled and not axial ratio
                if show_cross_pol and data_cx is not None:
                    if len(frequency_indices) > 1:
                        cx_label = f"φ={phi_value:.1f}°, f={freq_text(freq_value)} (cross)"
                    else:
                        cx_label = f"φ={phi_value:.1f}° (cross)"

                    ax.plot(
                        phi_theta,
                        data_cx[freq_idx, :, phi_idx],
                        cx_pol_style,
                        color=color,
                        label=cx_label
                    )
    
    # Set plot labels and grid
    if pattern_name is not None:
        for line in ax.get_lines():
            if line.get_gid() is None:
                line.set_gid(pattern_name)
    ax.set_xlabel('Theta (degrees)')
    ax.set_ylabel(y_label)
    
    # Create title if not provided
    if title is None:
        if len(frequency_indices) == 1:
            freq_str = f"{freq_text(selected_frequencies[0])}"
        else:
            freq_str = "Multiple Frequencies"
        
        if len(phi_indices) == 1:
            phi_str = f"φ={selected_phi[0]:.1f}°"
        else:
            phi_str = "Multiple φ Cuts"
        
        title = f"Antenna {plot_prefix} Pattern: {freq_str}, {phi_str}"
    
    ax.set_title(title)
    ax.grid(True)
    
    # Add legend
    if num_lines > 0:
        ax.legend(loc='best')
    
    # Make layout tight
    finish_layout(fig)
    
    return fig

def plot_multiple_patterns(
    patterns: list,
    labels: list = None,
    colors: list = None,
    frequencies: list = None,
    phi_angles: list = None, 
    show_cross_pol: bool = False,
    value_type: str = 'gain',
    unwrap_phase: bool = True,
    normalize_phase: bool = True,
    title: str = None,
    ax = None,
    fig_size: tuple = (10, 6),
    x_axis: str = 'theta',
    theta_angles: list = None,
    component: str = 'e_co',
) -> tuple:
    """
    Plot multiple antenna patterns on the same axes with custom colors and labels.

    With ``x_axis='frequency'`` every pattern is drawn against its own
    frequencies (the patterns need not share a frequency grid) in each
    direction of ``theta_angles`` x ``phi_angles``, for ``component``; the
    ``frequencies`` argument is not used. Against theta, each pattern's
    entry in ``frequencies`` may be one frequency or a list; every one is
    drawn in every phi cut, for ``component`` (with its cross component when
    ``show_cross_pol``).

    Args:
        patterns: List of FarFieldSpherical objects
        labels: List of legend labels for each pattern (defaults to Pattern 1, Pattern 2, etc.)
        colors: List of colors for each pattern (defaults to matplotlib default color cycle)
        frequencies: List of frequencies to plot for each pattern (or None to use first frequency of each)
        phi_angles: List of phi angles to plot for each pattern (or None to use first phi angle of each)
        show_cross_pol: If True, also plot cross-polarization components
        value_type: Type of value to plot ('gain', 'phase', or 'axial_ratio')
        unwrap_phase: If True and value_type is 'phase', unwrap phase to avoid 2π discontinuities
        title: Plot title
        ax: Optional matplotlib axes to plot on (created if None)
        fig_size: Figure size as (width, height) in inches
        
    Returns:
        tuple: (fig, ax) The figure and axes objects
    """
    import matplotlib.pyplot as plt
    import numpy as np
    import matplotlib.lines as mlines
    
    # Create new figure and axes if not provided
    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size)
    else:
        fig = ax.figure
    
    # Set default labels if not provided
    if labels is None:
        labels = [f"Pattern {i+1}" for i in range(len(patterns))]
    
    # Normalize frequencies and phi_angles
    if frequencies is None:
        frequencies = [None] * len(patterns)
    elif len(frequencies) == 1 and len(patterns) > 1:
        frequencies = frequencies * len(patterns)
        
    if phi_angles is None:
        phi_angles = [None] * len(patterns)
    elif len(phi_angles) == 1 and len(patterns) > 1:
        phi_angles = phi_angles * len(patterns)
    
    # Make sure all input lists have the same length
    if not (len(patterns) == len(labels) == len(frequencies) == len(phi_angles)):
        raise ValueError("Input lists (patterns, labels, frequencies, phi_angles) must have compatible lengths")
    
    # Get default colors from matplotlib if not provided
    if colors is None:
        prop_cycle = plt.rcParams['axes.prop_cycle']
        colors = prop_cycle.by_key()['color']
        # Repeat colors if necessary
        if len(colors) < len(patterns):
            colors = colors * (len(patterns) // len(colors) + 1)
    elif len(colors) < len(patterns):
        raise ValueError(f"Not enough colors provided ({len(colors)}) for {len(patterns)} patterns")
    
    # Custom legend items
    legend_handles = []
    
    # Clear any existing legend
    if ax.get_legend():
        ax.get_legend().remove()

    if x_axis == 'frequency':
        cross = CROSS_COMPONENT.get(component, 'e_cx')
        with_cross = show_cross_pol and value_type != 'axial_ratio'
        for pattern, label, color, phi in zip(patterns, labels, colors, phi_angles):
            freqs, co = frequency_response(pattern, theta_angles, phi, component, value_type,
                                           unwrap_phase)
            cx = (frequency_response(pattern, theta_angles, phi, cross, value_type,
                                     unwrap_phase)[1] if with_cross else None)
            x = freqs / freq_scale()
            several = len(co) > 1
            for k, (t, p, values) in enumerate(co):
                # One colour per pattern, one line style per direction
                name = f"{label}: {direction_label(t, p)}" if several else label
                style = comparison_style(k) if several else '-'
                line = ax.plot(x, values, linestyle=style, gid=label, color=color,
                               label=(f"{label}, {direction_label(t, p)}" if several else label))[0]
                set_trace_name(line, name)
                legend_handles.append(line)
                if cx is not None:
                    cx_line = ax.plot(x, cx[k][2], linestyle=style if several else '--', gid=label,
                                      color=color, alpha=0.6 if several else 1.0,
                                      linewidth=0.9 if several else None,
                                      label=f"{label} (cross-pol)" if k == 0 else "_nolegend_")[0]
                    set_trace_name(cx_line, f"{name} (cross-pol)")
                    if k == 0:
                        legend_handles.append(cx_line)
        ax.set_xlabel(freq_axis_label())
        ax.set_ylabel(VALUE_LABELS.get(value_type, VALUE_LABELS['gain']))
        if title:
            ax.set_title(title)
        else:
            directions = resolve_directions(patterns[0], theta_angles, phi_angles[0]) if patterns else []
            where = (direction_label(directions[0][2], directions[0][3]) if len(directions) == 1
                     else "Multiple Directions")
            ax.set_title(f"{VALUE_PREFIX.get(value_type, 'Gain')} vs Frequency: {where}")
        ax.grid(True)
        if legend_handles:
            ax.legend(handles=legend_handles, loc='best')
        finish_layout(fig)
        return fig, ax

    # Process each pattern: every selected frequency in every selected phi
    # cut, for the chosen component. One colour and one legend entry per
    # pattern; every trace carries a descriptive name (trace_name) so
    # cursors and markers can address it.
    main = component if component in CROSS_COMPONENT else 'e_co'
    cross = CROSS_COMPONENT[main]
    if value_type not in VALUE_TYPES:
        raise ValueError(f"Invalid value_type: {value_type}")
    with_cross = show_cross_pol and value_type != 'axial_ratio'
    for pattern, label, color, freq, phi in zip(patterns, labels, colors, frequencies, phi_angles):
        wanted_freqs = [None] if freq is None else list(np.atleast_1d(freq))
        freq_idx = []
        for f in wanted_freqs:
            idx = 0 if f is None else int(find_nearest(pattern.frequencies, f)[1])
            if idx not in freq_idx:
                freq_idx.append(idx)
        co_all = _component_values(pattern, main, value_type, freq_idx, unwrap_phase)
        cx_all = (_component_values(pattern, cross, value_type, freq_idx, unwrap_phase)
                  if with_cross else None)
        phi_values = pattern.phi_angles if phi is None else np.atleast_1d(phi)
        phi_idx = []
        for p in phi_values:
            idx = int(find_nearest(pattern.phi_angles, p)[1])
            if idx not in phi_idx:
                phi_idx.append(idx)
        many = len(freq_idx) * len(phi_idx) > 1
        several_freqs = len(freq_idx) > 1
        first = True
        for k_f, fi in enumerate(freq_idx):
            # One colour per pattern, one line style per frequency
            style = comparison_style(k_f) if several_freqs else '-'
            freq_label = freq_text(pattern.frequencies[fi])
            first_of_freq = True
            co_data = co_all[fi]
            cx_data = cx_all[fi] if cx_all is not None else None
            if value_type == 'phase' and normalize_phase is not False:
                # Reference: boresight of the first phi cut at this frequency
                ref_theta = np.asarray(pattern.get_theta_for_phi(0), dtype=float)
                ref = int(np.argmin(np.abs(ref_theta)))
                co_data = co_data - co_data[ref, 0]
                if cx_data is not None:
                    cx_data = cx_data - cx_data[ref, 0]
            for pj in phi_idx:
                phi_theta = pattern.get_theta_for_phi(pj)
                where = (f"f={freq_text(pattern.frequencies[fi])}, "
                         f"φ={float(pattern.phi_angles[pj]):.1f}°")
                name = f"{label}: {where}" if many else label
                if several_freqs:
                    shown = f"{label}, {freq_label}" if first_of_freq else "_nolegend_"
                else:
                    shown = label if first else "_nolegend_"
                co_line = ax.plot(phi_theta, co_data[:, pj], linestyle=style, gid=label,
                                  color=color, label=shown)[0]
                set_trace_name(co_line, name)
                if not shown.startswith('_'):
                    legend_handles.append(co_line)
                if cx_data is not None:
                    # Cross-pol: dashed with one frequency; with several, the
                    # frequency's style, fainter
                    cx_line = ax.plot(phi_theta, cx_data[:, pj],
                                      linestyle=style if several_freqs else '--', gid=label,
                                      color=color, alpha=0.6 if several_freqs else 1.0,
                                      linewidth=0.9 if several_freqs else None,
                                      label=f"{label} (cross-pol)" if first else "_nolegend_")[0]
                    set_trace_name(cx_line, f"{name} (cross-pol)")
                    if first:
                        legend_handles.append(cx_line)
                first = False
                first_of_freq = False

    # Set plot labels and grid
    ax.set_xlabel('Theta (degrees)')
    ax.set_ylabel(VALUE_LABELS.get(value_type, VALUE_LABELS['gain']))
        
    # Set title if provided
    if title:
        ax.set_title(title)
        
    # Add grid
    ax.grid(True)
    
    # Add legend
    if legend_handles:
        ax.legend(handles=legend_handles, loc='best')
    
    # Make layout tight
    finish_layout(fig)
    
    return fig, ax

def plot_pattern_difference(
    pattern1, 
    pattern2, 
    frequency: Optional[float] = None,
    phi: Optional[Union[float, List[float]]] = None,
    value_type: Literal['co_gain', 'cx_gain', 'axial_ratio', 'co_phase', 'cx_phase'] = 'co_gain',
    unwrap_phase: bool = True,
    ax: Optional[plt.Axes] = None,
    fig_size: Tuple[float, float] = (10, 6),
    title: Optional[str] = None,
    absolute_diff: bool = True
) -> plt.Figure:
    """
    Plot the difference between two antenna patterns.
    
    Args:
        pattern1: First FarFieldSpherical object
        pattern2: Second FarFieldSpherical object
        frequency: Specific frequency to plot in Hz, or None to use first frequency
        phi: Specific phi angle(s) to plot in degrees, or None to use all matching phi angles
        value_type: Type of value to plot difference for:
            - 'co_gain': Co-polarized gain (dB)
            - 'cx_gain': Cross-polarized gain (dB)
            - 'axial_ratio': Axial ratio (dB)
            - 'co_phase': Co-polarized phase (degrees)
            - 'cx_phase': Cross-polarized phase (degrees)
        unwrap_phase: If True and value_type is phase, unwrap phase to avoid 2π discontinuities
        ax: Optional matplotlib axes to plot on
        fig_size: Figure size as (width, height) in inches
        title: Optional title for the plot
        absolute_diff: If True, plot absolute difference |p1-p2|, else plot signed difference (p1-p2)
        
    Returns:
        matplotlib.Figure: The created figure object
        
    Raises:
        ValueError: If patterns have incompatible dimensions
        ValueError: If value_type is invalid
    """
    import matplotlib.pyplot as plt
    import numpy as np
    
    # Create new figure and axes if not provided
    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size)
    else:
        fig = ax.figure
    
    # Validate value_type
    valid_types = ['co_gain', 'cx_gain', 'axial_ratio', 'co_phase', 'cx_phase']
    if value_type not in valid_types:
        raise ValueError(f"Invalid value_type: {value_type}. Must be one of {valid_types}")

    # Auto-convert non-uniform theta patterns to uniform for comparison
    if not pattern1.has_uniform_theta:
        import warnings
        warnings.warn("Pattern 1 has non-uniform theta. Auto-converting to uniform grid.")
        pattern1 = pattern1.to_uniform_theta()
    if not pattern2.has_uniform_theta:
        import warnings
        warnings.warn("Pattern 2 has non-uniform theta. Auto-converting to uniform grid.")
        pattern2 = pattern2.to_uniform_theta()

    # Check if patterns have compatible dimensions
    if not np.array_equal(pattern1.theta_angles, pattern2.theta_angles):
        raise ValueError("Patterns have different theta angles. Cannot compute difference.")
    
    # Handle frequency selection
    if frequency is None:
        # Use first frequency from each pattern
        freq1_idx = 0
        freq2_idx = 0
        selected_freq1 = pattern1.frequencies[freq1_idx]
        selected_freq2 = pattern2.frequencies[freq2_idx]
    else:
        # Find nearest frequency in each pattern
        selected_freq1, freq1_idx = find_nearest(pattern1.frequencies, frequency)
        selected_freq2, freq2_idx = find_nearest(pattern2.frequencies, frequency)
    
    # Handle phi selection
    if phi is None:
        # Use all matching phi angles between the two patterns
        common_phis = sorted(set(pattern1.phi_angles).intersection(set(pattern2.phi_angles)))
        if not common_phis:
            raise ValueError("Patterns have no common phi angles")
        
        # Create mapping from common phi values to indices in each pattern
        phi1_indices = [np.where(pattern1.phi_angles == p)[0][0] for p in common_phis]
        phi2_indices = [np.where(pattern2.phi_angles == p)[0][0] for p in common_phis]
        selected_phi = common_phis
    elif np.isscalar(phi):
        # Find nearest phi in each pattern
        phi1_val, phi1_idx = find_nearest(pattern1.phi_angles, phi)
        phi2_val, phi2_idx = find_nearest(pattern2.phi_angles, phi)
        selected_phi = [phi1_val]  # Use phi from pattern1 for display
        phi1_indices = [phi1_idx]
        phi2_indices = [phi2_idx]
    else:
        # Multiple specific phi angles
        phi1_indices = []
        phi2_indices = []
        selected_phi = []
        
        for p in phi:
            phi1_val, phi1_idx = find_nearest(pattern1.phi_angles, p)
            phi2_val, phi2_idx = find_nearest(pattern2.phi_angles, p)
            
            # Only use phis that are reasonably close to requested values
            if (abs(phi1_val - p) < 5.0) and (abs(phi2_val - p) < 5.0):
                phi1_indices.append(phi1_idx)
                phi2_indices.append(phi2_idx)
                selected_phi.append(phi1_val)
    
    # Determine y-label based on value_type
    if value_type == 'co_gain':
        y_label = 'Co-pol Gain Difference (dB)'
    elif value_type == 'cx_gain':
        y_label = 'Cross-pol Gain Difference (dB)'
    elif value_type == 'axial_ratio':
        y_label = 'Axial Ratio Difference (dB)'
    elif value_type == 'co_phase':
        y_label = 'Co-pol Phase Difference (deg)'
    elif value_type == 'cx_phase':
        y_label = 'Cross-pol Phase Difference (deg)'
    
    diff_label = 'Absolute Difference' if absolute_diff else 'Difference'
    
    # Get theta angles for x-axis
    theta_angles = pattern1.theta_angles

    # Convert the selected frequency of each pattern once, not once per cut
    component = 'e_cx' if value_type.startswith('cx_') else 'e_co'
    kind = ('axial_ratio' if value_type == 'axial_ratio'
            else 'phase' if value_type.endswith('phase') else 'gain')
    values1 = _component_values(pattern1, component, kind, [freq1_idx], unwrap_phase)[freq1_idx]
    values2 = _component_values(pattern2, component, kind, [freq2_idx], unwrap_phase)[freq2_idx]

    # Plot for each phi angle
    for i, (phi1_idx, phi2_idx) in enumerate(zip(phi1_indices, phi2_indices)):
        phi_val = selected_phi[i]
        
        # Get data for this phi angle
        data1 = values1[:, phi1_idx]
        data2 = values2[:, phi2_idx]
        
        # Calculate difference
        if absolute_diff:
            difference = np.abs(data1 - data2)
        else:
            difference = data1 - data2
        
        # Plot difference - no labels for legend
        ax.plot(theta_angles, difference)
    
    # Set plot labels and grid
    ax.set_xlabel('Theta (degrees)')
    ax.set_ylabel(y_label)
    
    # Create title if not provided
    if title is None:
        freq_str = f"{freq_text(selected_freq1)}"
        
        if len(selected_phi) == 1:
            phi_str = f"φ={selected_phi[0]:.1f}°"
        else:
            phi_str = f"{len(selected_phi)} φ cuts"
        
        title = f"Pattern {diff_label}: {freq_str}, {phi_str}"
    
    ax.set_title(title)
    ax.grid(True)
    
    # Make layout tight
    finish_layout(fig)
    
    return fig

def plot_pattern_statistics(
    pattern: FarFieldSpherical,
    statistic_over: Literal['phi', 'frequency'] = 'phi',
    frequency: Optional[Union[float, List[float]]] = None,
    phi: Optional[Union[float, List[float]]] = None,
    component: str = 'e_co',
    value_type: Literal['gain', 'phase', 'axial_ratio'] = 'gain',
    statistic: Literal['mean', 'median', 'rms', 'percentile', 'std'] = 'mean',
    percentile_range: Tuple[float, float] = (25, 75),
    show_range: bool = True,
    ax: Optional[plt.Axes] = None,
    fig_size: Tuple[float, float] = (10, 6),
    title: Optional[str] = None,
    show_individual: bool = False,
    alpha_individual: float = 0.2,
    legend: bool = True,
    x_axis: Literal['theta', 'frequency'] = 'theta',
    theta: Optional[Union[float, List[float]]] = None,
) -> plt.Figure:
    """
    Plot statistical measures across phi angles or frequencies for a single pattern.

    With ``x_axis='frequency'`` the statistic is taken, at every frequency,
    across the selected directions (every ``theta`` in every ``phi`` cut),
    for example the mean or minimum gain over a coverage region against
    frequency. ``statistic_over`` and ``frequency`` are then not used.
    
    Args:
        pattern: FarFieldSpherical object
        statistic_over: Dimension to compute statistics over ('phi' or 'frequency')
        frequency: Specific frequency or list of frequencies to use (in Hz).
                   If None and statistic_over='phi', the first frequency is used.
                   With statistic_over='frequency' these are the frequencies the
                   statistic is taken across (all of them when None).
        phi: Specific phi angle or list of phi angles to use (in degrees).
             If None and statistic_over='frequency', the first phi is used.
             If statistic_over='phi', this parameter is ignored.
        component: Field component ('e_co', 'e_cx', 'e_theta', 'e_phi')
        value_type: Type of value to plot ('gain', 'phase', or 'axial_ratio')
        statistic: Statistical measure to plot:
            - 'mean': Arithmetic mean
            - 'median': Median value
            - 'rms': Root Mean Square value
            - 'percentile': Show percentile range (controlled by percentile_range)
            - 'std': Mean plus/minus one standard deviation
        percentile_range: Tuple of (lower, upper) percentiles to show when statistic='percentile'
        show_range: If True, show min/max range as shaded area
        ax: Optional matplotlib axes to plot on
        fig_size: Figure size as (width, height) in inches
        title: Optional title for the plot
        show_individual: If True, plot individual cuts as thin lines
        alpha_individual: Alpha transparency for individual lines
        legend: If True, add a legend to the plot
        
    Returns:
        matplotlib.Figure: The created figure object
        
    Raises:
        ValueError: If statistics type is invalid
    """
    # Validate statistic type
    valid_stats = ['mean', 'median', 'rms', 'percentile', 'std']
    if statistic not in valid_stats:
        raise ValueError(f"Invalid statistic: {statistic}. Must be one of {valid_stats}")
    
    # Create new figure and axes if not provided
    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size)
    else:
        fig = ax.figure

    # Auto-convert non-uniform theta patterns to uniform for statistics
    if not pattern.has_uniform_theta and x_axis == 'theta':
        import warnings
        warnings.warn("Pattern has non-uniform theta. Auto-converting to uniform grid for statistics.")
        pattern = pattern.to_uniform_theta()

    # Get theta angles for the x-axis
    x_values = pattern.theta_angles if x_axis == 'theta' else None
    x_label = 'Theta (degrees)'

    # Initialize data based on statistic_over dimension
    if x_axis == 'frequency':
        freqs, series = frequency_response(pattern, theta, phi, component, value_type,
                                           unwrap_phase=True)
        if not series:
            raise ValueError("No directions selected for the statistics")
        data = np.vstack([values for _t, _p, values in series])     # [direction, frequency]
        x_values = freqs / freq_scale()
        x_label = freq_axis_label()
        dimension_label = f"directions ({len(series)})"
        dimension_values = [direction_label(t, p) for t, p, _v in series]
    elif x_axis != 'theta':
        raise ValueError(f"x_axis must be 'theta' or 'frequency', not {x_axis!r}")
    elif statistic_over == 'phi':
        # Get data across all phi angles
        if frequency is None:
            freq_idx = 0
            selected_frequency = pattern.frequencies[0]
        elif isinstance(frequency, (list, tuple, np.ndarray)):
            # Multiple frequencies - use first one
            nearest_freq, freq_idx = find_nearest(pattern.frequencies, frequency[0])
            selected_frequency = nearest_freq
        else:
            # Single frequency
            nearest_freq, freq_idx = find_nearest(pattern.frequencies, frequency)
            selected_frequency = nearest_freq
        
        # Honour a phi selection. Statistics used to be computed over every cut
        # in the pattern regardless of what the user had selected, so choosing
        # 3 of 72 cuts still gave statistics over all 72.
        all_phi = pattern.phi_angles
        if phi is None:
            phi_indices = np.arange(len(all_phi))
        else:
            wanted = np.atleast_1d(np.asarray(phi, dtype=float))
            phi_indices = np.unique([int(np.argmin(np.abs(all_phi - value)))
                                     for value in wanted])
        phi_angles = all_phi[phi_indices]

        # Extract data based on value_type
        if value_type not in VALUE_TYPES:
            raise ValueError(f"Invalid value_type: {value_type}")
        # Shape: [theta, phi]; only the selected frequency is converted
        data = _component_values(pattern, component, value_type, [freq_idx])[freq_idx]

        data = np.asarray(data)[:, phi_indices]

        dimension_label = f"φ angles ({len(phi_angles)})"
        dimension_values = phi_angles
        
    elif statistic_over == 'frequency':
        # Get data across all frequencies
        if phi is None:
            phi_idx = 0
            selected_phi = pattern.phi_angles[0]
        elif isinstance(phi, (list, tuple, np.ndarray)):
            # Multiple phi angles - use first one
            nearest_phi, phi_idx = find_nearest(pattern.phi_angles, phi[0])
            selected_phi = nearest_phi
        else:
            # Single phi angle
            nearest_phi, phi_idx = find_nearest(pattern.phi_angles, phi)
            selected_phi = nearest_phi
        
        # Get all frequencies
        frequencies = pattern.frequencies
        
        # Extract data based on value_type
        if value_type == 'gain':
            # Shape: [freq, theta]
            data = pattern.get_gain_db(component)[:, :, phi_idx]
        elif value_type == 'phase':
            data = pattern.get_phase(component, unwrapped=True)[:, :, phi_idx]
        elif value_type == 'axial_ratio':
            data = pattern.get_axial_ratio()[:, :, phi_idx]
        elif value_type == 'group_delay':
            all_idx = list(range(len(frequencies)))
            data = _component_values(pattern, component, 'group_delay', all_idx)[:, :, phi_idx]
        else:
            raise ValueError(f"Invalid value_type: {value_type}")

        # The selected frequencies (all when none are given)
        if frequency is not None:
            wanted = np.atleast_1d(np.asarray(frequency, dtype=float))
            keep = np.unique([int(np.argmin(np.abs(frequencies - f))) for f in wanted])
            if keep.size >= 1:
                data = np.asarray(data)[keep]
                frequencies = frequencies[keep]

        dimension_label = f"Frequencies ({len(frequencies)})"
        dimension_values = frequencies / 1e9  # Convert to GHz for display
        
    else:
        raise ValueError(f"Invalid statistic_over: {statistic_over}. Must be 'phi' or 'frequency'")
    
    # Transpose data to have shape [dimension, theta]
    # When statistic_over='phi', dimension represents different phi angles
    # When statistic_over='frequency', dimension represents different frequencies
    all_data = data.T if (statistic_over == 'phi' and x_axis == 'theta') else data
    
    # Calculate statistics across the dimension (phi or frequency).
    #
    # Mean and RMS are computed on linear power and converted back, because
    # averaging decibels gives the geometric mean of power: one null in one cut
    # (which is -300 dB, not a small number) drags the "mean pattern" down by
    # tens of dB and the result describes no physical quantity. Median, min,
    # max and the percentiles are order statistics, so they are the same in
    # either domain and are taken directly. The standard deviation stays in dB,
    # where "spread in dB" is what it is normally read as.
    if value_type == 'gain':
        linear_power = 10.0 ** (np.asarray(all_data, dtype=float) / 10.0)
        with np.errstate(divide='ignore'):
            mean_data = 10.0 * np.log10(np.mean(linear_power, axis=0))
            rms_data = 10.0 * np.log10(np.sqrt(np.mean(linear_power ** 2, axis=0)))
    else:
        # Phase and axial ratio are not powers; average them as given.
        mean_data = np.mean(all_data, axis=0)
        rms_data = np.sqrt(np.mean(all_data ** 2, axis=0))

    median_data = np.median(all_data, axis=0)
    std_data = np.std(all_data, axis=0)
    min_data = np.min(all_data, axis=0)
    max_data = np.max(all_data, axis=0)

    
    # Calculate percentiles if needed
    lower_percentile = np.percentile(all_data, percentile_range[0], axis=0)
    upper_percentile = np.percentile(all_data, percentile_range[1], axis=0)
    
    # Plot individual cuts if requested
    if show_individual:
        for i in range(len(all_data)):
            if x_axis == 'frequency':
                label = dimension_values[i]
            elif statistic_over == 'phi':
                label = f"φ={dimension_values[i]:.1f}°"
            else:
                label = f"{dimension_values[i]:.2f} GHz"
                
            # Only add to legend if there aren't too many lines
            if len(all_data) > 10:
                label = "_nolegend_"
                
            ax.plot(x_values, all_data[i], 
                   alpha=alpha_individual, 
                   linewidth=0.8,
                   label=label)
    
    # Set plot color and label
    stat_color = 'blue'
    range_alpha = 0.2
    
    # Plot the requested statistic
    if statistic == 'mean':
        ax.plot(x_values, mean_data, color=stat_color, linewidth=2, 
               label=f"Mean across {dimension_label}")
        stat_label = 'Mean'
        
    elif statistic == 'median':
        ax.plot(x_values, median_data, color=stat_color, linewidth=2, 
               label=f"Median across {dimension_label}")
        stat_label = 'Median'
        
    elif statistic == 'rms':
        ax.plot(x_values, rms_data, color=stat_color, linewidth=2, 
               label=f"RMS across {dimension_label}")
        stat_label = 'RMS'
        
    elif statistic == 'percentile':
        ax.plot(x_values, median_data, color=stat_color, linewidth=2, 
               label=f"Median across {dimension_label}")
        ax.fill_between(x_values, lower_percentile, upper_percentile, alpha=range_alpha, 
                       color=stat_color, 
                       label=f"{percentile_range[0]}-{percentile_range[1]} Percentile")
        stat_label = f"Percentile Range {percentile_range[0]}-{percentile_range[1]}"
        
    elif statistic == 'std':
        ax.plot(x_values, mean_data, color=stat_color, linewidth=2, 
               label=f"Mean across {dimension_label}")
        ax.fill_between(x_values, mean_data - std_data, mean_data + std_data, alpha=range_alpha, 
                       color=stat_color, label=f"±1 Std Dev")
        stat_label = 'Mean ±1 Std Dev'
    
    # Show min/max range if requested
    if show_range and statistic != 'percentile':  # Don't add min/max if already showing percentiles
        ax.fill_between(x_values, min_data, max_data, alpha=range_alpha/2, color='gray', 
                       label="Min-Max Range")
    
    # Set plot labels and grid
    ax.set_xlabel(x_label)
    
    if value_type == 'gain':
        y_label = f'{component.lower()} Gain (dBi)'
    elif value_type == 'phase':
        y_label = f'{component.lower()} Phase (degrees)'
    elif value_type == 'axial_ratio':
        y_label = 'Axial Ratio (dB)'
    elif value_type == 'group_delay':
        y_label = f'{component.lower()} Group Delay (ns)'

    ax.set_ylabel(y_label)
    
    # Create title if not provided
    if title is None:
        if x_axis == 'frequency':
            value_str = ""
            over_str = f"{len(dimension_values)} directions"
        elif statistic_over == 'phi':
            value_str = f"{freq_text(selected_frequency)}"
            over_str = "φ angles"
        else:
            value_str = f"φ={selected_phi:.1f}°"
            over_str = "frequencies"
            
        title = f"{stat_label} {value_type.capitalize()} across {over_str}"
        if x_axis == 'theta':
            title += f": {value_str}"
    
    ax.set_title(title)
    ax.grid(True)
    
    # Add legend if requested
    if legend:
        ax.legend(loc='best')
    
    # Make layout tight
    finish_layout(fig)
    
    return fig

def add_spec_mask(
    ax: plt.Axes,
    x_points: Union[List[float], np.ndarray],
    y_points: Union[List[float], np.ndarray],
    mask_type: Literal['upper', 'lower', 'both'] = 'upper',
    fill: bool = True,
    color: Optional[Union[str, Tuple[float, float, float]]] = None,
    line_style: str = '-',
    line_width: float = 2.0,
    fill_alpha: float = 0.2,
    label: Optional[str] = None,
) -> List[Any]:
    """
    Add a specification mask or line to an existing antenna pattern plot.
    
    Args:
        ax: Matplotlib axes to add the spec mask to
        x_points: X-axis points defining the spec mask (typically theta angles in degrees)
        y_points: Y-axis points defining the spec mask (typically gain values in dB)
        mask_type: Type of specification mask:
            - 'upper': Mask is an upper limit (highlight region above the line)
            - 'lower': Mask is a lower limit (highlight region below the line)
            - 'both': Mask is a boundary line only (no fill)
        fill: If True, fill the mask region
        color: Color for the mask line and fill; if None, uses:
            - Red for upper limits
            - Green for lower limits
            - Blue for boundary lines
        line_style: Style for the mask line ('solid', 'dashed', etc.)
        line_width: Width of the mask line
        fill_alpha: Alpha transparency for the filled region
        label: Label for the mask line in the legend
        
    Returns:
        List of artists added to the plot (can be used for legend entries)
        
    Notes:
        - For a proper envelope mask with segments, provide all corner points in the mask
    """
    from scipy import interpolate
    
    # Convert inputs to numpy arrays
    x_points = np.asarray(x_points)
    y_points = np.asarray(y_points)
    
    # Validate inputs
    if len(x_points) != len(y_points):
        raise ValueError(f"x_points length ({len(x_points)}) must match y_points length ({len(y_points)})")
    
    if len(x_points) < 2:
        raise ValueError("At least two points are required to define a spec mask")
    
    # Set default colors based on mask_type if not provided
    if color is None:
        if mask_type == 'upper':
            color = 'red'
        elif mask_type == 'lower':
            color = 'green'
        else:  # 'both'
            color = 'blue'
    
    # Create list to store added artists
    artists = []
    
    # Plot the spec line
    line = ax.plot(
        x_points, 
        y_points, 
        linestyle=line_style, 
        linewidth=line_width, 
        color=color,
        label=label
    )[0]
    artists.append(line)
    
    # Add fill if requested
    if fill and mask_type != 'both':
        # Get current y-axis limits to determine fill boundaries
        y_min, y_max = ax.get_ylim()
        
        if mask_type == 'upper':
            # Fill from the line up to the top of the plot
            fill_artist = ax.fill_between(
                x_points,
                y_points,
                np.full_like(y_points, y_max),
                color=color,
                alpha=fill_alpha,
                label='_nolegend_'  # Don't add fill to legend
            )
        else:  # 'lower'
            # Fill from the line down to the bottom of the plot
            fill_artist = ax.fill_between(
                x_points,
                np.full_like(y_points, y_min),
                y_points,
                color=color,
                alpha=fill_alpha,
                label='_nolegend_'  # Don't add fill to legend
            )
        
        artists.append(fill_artist)
    
    return artists


def add_envelope_spec(
    ax: plt.Axes,
    spec_points: Dict[str, List[Tuple[float, float]]],
    colors: Optional[Dict[str, str]] = None,
    fill: bool = True,
    fill_alpha: float = 0.2,
    line_width: float = 2.0,
) -> Dict[str, List[Any]]:
    """
    Add multiple specification masks to create an envelope specification.
    
    Args:
        ax: Matplotlib axes to add the spec masks to
        spec_points: Dictionary mapping spec names to lists of (x, y) tuples defining each spec
        colors: Optional dictionary mapping spec names to colors
        fill: If True, fill the mask regions
        fill_alpha: Alpha transparency for the filled regions
        line_width: Width of the mask lines
        
    Returns:
        Dictionary mapping spec names to lists of artists added to the plot
        
    Example:
        ```python
        # Define spec points
        spec_points = {
            'upper_limit': [(0, 20), (10, 15), (30, 5), (90, 0)],  # Upper limit spec
            'lower_limit': [(0, 10), (10, 8), (30, -5), (90, -10)]  # Lower limit spec
        }
        
        # Add specs to plot
        artists = add_envelope_spec(ax, spec_points, fill=True)
        ```
    """
    # Default colors if not provided
    if colors is None:
        colors = {
            'upper': 'red',
            'lower': 'green',
            'target': 'blue'
        }
    
    # Create default color mapping for any spec names
    default_colors = plt.rcParams['axes.prop_cycle'].by_key()['color']
    
    # Process each spec and add to plot
    result_artists = {}
    
    for i, (spec_name, points) in enumerate(spec_points.items()):
        # Split points into x and y arrays
        x_points = [p[0] for p in points]
        y_points = [p[1] for p in points]
        
        # Determine if this is an upper, lower or target spec based on name
        if 'upper' in spec_name.lower() or 'max' in spec_name.lower():
            mask_type = 'upper'
        elif 'lower' in spec_name.lower() or 'min' in spec_name.lower():
            mask_type = 'lower'
        else:
            mask_type = 'both'  # Default to boundary line only
        
        # Get color for this spec
        if spec_name in colors:
            color = colors[spec_name]
        elif mask_type in colors:
            color = colors[mask_type]
        else:
            # Use next color from default cycle
            color = default_colors[i % len(default_colors)]
        
        # Add the spec mask
        artists = add_spec_mask(
            ax=ax,
            x_points=x_points,
            y_points=y_points,
            mask_type=mask_type,
            fill=fill,
            color=color,
            line_width=line_width,
            fill_alpha=fill_alpha,
            label=spec_name,
        )
        
        result_artists[spec_name] = artists
    
    return result_artists

def plot_phase_slope_vs_frequency(pattern, theta: float = 0.0, phi: float = 0.0,
                                 component: str = 'e_co',
                                 ax: Optional[plt.Axes] = None,
                                 fig_size: Tuple[float, float] = (10, 6)) -> plt.Figure:
    """
    Plot phase and derived quantities versus frequency for a specific point in the pattern.
    
    This shows the phase progression and calculated electrical length and group delay
    across the frequency band.
    
    Args:
        pattern: FarFieldSpherical object
        theta: Theta angle in degrees (default: 0.0 - boresight)
        phi: Phi angle in degrees (default: 0.0)
        component: Field component to analyze ('e_co', 'e_cx', 'e_theta', 'e_phi')
        ax: Optional matplotlib axes to plot on
        fig_size: Figure size as (width, height) in inches
        
    Returns:
        matplotlib.Figure: The created figure object
    """
    if len(pattern.frequencies) < 2:
        raise ValueError("Pattern must have at least 2 frequencies")

    # Create figure if not provided
    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size)
    else:
        fig = ax.figure

    # Find nearest phi first
    phi_val, phi_idx = find_nearest(pattern.phi_angles, phi)

    # Find nearest theta (using per-phi theta for non-uniform patterns)
    if pattern.has_uniform_theta:
        theta_val, theta_idx = find_nearest(pattern.theta_angles, theta)
    else:
        phi_theta = pattern.get_theta_for_phi(phi_idx)
        theta_val, theta_idx = find_nearest(phi_theta, theta)
    
    frequencies = pattern.frequencies
    
    # Get unwrapped phase data at the specified point (all frequencies)
    # This returns phase in degrees
    phase_data_deg = pattern.get_phase(component, unwrapped=True)[:, theta_idx, phi_idx]
    
    # Calculate electrical length and group delay at valid frequencies (need derivatives)
    electrical_lengths = []
    group_delays = []
    valid_frequencies = []
    
    if len(frequencies) >= 3:
        # Convert phase to radians for derivative calculation
        phase_data_rad = np.radians(phase_data_deg)
        
        # Use simple 3-point central difference for interior points
        for i in range(1, len(frequencies) - 1):
            # Central difference: (f[i+1] - f[i-1]) / (2*h)
            df = frequencies[i+1] - frequencies[i-1]  # Total frequency span
            dphi = phase_data_rad[i+1] - phase_data_rad[i-1]  # Total phase change in radians
            
            # Phase slope in rad/Hz
            phase_slope = dphi / df
            
            # Electrical length in degrees at this frequency
            electrical_length_deg = -(phase_slope / (2 * np.pi))  * frequencies[i] * 360
            electrical_lengths.append(electrical_length_deg)
            
            # Group delay in nanoseconds
            # Formula: τ = -dφ/dω where φ is in radians, ω is in rad/s
            # Since ω = 2πf, we have dφ/dω = (dφ/df) / (2π)
            # Result is in seconds, convert to ns
            group_delay_ns = -(phase_slope / (2 * np.pi)) * 1e9
            group_delays.append(group_delay_ns)
            
            valid_frequencies.append(frequencies[i])
    
    # Create primary plot for phase
    line1 = ax.plot(frequencies / freq_scale(), phase_data_deg, 'b-o', markersize=4, 
                    label='Phase')
    ax.set_xlabel(freq_axis_label())
    ax.set_ylabel('Phase (degrees)', color='b')
    ax.tick_params(axis='y', labelcolor='b')
    ax.grid(True, alpha=0.3)
    
    # Create secondary y-axis for electrical length (degrees)
    if electrical_lengths:
        ax2 = ax.twinx()
        line2 = ax2.plot(np.array(valid_frequencies) / freq_scale(), electrical_lengths, 'r-s', markersize=4,
                         label='Electrical Length')
        ax2.set_ylabel('Electrical Length (degrees)', color='r')
        ax2.tick_params(axis='y', labelcolor='r')
    
    # Create third y-axis for group delay
    if group_delays:
        ax3 = ax.twinx()
        ax3.spines['right'].set_position(('outward', 60))
        line3 = ax3.plot(np.array(valid_frequencies) / freq_scale(), group_delays, 'g-^', markersize=4,
                         label='Group Delay')
        ax3.set_ylabel('Group Delay (ns)', color='g')
        ax3.tick_params(axis='y', labelcolor='g')
    
    # Add title and legend
    ax.set_title(f'Phase vs Frequency at θ={theta_val:.1f}°, φ={phi_val:.1f}°\n'
                f'Component: {component}')
    
    # Combine legends
    lines = line1
    if electrical_lengths:
        lines += line2
    if group_delays:
        lines += line3
    labels = [l.get_label() for l in lines]
    ax.legend(lines, labels, loc='upper left')
    
    finish_layout(fig)
    return fig

def plot_pattern_2d_polar(
    pattern: FarFieldSpherical,
    frequency: Optional[float] = None,
    component: str = 'e_co',
    value_type: Literal['gain', 'phase', 'axial_ratio'] = 'gain',
    unwrap_phase: bool = True,
    normalize: bool = False,
    interpolation: Literal['none', 'bicubic'] = 'none',
    interpolation_factor: int = 4,
    ax: Optional[plt.Axes] = None,
    fig_size: Tuple[float, float] = (8, 8),
    title: Optional[str] = None,
    colorbar: bool = True,
    vmin: Optional[float] = None,
    vmax: Optional[float] = None,
    cmap: str = 'turbo',
    statistic: Optional[str] = None,
    percentile_range: Tuple[float, float] = (25, 75),
    projection: str = 'polar',
    contour_levels: Optional[List[float]] = None,
    region: Optional[Any] = None,
    map_extent: Optional[Tuple[float, float, float, float]] = None,
) -> Tuple[plt.Figure, Optional[Any]]:
    """
    Create a 2D color plot of the antenna pattern using polar projection.

    With ``statistic`` set, ``frequency`` may be a list and the map shows,
    at every (theta, phi), that statistic across the selected frequencies:
    'mean', 'median' or 'rms' (mean and RMS of gain are taken on linear
    power, as in plot_pattern_statistics), 'std' (the standard deviation)
    or 'percentile' (the spread between the two percentiles of
    ``percentile_range``).

    ``projection`` is 'polar' (theta radial, on polar axes) or one of the
    Cartesian maps 'theta_phi', 'uv' (sine space, front hemisphere) or
    'azel' (see farfield_spherical.projections); the Cartesian maps need a
    plain axes. ``contour_levels`` draws contour lines: for gain they are
    dB relative to the map's peak (e.g. [-3, -10]), otherwise values.
    ``region`` (a farfield_spherical region or its dict) outlines a
    coverage region on the map. ``map_extent`` (x0, x1, y0, y1) is the
    window the u-v or az/el map is resampled over; by default the part the
    data covers, so a pattern measured to a few degrees fills the map.
    
    Automatically detects if pattern data is in 'central' format (common for antenna
    measurements) and temporarily converts to 'sided' format for proper 2D polar 
    visualization covering the full sphere.
    
    In the polar projection:
    - Theta becomes the radial coordinate (distance from center)  
    - Phi becomes the angular coordinate
    - Boresight (theta=0°) is at the center
    
    Args:
        pattern: FarFieldSpherical object
        frequency: Specific frequency to plot in Hz, or None to use first frequency
        component: Field component ('e_co', 'e_cx', 'e_theta', 'e_phi')
        value_type: Type of value to plot ('gain', 'phase', or 'axial_ratio')
        unwrap_phase: If True and value_type is 'phase', unwrap phase discontinuities
        ax: Optional matplotlib axes with polar projection, or None to create new
        fig_size: Figure size as (width, height) in inches  
        title: Optional title for the plot
        colorbar: If True, add colorbar to the plot
        vmin: Minimum value for color scale (auto if None)
        vmax: Maximum value for color scale (auto if None)
        cmap: Colormap name for the plot
        
    Returns:
        Tuple[matplotlib.Figure, colorbar]: The created figure and colorbar objects
        
    Raises:
        ValueError: If component or value_type is invalid
    """
    # Validate inputs
    valid_components = ['e_co', 'e_cx', 'e_theta', 'e_phi']
    if component not in valid_components:
        raise ValueError(f"Invalid component: {component}. Must be one of {valid_components}")
    
    valid_value_types = list(VALUE_TYPES)
    if value_type not in valid_value_types:
        raise ValueError(f"Invalid value_type: {value_type}. Must be one of {valid_value_types}")
    
    # Special case: axial ratio only works with co/cx components
    if value_type == 'axial_ratio' and component not in ['e_co', 'e_cx']:
        raise ValueError("Axial ratio plotting requires component to be 'e_co' or 'e_cx'")

    # Create a working copy of the pattern to avoid modifying the original
    plot_pattern = pattern.copy()

    # Auto-convert non-uniform theta patterns to uniform for 2D polar plot
    if not plot_pattern.has_uniform_theta:
        import warnings
        warnings.warn("Pattern has non-uniform theta. Auto-converting to uniform grid for 2D polar plot.")
        plot_pattern = plot_pattern.to_uniform_theta()
    
    # Bring the pattern to sided format (theta >= 0, phi 0..360) with the
    # library transform, which pairs cuts by phi value, folds cuts outside the
    # expected range and merges duplicates. The heuristic this replaces
    # classified the format from theta_min and phi_max alone, so a central
    # pattern with only a few cuts (phi_max = 90, say) matched neither case
    # and was drawn with its negative theta values used directly as radii.
    from farfield_spherical import detect_coordinate_format

    source_format = detect_coordinate_format(plot_pattern)
    plot_pattern.transform_coordinates('sided')
    theta_angles = plot_pattern.theta_angles
    phi_angles = plot_pattern.phi_angles
    logger.debug("2D polar: %s input -> sided grid theta %.1f..%.1f, phi %.1f..%.1f (%d cuts)",
                 source_format, theta_angles.min(), theta_angles.max(),
                 phi_angles.min(), phi_angles.max(), len(phi_angles))

    # Handle frequency selection
    frequencies = plot_pattern.frequencies
    if statistic is not None:
        wanted = [frequencies[0]] if frequency is None else list(np.atleast_1d(frequency))
        stat_idx = sorted({int(find_nearest(frequencies, f)[1]) for f in wanted})
        freq_idx = stat_idx[0]
        selected_frequency = frequencies[freq_idx]
    elif frequency is None:
        freq_idx = 0
        selected_frequency = frequencies[0]
    else:
        if not np.isscalar(frequency):
            frequency = list(frequency)[0]
        selected_frequency, freq_idx = find_nearest(frequencies, frequency)

    # Extract data based on value_type and component
    if value_type == 'axial_ratio':
        # Get axial ratio data [freq, theta, phi] 
        data_3d = plot_pattern.get_axial_ratio()
        plot_data = data_3d[freq_idx, :, :]
        units = 'dB'
        default_title = f'Axial Ratio at {selected_frequency/1e9:.2f} GHz'
    elif value_type == 'gain':
        # Get gain data in dB
        data_3d = plot_pattern.get_gain_db(component)
        plot_data = data_3d[freq_idx, :, :]
        units = 'dB'
        comp_label = component.replace('_', '-').upper()
        default_title = f'{comp_label} Gain at {selected_frequency/1e9:.2f} GHz'
    elif value_type == 'phase':
        # Get phase data in degrees
        data_3d = plot_pattern.get_phase(component, unwrapped=unwrap_phase)
        plot_data = data_3d[freq_idx, :, :]
        units = 'degrees'
        comp_label = component.replace('_', '-').upper()
        default_title = f'{comp_label} Phase at {selected_frequency/1e9:.2f} GHz'
    elif value_type == 'group_delay':
        data_3d = _component_values(plot_pattern, component, 'group_delay',
                                     list(range(len(frequencies))))
        plot_data = data_3d[freq_idx, :, :]
        units = 'ns'
        comp_label = component.replace('_', '-').upper()
        default_title = f'{comp_label} Group Delay at {selected_frequency/1e9:.2f} GHz'

    spread = False
    if statistic is not None:
        stack = np.asarray(data_3d[stat_idx, :, :], dtype=float)
        plot_data, stat_name, spread = statistic_reduce(stack, value_type, statistic,
                                                        percentile_range)
        what = {'gain': 'Gain', 'phase': 'Phase', 'axial_ratio': 'Axial Ratio',
                'group_delay': 'Group Delay'}[value_type]
        lo, hi = frequencies[stat_idx[0]] / 1e9, frequencies[stat_idx[-1]] / 1e9
        default_title = (f"{stat_name} {what} across {len(stat_idx)} frequencies "
                         f"({lo:.2f}–{hi:.2f} GHz)")
        value_type_label = f"{stat_name} {what.lower()}"

    # apply normalization if requested (a spread has no reference to normalize to)
    if spread:
        pass
    elif normalize and value_type == 'gain':
        peak_value = np.max(plot_data)
        plot_data = plot_data - peak_value
    elif normalize and value_type == 'phase':
        # Normalize phase to boresight (theta=0)
        boresight_idx = np.argmin(np.abs(theta_angles))
        ref_phase = plot_data[boresight_idx, 0]  # Boresight theta, first phi
        plot_data = plot_data - ref_phase

    plot_data = np.asarray(plot_data, dtype=float)
    if region is not None and isinstance(region, dict):
        from farfield_spherical import region_from_dict
        region = region_from_dict(region)
    absolute_levels = None
    if contour_levels:
        levels = sorted(float(v) for v in contour_levels)
        relative = value_type == 'gain' and not spread
        base = float(np.nanmax(plot_data[np.isfinite(plot_data)])) if relative else 0.0
        absolute_levels = (levels, [base + v for v in levels], relative)

    if projection != 'polar':
        return _plot_map_cartesian(
            ax, fig_size, theta_angles, phi_angles, plot_data, projection, value_type,
            cmap, vmin, vmax, title or default_title, colorbar, units,
            f'{value_type_label} ({units})' if statistic is not None else
            f"{VALUE_PREFIX.get(value_type, value_type).replace('AR', 'Axial ratio')} ({units})",
            absolute_levels, region, map_extent)

    # Ensure phi_angles are sorted and data columns match the sorted order
    phi_sort_idx = np.argsort(phi_angles)
    phi_sorted = phi_angles[phi_sort_idx]
    plot_data_sorted = plot_data[:, phi_sort_idx]

    # Handle phi wrapping for seamless polar plot closure
    # Check if phi already spans close to 0-360
    phi_min, phi_max = phi_sorted[0], phi_sorted[-1]
    phi_span = phi_max - phi_min

    # Only attempt to close the circle if phi spans most of the azimuth (> 300°)
    # For partial plots (like central format with phi 0-179°), don't force closure
    if phi_span > 300:
        if phi_max >= 359.99:
            # Phi already includes 360°, no need to append
            phi_wrapped = phi_sorted.copy()
            plot_data_wrapped = plot_data_sorted.copy()
        else:
            # Append 360° with data from phi≈0 to close the circle
            phi_wrapped = np.append(phi_sorted, 360.0)
            # Find index closest to 0 degrees for the wrap data
            idx_near_zero = np.argmin(np.abs(phi_sorted))
            plot_data_wrapped = np.hstack([plot_data_sorted, plot_data_sorted[:, idx_near_zero:idx_near_zero+1]])
    else:
        # Partial phi coverage - don't try to close the circle
        phi_wrapped = phi_sorted.copy()
        plot_data_wrapped = plot_data_sorted.copy()

    # Apply bicubic interpolation if requested (for smoother plots)
    if interpolation == 'bicubic':
        from scipy.interpolate import RectBivariateSpline

        # Create finer grids with interpolation_factor upsampling
        theta_fine = np.linspace(theta_angles[0], theta_angles[-1],
                                 len(theta_angles) * interpolation_factor)
        # Interpolate phi from 0 to 360 to maintain continuity
        phi_fine = np.linspace(phi_wrapped[0], phi_wrapped[-1],
                               len(phi_wrapped) * interpolation_factor)

        # Create cubic spline interpolator (kx=3, ky=3 for bicubic)
        # Use the wrapped data so spline knows about continuity at 0°/360°
        spline = RectBivariateSpline(theta_angles, phi_wrapped, plot_data_wrapped, kx=3, ky=3)

        # Interpolate data onto finer grid
        plot_data_wrapped = spline(theta_fine, phi_fine)
        theta_angles = theta_fine
        phi_wrapped = phi_fine

    # Create figure and axes if not provided
    if ax is None:
        fig, ax = plt.subplots(figsize=fig_size, subplot_kw=dict(projection='polar'))
    else:
        fig = ax.figure
        if ax.name != 'polar':
            raise ValueError("Provided axes must have polar projection")

    # Convert wrapped phi to radians for polar plotting
    phi_rad_wrapped = np.deg2rad(phi_wrapped)

    # Create coordinate meshgrids with wrapped phi
    theta_mesh, phi_mesh = np.meshgrid(theta_angles, phi_rad_wrapped, indexing='ij')

    # Create the polar color plot
    # Note: pcolormesh expects (phi, theta) order for polar coordinates
    im = ax.pcolormesh(phi_mesh.T, theta_mesh.T, plot_data_wrapped.T,
                       cmap=cmap, vmin=vmin, vmax=vmax, shading='auto',
                       edgecolors='face', linewidth=0, rasterized=True)
    
    if absolute_levels is not None:
        _draw_contours(ax, phi_mesh.T, theta_mesh.T, plot_data_wrapped.T, absolute_levels)
    if region is not None:
        inside = region.contains(theta_mesh, np.degrees(phi_mesh)).astype(float)
        ax.contour(phi_mesh.T, theta_mesh.T, inside.T, levels=[0.5], colors='white',
                   linewidths=1.5, linestyles='--')

    # Configure polar plot
    ax.set_theta_zero_location('N')  # Put phi=0 at top
    ax.set_theta_direction(-1)       # Clockwise phi direction (standard antenna convention)
    
    # Set radial axis label and limits
    ax.set_ylabel('Theta (degrees)', labelpad=30)
    ax.set_ylim(0, np.max(theta_angles))
    
    # Set angular axis ticks (phi in degrees)
    ax.set_thetagrids(np.arange(0, 360, 45))
    
    # Add title
    if title is None:
        title = default_title
    ax.set_title(title, pad=20)
    
    # Add colorbar with improved formatting
    cbar = None
    if colorbar:
        cbar = ax.figure.colorbar(im, ax=ax, shrink=0.8, pad=0.1, format='%.1f')
        if statistic is not None:
            cbar.set_label(f'{value_type_label} ({units})')
        else:
            cbar.set_label(f"{VALUE_PREFIX.get(value_type, value_type).replace('AR', 'Axial ratio')} ({units})")
        cbar.ax.tick_params(labelsize=9)
    
    # Adjust layout
    finish_layout(ax.figure)
    
    return fig, cbar