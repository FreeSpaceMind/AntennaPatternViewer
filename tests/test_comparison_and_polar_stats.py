"""
The theta-axis comparison follows the Component and every selected
frequency; statistics on the 2D polar format draw a statistic map.
"""
import numpy as np
import pytest
from matplotlib.figure import Figure

from tests.conftest import make_pattern

FREQS = np.array([8e9, 10e9, 12e9])


class TestThetaComparison:
    def test_component_is_honoured(self):
        from antenna_pattern_viewer.plotting import _component_values, plot_multiple_patterns

        a = make_pattern(freqs=FREQS)
        ax = Figure().add_subplot(111)
        plot_multiple_patterns([a], ['A'], frequencies=[8e9], phi_angles=[[45.0]],
                               component='e_cx', ax=ax)
        expected = _component_values(a, 'e_cx', 'gain', [0])[0][:, 3]
        assert np.allclose(ax.get_lines()[0].get_ydata(), expected)

    def test_every_selected_frequency_is_drawn(self):
        from antenna_pattern_viewer.plotting import plot_multiple_patterns, trace_name

        ax = Figure().add_subplot(111)
        plot_multiple_patterns([make_pattern(freqs=FREQS), make_pattern(freqs=FREQS)], ['A', 'B'],
                               frequencies=[[8e9, 12e9]], phi_angles=[[0.0]], ax=ax)
        lines = ax.get_lines()
        assert len(lines) == 4
        # Colour per pattern, line style per frequency, one legend entry each
        assert [l.get_label() for l in lines] == ['A, 8000.0 MHz', 'A, 12000.0 MHz',
                                                 'B, 8000.0 MHz', 'B, 12000.0 MHz']
        assert lines[0].get_linestyle() == '-' and lines[1].get_linestyle() == '--'
        assert lines[0].get_color() == lines[1].get_color() != lines[2].get_color()
        assert trace_name(lines[1]) == 'A: f=12000.0 MHz, φ=0.0°'

    def test_one_frequency_keeps_one_entry_per_pattern(self):
        from antenna_pattern_viewer.plotting import plot_multiple_patterns

        ax = Figure().add_subplot(111)
        plot_multiple_patterns([make_pattern(freqs=FREQS)], ['A'], frequencies=[[8e9]],
                               phi_angles=[[0.0, 90.0]], show_cross_pol=True, ax=ax)
        assert [l.get_label() for l in ax.get_lines()] == ['A', 'A (cross-pol)', '_nolegend_',
                                                          '_nolegend_']
        assert ax.get_lines()[1].get_linestyle() == '--'

    def test_widget_passes_all_frequencies_and_component(self, qapp):
        from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

        w = PlotWidget()
        w.update_comparison_plot([make_pattern(freqs=FREQS), make_pattern(freqs=FREQS)], ['a', 'b'],
                                 frequencies=list(FREQS), phi_angles=[0.0], value_type='gain',
                                 show_cross_pol=False, component='e_cx')
        assert len(w._data_axes[0].get_lines()) == 6
        w.replot_current_data()
        assert len(w._data_axes[0].get_lines()) == 6

    def test_cursors_reach_unlabelled_comparison_traces(self, qapp):
        from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

        w = PlotWidget()
        w.update_comparison_plot([make_pattern(freqs=FREQS)], ['a'], frequencies=list(FREQS),
                                 phi_angles=[0.0], value_type='gain', show_cross_pol=False)
        names = [w.cursors._line_name(l) for l in w._data_axes[0].get_lines()]
        assert all(names) and len(set(names)) == 3


class TestPolarStatistics:
    def _map(self, statistic, value_type='gain'):
        from antenna_pattern_viewer.plotting import plot_pattern_2d_polar

        ax = Figure().add_subplot(111, projection='polar')
        p = make_pattern(freqs=FREQS)
        _f, cbar = plot_pattern_2d_polar(p, frequency=list(FREQS), statistic=statistic,
                                         value_type=value_type, ax=ax)
        return p, ax, cbar

    def test_mean_is_taken_on_linear_power(self):
        from antenna_pattern_viewer.plotting import statistic_reduce

        stack = np.array([[0.0], [-10.0]])
        mean, name, spread = statistic_reduce(stack, 'gain', 'mean')
        assert mean[0] == pytest.approx(10 * np.log10(0.55)) and not spread

    def test_spreads(self):
        from antenna_pattern_viewer.plotting import statistic_reduce

        stack = np.array([[0.0], [1.0], [2.0], [3.0], [4.0]])
        std, _n, spread = statistic_reduce(stack, 'gain', 'std')
        assert spread and std[0] == pytest.approx(np.std([0, 1, 2, 3, 4]))
        pr, _n, _s = statistic_reduce(stack, 'gain', 'percentile', (25, 75))
        assert pr[0] == pytest.approx(2.0)

    @pytest.mark.parametrize('statistic', ['mean', 'median', 'rms', 'std', 'percentile'])
    def test_map_draws_with_a_labelled_colourbar(self, statistic):
        _p, ax, cbar = self._map(statistic)
        assert 'across 3 frequencies' in ax.get_title()
        assert cbar is not None and ax.collections

    def test_widget_draws_a_map_not_lines(self, qapp):
        from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

        w = PlotWidget()
        w.update_plot(pattern=make_pattern(freqs=FREQS), frequencies=list(FREQS), phi_angles=[0.0],
                      value_type='gain', show_cross_pol=False, unwrap_phase=True,
                      plot_format='2d_polar', component='e_co', statistics_enabled=True,
                      statistic_type='median')
        ax = w._data_axes[0]
        assert hasattr(ax, 'set_theta_zero_location')
        assert not ax.get_lines() and ax.collections
        assert w.current_colorbar is not None
        assert 'Median' in ax.get_title()
