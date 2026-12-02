"""
Plots against frequency: the response in fixed (theta, phi) directions,
through the plotting functions, the plot widget, the 2D plot tab with
processing and comparison, and the View panel.
"""
import numpy as np
import pytest
from matplotlib.figure import Figure

from tests.conftest import make_pattern

FREQS = np.linspace(8e9, 12e9, 9)


def _ax():
    return Figure().add_subplot(111)


# ---------------------------------------------------------------- functions

class TestFrequencyResponse:
    def test_values_are_the_cube_at_the_nearest_grid_point(self):
        from antenna_pattern_viewer.plotting import frequency_response

        p = make_pattern(freqs=FREQS)
        freqs, series = frequency_response(p, theta=[9.0, 21.0], phi=[44.0])
        assert np.allclose(freqs, FREQS)
        assert [(t, ph) for t, ph, _v in series] == [(10.0, 45.0), (20.0, 45.0)]
        ti = int(np.argmin(np.abs(p.theta_angles - 20.0)))
        pj = int(np.argmin(np.abs(p.phi_angles - 45.0)))
        expected = 20 * np.log10(np.abs(p.data.e_co.values[:, ti, pj]))
        assert np.allclose(series[1][2], expected)

    def test_duplicate_directions_collapse(self):
        from antenna_pattern_viewer.plotting import frequency_response

        _f, series = frequency_response(make_pattern(freqs=FREQS), theta=[0.0, 1.0], phi=[0.0])
        assert len(series) == 1

    def test_phase_is_unwrapped_along_frequency(self):
        from antenna_pattern_viewer.plotting import frequency_response

        p = make_pattern(freqs=FREQS)
        # A linear phase that wraps several times across the band
        ramp = np.exp(-1j * np.linspace(0, 6 * np.pi, len(FREQS)))[:, None, None]
        for name in ('e_theta', 'e_phi'):
            p.data[name].values[...] = p.data[name].values * ramp
        p.assign_polarization(p.polarization)
        _f, wrapped = frequency_response(p, 0.0, 0.0, value_type='phase', unwrap_phase=False)
        _f, unwrapped = frequency_response(p, 0.0, 0.0, value_type='phase', unwrap_phase=True)
        assert np.all(np.abs(wrapped[0][2]) <= 180.0)
        assert np.all(np.diff(unwrapped[0][2]) < 0)          # monotonic, no jumps
        assert unwrapped[0][2][-1] - unwrapped[0][2][0] == pytest.approx(-1080.0, abs=1e-6)

    def test_axial_ratio_of_linear_polarization_is_large(self):
        from antenna_pattern_viewer.plotting import frequency_response

        _f, series = frequency_response(make_pattern(freqs=FREQS), 0.0, 0.0,
                                        value_type='axial_ratio')
        assert np.all(series[0][2] > 30.0)


class TestFrequencyPlots:
    def test_cut_draws_one_trace_per_direction(self):
        from antenna_pattern_viewer.plotting import plot_pattern_cut

        ax = _ax()
        plot_pattern_cut(make_pattern(freqs=FREQS), theta=[0.0, 10.0], phi=[0.0, 90.0],
                         x_axis='frequency', show_cross_pol=True, ax=ax, pattern_name='P')
        labels = [line.get_label() for line in ax.get_lines()]
        assert len(labels) == 8 and labels[0] == 'θ=0.0°, φ=0.0°'
        assert labels[1] == 'θ=0.0°, φ=0.0° (cross)'
        assert np.allclose(ax.get_lines()[0].get_xdata(), FREQS / 1e6)
        assert ax.get_xlabel() == 'Frequency (MHz)'
        assert {line.get_gid() for line in ax.get_lines()} == {'P'}

    def test_normalize_puts_the_highest_trace_at_zero(self):
        from antenna_pattern_viewer.plotting import plot_pattern_cut

        ax = _ax()
        plot_pattern_cut(make_pattern(freqs=FREQS), theta=[0.0, 10.0], phi=[0.0],
                         x_axis='frequency', show_cross_pol=False, normalize=True, ax=ax)
        top = max(np.nanmax(line.get_ydata()) for line in ax.get_lines())
        assert top == pytest.approx(0.0)

    def test_unknown_axis_is_rejected(self):
        from antenna_pattern_viewer.plotting import plot_pattern_cut

        with pytest.raises(ValueError):
            plot_pattern_cut(make_pattern(), x_axis='phi', ax=_ax())

    def test_statistics_across_directions(self):
        from antenna_pattern_viewer.plotting import frequency_response, plot_pattern_statistics

        p = make_pattern(freqs=FREQS)
        ax = _ax()
        plot_pattern_statistics(p, x_axis='frequency', theta=[0.0, 10.0, 20.0], phi=[0.0],
                                statistic='median', show_range=True, ax=ax)
        median = ax.get_lines()[0]
        _f, series = frequency_response(p, [0.0, 10.0, 20.0], [0.0])
        assert np.allclose(median.get_ydata(), np.median([s[2] for s in series], axis=0))
        assert np.allclose(median.get_xdata(), FREQS / 1e6)
        assert '3 directions' in median.get_label() or '(3)' in median.get_label()

    def test_comparison_uses_each_patterns_own_frequencies(self):
        from antenna_pattern_viewer.plotting import plot_multiple_patterns

        a, b = make_pattern(freqs=FREQS), make_pattern(freqs=np.array([9e9, 10e9, 11e9]))
        ax = _ax()
        plot_multiple_patterns([a, b], ['A', 'B'], phi_angles=[[0.0]], theta_angles=[10.0],
                               x_axis='frequency', ax=ax)
        lines = ax.get_lines()
        assert [len(line.get_xdata()) for line in lines] == [len(FREQS), 3]
        assert [line.get_gid() for line in lines] == ['A', 'B']

    def test_comparison_honours_the_component(self):
        from antenna_pattern_viewer.plotting import frequency_response, plot_multiple_patterns

        a = make_pattern(freqs=FREQS)
        ax = _ax()
        plot_multiple_patterns([a], ['A'], phi_angles=[[45.0]], theta_angles=[30.0],
                               x_axis='frequency', component='e_cx', ax=ax)
        _f, cx = frequency_response(a, 30.0, 45.0, 'e_cx')
        assert np.allclose(ax.get_lines()[0].get_ydata(), cx[0][2])

    def test_small_multiples_has_a_panel_per_phi(self):
        from antenna_pattern_viewer.plot_layouts import plot_small_multiples

        axes = plot_small_multiples(make_pattern(freqs=FREQS), None, [0.0, 45.0, 90.0],
                                    theta=[0.0, 10.0], x_axis='frequency', fig=Figure())
        assert [a.get_title() for a in axes] == ['φ=0.0°', 'φ=45.0°', 'φ=90.0°']
        assert all(len(a.get_lines()) == 2 for a in axes)

    def test_amplitude_phase_against_frequency(self):
        from antenna_pattern_viewer.plot_layouts import plot_amplitude_phase

        amp, phase = plot_amplitude_phase(make_pattern(freqs=FREQS), None, [0.0], theta=[10.0],
                                          x_axis='frequency', fig=Figure())
        assert phase.get_xlabel() == 'Frequency (MHz)'
        assert len(amp.get_lines()) == len(phase.get_lines()) == 1


# ------------------------------------------------------------------- widget

def base(**overrides):
    params = dict(frequencies=[FREQS[0]], phi_angles=[0.0, 90.0], theta_angles=[0.0, 10.0],
                  value_type='gain', show_cross_pol=False, unwrap_phase=True,
                  plot_format='freq_cut', component='e_co')
    params.update(overrides)
    return params


@pytest.fixture
def widget(qapp):
    from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

    return PlotWidget()


class TestPlotWidget:
    @pytest.mark.parametrize('fmt, n_axes', [('freq_cut', 1), ('freq_amp_phase', 2),
                                              ('freq_small_multiples', 2), ('sweep', 1)])
    def test_frequency_views_draw(self, widget, fmt, n_axes):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format=fmt))
        assert len(widget._data_axes) == n_axes
        assert widget._data_axes[-1].get_xlabel() == 'Frequency (MHz)'
        assert not any('Error plotting' in t.get_text() for a in widget.figure.axes for t in a.texts)

    def test_theta_selection_survives_a_replot(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(theta_angles=[30.0]))
        widget.replot_current_data()
        assert widget._data_axes[0].get_lines()[0].get_label().startswith('θ=30.0°')

    def test_statistics_against_frequency(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(), statistics_enabled=True,
                           statistic_type='mean')
        ax = widget._data_axes[0]
        assert ax.get_xlabel() == 'Frequency (MHz)'
        assert 'directions' in ax.get_title()

    def test_strip_tools_follow_the_view(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        assert widget.markers_check.isVisibleTo(widget)      # the marker table works here too
        assert widget.masks_btn.isVisibleTo(widget)          # masks against frequency
        assert widget.cursors_check.isVisibleTo(widget)
        assert widget.x_phi_min_edit.isVisibleTo(widget)
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format='1d_cut'))
        assert widget.markers_check.isVisibleTo(widget)

    def test_limits_and_styles_are_separate_from_theta_cuts(self, widget, monkeypatch):
        from antenna_pattern_viewer.plot_style import PlotStyle

        monkeypatch.setattr(widget, '_save_styles', lambda: None)   # keep user settings clean

        p = make_pattern(freqs=FREQS)
        widget.update_plot(pattern=p, **base(plot_format='1d_cut'))
        widget.x_phi_min_edit.setText('-30')
        widget.update_plot(pattern=p, **base())
        assert widget.x_phi_min_edit.text() == ''
        assert widget._data_axes[0].get_xlim()[0] > 7000      # not pinned to -30 degrees
        widget.update_plot(pattern=p, **base(plot_format='1d_cut'))
        assert widget.x_phi_min_edit.text() == '-30'
        assert 'freq_cut' in widget.styles and widget.styles['freq_cut'] is not widget.styles['1d_cut']
        widget.set_style(PlotStyle(title='Response'), 'freq_cut')
        widget.update_plot(pattern=p, **base())
        assert widget._data_axes[0].get_title() == 'Response'
        widget.update_plot(pattern=p, **base(plot_format='1d_cut'))
        assert widget._data_axes[0].get_title() != 'Response'

    def test_cursor_readout_is_in_megahertz(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        cursors = widget.cursors
        cursors._pinned = [(9000.0, -1.0, 'a', 0), (10000.0, -2.0, 'a', 0)]
        text = cursors.delta_text()
        assert 'f = 9000.00 MHz' in text and 'Δf = 1000.00 MHz' in text
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format='1d_cut'))
        cursors._pinned = [(10.0, -1.0, 'a', 0)]
        assert 'θ = 10.00°' in cursors.delta_text()

    def test_plotted_data_export_reads_frequency(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(theta_angles=[0.0]))
        x_label, _y, traces = widget.get_plotted_data()
        assert x_label == 'Frequency (MHz)' and len(traces) == 2
        assert np.allclose(traces[0][1], FREQS / 1e6)


# ------------------------------------------------- tab: processing, comparison

class TestPlot2DTab:
    @pytest.fixture
    def tab(self, qapp, model):
        from antenna_pattern_viewer.widgets.plot_2d_widget import Plot2DWidget

        return Plot2DWidget(model)

    def _show_frequency(self, model, theta=(0.0,), phi=(0.0,)):
        model.update_view_params({'plot_type': 'freq_cut', 'selected_theta': list(theta),
                                  'selected_phi': list(phi), 'show_cross_pol': False})

    def test_processing_reaches_the_frequency_plot(self, tab, model, instance_factory):
        model.add_instance(instance_factory('a', freqs=FREQS))
        self._show_frequency(model)
        before = tab.plot_widget._data_axes[0].get_lines()[0].get_ydata().copy()
        model.set_amplitude_normalization('peak')
        after = tab.plot_widget._data_axes[0].get_lines()[0].get_ydata()
        assert not np.allclose(before, after)
        assert np.nanmax(after) == pytest.approx(0.0, abs=1e-6)

    def test_comparison_overlays_patterns_against_frequency(self, tab, model, instance_factory):
        a = instance_factory('a', freqs=FREQS)
        b = instance_factory('b', freqs=np.array([9e9, 10e9, 11e9]))
        model.add_instance(a)
        model.add_instance(b)
        model.add_to_comparison(b.instance_id)
        self._show_frequency(model, theta=(10.0,))
        widget = tab.plot_widget
        assert widget.current_plot_format == 'freq_cut'
        assert widget.pattern_names() == ['a', 'b']
        assert widget._data_axes[0].get_xlabel() == 'Frequency (MHz)'
        # Statistics replace the comparison, as against theta
        model.update_view_params({'statistics_enabled': True})
        assert widget._comparison_args is None

    def test_theta_comparison_is_unchanged(self, tab, model, instance_factory):
        a, b = instance_factory('a'), instance_factory('b')
        model.add_instance(a)
        model.add_instance(b)
        model.add_to_comparison(b.instance_id)
        model.update_view_params({'plot_type': '1d_cut', 'selected_phi': [0.0]})
        assert tab.plot_widget._data_axes[0].get_xlabel() == 'Theta (degrees)'
        assert tab.plot_widget.pattern_names() == ['a', 'b']


# ------------------------------------------------------------------ panel

class TestViewPanel:
    @pytest.fixture
    def panel(self, qapp, model):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        p = make_pattern(theta=np.arange(-180, 181, 5.0), phi=np.arange(0, 180, 15.0), freqs=FREQS)
        model.set_pattern(p)
        panel.on_pattern_loaded(p)
        return panel

    def test_x_axis_switches_formats_and_selections(self, panel):
        assert panel.get_plot_format() == '1d_cut'
        assert panel.freq_group.isVisibleTo(panel) and not panel.theta_group.isVisibleTo(panel)
        panel.x_axis_combo.setCurrentIndex(panel.x_axis_combo.findData('frequency'))
        assert panel.get_plot_format() == 'freq_cut'
        keys = [panel.plot_format_combo.itemData(i) for i in range(panel.plot_format_combo.count())]
        assert keys == ['freq_cut', 'freq_amp_phase', 'freq_small_multiples', 'sweep']
        assert panel.theta_group.isVisibleTo(panel) and not panel.freq_group.isVisibleTo(panel)

    def test_switching_axis_keeps_the_layout(self, panel):
        panel.set_plot_format('amp_phase')
        panel.x_axis_combo.setCurrentIndex(panel.x_axis_combo.findData('frequency'))
        assert panel.get_plot_format() == 'freq_amp_phase'
        panel.set_plot_format('sweep')
        panel.x_axis_combo.setCurrentIndex(panel.x_axis_combo.findData('theta'))
        assert panel.get_plot_format() == 'amp_phase'       # last theta format

    def test_theta_defaults_to_boresight(self, panel):
        assert panel.get_selected_theta_angles() == [0.0]
        assert panel.get_current_parameters()['selected_theta'] == [0.0]

    def test_statistics_group_follows_the_view(self, panel):
        panel.set_plot_format('freq_cut')
        assert panel.stats_group.isEnabled()
        assert 'directions' in panel.statistics_hint.text()
        panel.set_plot_format('freq_amp_phase')
        assert not panel.stats_group.isEnabled()

    def test_parameters_round_trip(self, panel):
        panel.apply_parameters({'plot_type': 'freq_small_multiples', 'selected_theta': [-10.0, 20.0],
                                'selected_phi': [45.0]})
        params = panel.get_current_parameters()
        assert params['plot_type'] == 'freq_small_multiples'
        assert params['selected_theta'] == [-10.0, 20.0]
        assert panel.get_x_axis() == 'frequency'

    def test_legacy_sweep_session_opens_on_the_frequency_axis(self, panel):
        panel.apply_parameters({'plot_type': 'sweep', 'sweep_metric': 'hpbw'})
        assert panel.get_x_axis() == 'frequency' and panel.get_plot_format() == 'sweep'
        assert panel.sweep_row.isVisibleTo(panel)

    def test_processing_keeps_the_theta_selection(self, panel, model):
        panel.apply_parameters({'plot_type': 'freq_cut', 'selected_theta': [30.0]})
        model.set_amplitude_normalization('peak')
        panel.on_pattern_modified(model.pattern)
        assert panel.get_selected_theta_angles() == [30.0]
