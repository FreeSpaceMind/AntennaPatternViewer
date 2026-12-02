"""
Group delay, whole-pattern metrics (directivity, efficiencies, coverage),
the coverage distribution, 2D map projections and contours, and masks
against frequency: through the plotting functions, the plot widget, the 2D
plot tab with comparison, and the View panel.
"""
import numpy as np
import pytest
from matplotlib.figure import Figure

from tests.conftest import make_pattern

FREQS = np.linspace(8e9, 12e9, 9)
CONE = {'kind': 'cone', 'theta': 0.0, 'phi': 0.0, 'half_angle': 20.0}


def base(**overrides):
    params = dict(frequencies=[FREQS[0]], phi_angles=[0.0], theta_angles=[0.0],
                  value_type='gain', show_cross_pol=False, unwrap_phase=True,
                  plot_format='freq_cut', component='e_co')
    params.update(overrides)
    return params


@pytest.fixture
def widget(qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import QSettings
    from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

    monkeypatch.setattr(PlotWidget, '_settings',
                        lambda self: QSettings(str(tmp_path / 's.ini'), QSettings.Format.IniFormat))
    return PlotWidget()


def delayed_pattern(tau=0.5e-9):
    # 0.5 ns over 500 MHz steps is a 1.6 rad phase step: resolvable (below pi)
    p = make_pattern(freqs=FREQS)
    ramp = np.exp(-2j * np.pi * FREQS * tau)[:, None, None]
    for name in ('e_theta', 'e_phi'):
        p.data[name].values[...] = p.data[name].values * ramp
    p.assign_polarization(p.polarization)
    return p


class TestGroupDelay:
    def test_frequency_response(self):
        from antenna_pattern_viewer.plotting import frequency_response

        _f, series = frequency_response(delayed_pattern(), 0.0, 0.0, value_type='group_delay')
        assert np.allclose(series[0][2], 0.5, atol=1e-6)            # ns

    def test_theta_cut_and_map(self, widget):
        widget.update_plot(pattern=delayed_pattern(), **base(plot_format='1d_cut',
                                                            value_type='group_delay',
                                                            frequencies=[10e9]))
        ax = widget._data_axes[0]
        assert ax.get_ylabel() == 'Group Delay (ns)'
        assert np.allclose(ax.get_lines()[0].get_ydata()[:5], 0.5, atol=1e-6)
        widget.update_plot(pattern=delayed_pattern(), **base(plot_format='2d_polar',
                                                            value_type='group_delay'))
        assert 'ns' in widget.current_colorbar.ax.get_ylabel()

    def test_one_frequency_is_an_error_not_a_crash(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=np.array([10e9])),
                           **base(plot_format='1d_cut', value_type='group_delay'))
        assert any('two frequencies' in t.get_text() for t in widget.figure.axes[0].texts)

    def test_panel_offers_it(self, qapp, model, pattern):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        panel.apply_parameters({'value_type': 'group_delay'})
        assert panel.get_value_type() == 'group_delay'


class TestMetricSweep:
    @pytest.mark.parametrize('metric, n_lines', [
        ('directivity', 1), ('radiation_efficiency', 1), ('feed_efficiencies', 5),
        ('aperture_efficiency', 1), ('coverage_min_gain', 1), ('coverage_fraction', 1),
        ('peak_gain', 1)])
    def test_each_metric_draws(self, widget, metric, n_lines):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format='sweep'),
                           sweep_metric=metric, pattern_name='horn',
                           options={'reflector_half_angle': 60.0, 'coverage_region': CONE,
                                    'coverage_threshold': 0.0})
        ax = widget._data_axes[0]
        assert len(ax.get_lines()) == n_lines
        assert not any('Error' in t.get_text() for t in ax.texts)

    def test_feed_efficiency_values_match_the_library(self, widget):
        import farfield_spherical as ffs

        p = make_pattern(freqs=FREQS)
        widget.update_plot(pattern=p, **base(plot_format='sweep'), sweep_metric='taper_efficiency',
                           options={'reflector_half_angle': 45.0})
        expected = 100 * ffs.feed_efficiencies(p, 45.0).taper
        assert np.allclose(widget._data_axes[0].get_lines()[0].get_ydata(), expected)
        assert 'θ₀ = 45°' in widget._data_axes[0].get_title()

    def test_bad_half_angle_shows_the_reason(self, widget):
        partial = make_pattern(theta=np.arange(0, 41, 5.0), freqs=FREQS)
        widget.update_plot(pattern=partial, **base(plot_format='sweep'),
                           sweep_metric='aperture_efficiency', options={'reflector_half_angle': 60})
        assert any('short of the 60' in t.get_text() for t in widget.figure.axes[0].texts)

    def test_comparison_of_a_pattern_metric(self, qapp, model, instance_factory):
        from antenna_pattern_viewer.widgets.plot_2d_widget import Plot2DWidget

        tab = Plot2DWidget(model)
        a, b = instance_factory('a', freqs=FREQS), instance_factory('b', freqs=FREQS, beam_deg=30.0)
        model.add_instance(a)
        model.add_instance(b)
        model.add_to_comparison(b.instance_id)
        model.update_view_params({'plot_type': 'sweep', 'sweep_metric': 'directivity'})
        ax = tab.plot_widget._data_axes[0]
        assert [l.get_label() for l in ax.get_lines()] == ['a', 'b']
        d_a, d_b = (l.get_ydata()[0] for l in ax.get_lines())
        assert d_a > d_b                                    # the narrower beam is more directive


class TestCoverageDistribution:
    def test_view_draws_one_curve_per_frequency(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS),
                           **base(plot_format='coverage_ccdf', frequencies=[8e9, 12e9]),
                           options={'coverage_region': CONE})
        ax = widget._data_axes[0]
        assert len(ax.get_lines()) == 2 and ax.get_ylabel().startswith('Region at or above')
        y = ax.get_lines()[0].get_ydata()
        assert y.max() == pytest.approx(100.0) and np.all(np.diff(y) <= 1e-9)

    def test_comparison(self, qapp, model, instance_factory):
        from antenna_pattern_viewer.widgets.plot_2d_widget import Plot2DWidget

        tab = Plot2DWidget(model)
        a, b = instance_factory('a', freqs=FREQS), instance_factory('b', freqs=FREQS)
        model.add_instance(a)
        model.add_instance(b)
        model.add_to_comparison(b.instance_id)
        model.update_view_params({'plot_type': 'coverage_ccdf', 'coverage_region': CONE,
                                  'selected_frequencies': [8e9]})
        assert tab.plot_widget.pattern_names() == ['a', 'b']

    def test_cursor_and_markers_read_gain(self, widget):
        from antenna_pattern_viewer.pattern_markers import Marker, MarkerConfig

        widget.update_plot(pattern=make_pattern(freqs=FREQS),
                           **base(plot_format='coverage_ccdf'), options={'coverage_region': CONE})
        widget.cursors._pinned = [(-3.0, 50.0, 'x', 0)]
        assert 'G = -3.00 dBi' in widget.cursors.delta_text()
        widget.set_marker_config(MarkerConfig(markers=[Marker(kind='point', axis='gain', x=-5.0)]))
        widget.markers_check.setChecked(True)
        rows = widget.marker_readout.rows()
        assert rows and rows[0][3] == '-5.00 dBi' and rows[0][4].endswith('%')


class TestMaps:
    @pytest.mark.parametrize('projection', ['theta_phi', 'uv', 'azel'])
    def test_cartesian_projections(self, widget, projection):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format='2d_polar'),
                           options={'map_projection': projection, 'contours': True,
                                    'contour_levels': [-3.0, -10.0], 'show_region': True,
                                    'coverage_region': CONE})
        ax = widget._data_axes[0]
        assert not hasattr(ax, 'set_theta_zero_location')
        assert widget.current_colorbar is not None
        assert len(ax.collections) >= 3                    # map, contours, region outline
        assert not widget.x_phi_min_edit.isHidden() and not widget.smooth_check.isVisibleTo(widget)

    def test_polar_contours(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format='2d_polar'),
                           options={'contours': True, 'contour_levels': [-3.0]})
        ax = widget._data_axes[0]
        assert hasattr(ax, 'set_theta_zero_location') and len(ax.collections) >= 2

    def test_limits_are_kept_per_projection(self, widget):
        p = make_pattern(freqs=FREQS)
        widget.update_plot(pattern=p, **base(plot_format='2d_polar'),
                           options={'map_projection': 'uv'})
        widget.x_phi_min_edit.setText('-0.5')
        widget.update_plot(pattern=p, **base(plot_format='2d_polar'),
                           options={'map_projection': 'azel'})
        assert widget.x_phi_min_edit.text() == ''
        widget.update_plot(pattern=p, **base(plot_format='2d_polar'),
                           options={'map_projection': 'uv'})
        assert widget.x_phi_min_edit.text() == '-0.5'

    def test_statistic_map_in_a_projection(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS),
                           **base(plot_format='2d_polar', frequencies=list(FREQS)),
                           statistics_enabled=True, statistic_type='mean',
                           options={'map_projection': 'uv'})
        assert 'Mean' in widget._data_axes[0].get_title()


class TestFrequencyMasks:
    def test_old_masks_are_theta_masks(self):
        from antenna_pattern_viewer.spec_mask import SpecMask

        mask = SpecMask.from_dict({'name': 'old', 'points': [[0, 1], [10, 2]]})
        assert mask.axis == 'theta'

    def test_mirror_only_against_theta(self):
        from antenna_pattern_viewer.spec_mask import SpecMask

        mask = SpecMask(points=[(9e9, 0), (11e9, 0)], mirror=True, axis='frequency')
        assert mask.curve(1e6)[0].tolist() == [9000.0, 11000.0]

    def test_drawn_only_on_its_axis_and_reported_in_mhz(self, widget):
        from antenna_pattern_viewer.spec_mask import SpecMask

        band = SpecMask(name='min gain', kind='lower', axis='frequency',
                        points=[(8e9, 5.0), (12e9, 5.0)])
        widget.set_masks([band, SpecMask(name='env', points=[(0, 0), (90, -20)])])
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        assert widget._mask_artists
        assert "Mask 'min gain' violated" in widget._mask_text and 'MHz' in widget._mask_text
        assert "'env'" not in widget._mask_text
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base(plot_format='1d_cut'))
        assert "'env'" in widget._mask_text and "'min gain'" not in widget._mask_text

    def test_csv_round_trip(self, tmp_path):
        from antenna_pattern_viewer.spec_mask import SpecMask, read_mask_csv, write_mask_csv

        mask = SpecMask(name='band', axis='frequency', points=[(9e9, 3.0), (11e9, 4.0)])
        write_mask_csv(mask, tmp_path / 'm.csv', unit='GHz')
        text = (tmp_path / 'm.csv').read_text(encoding='utf-8')
        assert text.startswith('frequency_ghz') and '9.0,3.0' in text
        again = read_mask_csv(tmp_path / 'm.csv', axis='frequency', unit='MHz')   # header wins
        assert again.points == mask.points and again.axis == 'frequency'
        (tmp_path / 'plain.csv').write_text("9000,3\n11000,4\n")
        assert read_mask_csv(tmp_path / 'plain.csv', axis='frequency', unit='MHz').points == mask.points

    def test_old_frequency_masks_were_mhz(self):
        from antenna_pattern_viewer.spec_mask import SpecMask

        old = SpecMask.from_dict({'axis': 'frequency', 'points': [[9000, 1], [11000, 1]]})
        assert old.points == [(9e9, 1.0), (11e9, 1.0)]
        assert SpecMask.from_dict(old.to_dict()).points == old.points

    def test_dialog_makes_new_masks_against_the_plot_axis(self, widget, monkeypatch):
        from antenna_pattern_viewer.dialogs.mask_dialog import MaskDialog, MaskPointsDialog

        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        widget.open_mask_dialog()
        monkeypatch.setattr(MaskPointsDialog, 'exec', lambda self: MaskPointsDialog.DialogCode.Accepted)
        widget.mask_dialog._add_points()
        mask = widget.mask_dialog.masks()[0]
        assert mask.axis == 'frequency' and mask.kind == 'lower'
        lo, hi = widget._data_axes[0].get_xlim()        # drawing the mask kept the x range
        assert mask.points[0][0] == pytest.approx(lo * 1e6, abs=1e5)   # stored in Hz
        assert mask.points[1][0] == pytest.approx(hi * 1e6, abs=1e5)


class TestPanel:
    @pytest.fixture
    def panel(self, qapp, model):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        p = make_pattern(freqs=FREQS)
        model.set_pattern(p)
        panel.on_pattern_loaded(p)
        return panel

    def test_settings_follow_the_view(self, panel):
        settings = panel.analysis_settings
        panel.set_plot_format('sweep')
        panel.set_sweep_metric('aperture_efficiency')
        assert settings.feed_row.isVisibleTo(panel) and not settings.region_box.isVisibleTo(panel)
        panel.set_sweep_metric('coverage_fraction')
        assert settings.region_box.isVisibleTo(panel) and settings.threshold_row.isVisibleTo(panel)
        panel.set_sweep_metric('hpbw')
        assert not settings.isVisibleTo(panel)
        panel.set_plot_format('coverage_ccdf')
        assert panel.get_x_axis() == 'gain'
        assert settings.region_box.isVisibleTo(panel)
        assert panel.freq_group.isVisibleTo(panel) and not panel.phi_group.isVisibleTo(panel)
        panel.set_plot_format('2d_polar')
        assert panel.map_row.isVisibleTo(panel) and not settings.isVisibleTo(panel)
        panel.show_region_check.setChecked(True)
        assert settings.region_box.isVisibleTo(panel)

    def test_metric_categories_say_what_they_are_for(self, panel):
        from antenna_pattern_viewer.plot_layouts import METRIC_CATEGORIES

        panel.set_plot_format('sweep')
        cats = [panel.metric_category_combo.itemData(i)
                for i in range(panel.metric_category_combo.count())]
        assert cats == list(METRIC_CATEGORIES)
        assert panel.get_sweep_metric() == 'peak_gain'
        panel.set_sweep_metric('taper_efficiency')
        assert panel.metric_category_combo.currentData() == 'feed'
        assert "Not for a reflector's far field" in panel.metric_purpose.text()
        keys = [panel.sweep_metric_combo.itemData(i) for i in range(panel.sweep_metric_combo.count())]
        assert 'directivity' not in keys and 'taper_efficiency' in keys
        panel.metric_category_combo.setCurrentIndex(cats.index('gain'))
        assert panel.get_sweep_metric() == 'directivity'
        assert panel.get_current_parameters()['sweep_metric'] == 'directivity'

    def test_parameters_round_trip(self, panel):
        region = {'kind': 'uv_polygon', 'vertices': [[0.0, 0.0], [0.2, 0.0], [0.0, 0.2]]}
        panel.apply_parameters({'plot_type': '2d_polar', 'map_projection': 'azel',
                                'contours': True, 'contour_levels': [-6.0], 'show_region': True,
                                'coverage_region': region, 'reflector_half_angle': 55.0,
                                'coverage_threshold': 3.0})
        params = panel.get_current_parameters()
        assert params['map_projection'] == 'azel' and params['contours']
        assert params['contour_levels'] == [-6.0] and params['show_region']
        assert params['coverage_region'] == region
        assert params['reflector_half_angle'] == 55.0 and params['coverage_threshold'] == 3.0

    def test_bad_polygon_is_reported_not_applied(self, panel):
        settings = panel.analysis_settings
        settings.region_type.setCurrentIndex(settings.region_type.findData('uv_polygon'))
        before = settings.region()
        settings.vertices_edit.setText('0, 0; 1')
        settings.vertices_edit.editingFinished.emit()
        assert settings.region() == before and settings.message.isVisibleTo(settings)


class TestFrequencyUnits:
    def test_plots_follow_the_unit(self, widget):
        from antenna_pattern_viewer.units import set_frequency_unit

        set_frequency_unit('GHz')
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        ax = widget._data_axes[0]
        assert ax.get_xlabel() == 'Frequency (GHz)'
        assert np.allclose(ax.get_lines()[0].get_xdata(), FREQS / 1e9)
        widget.update_plot(pattern=make_pattern(freqs=FREQS),
                           **base(plot_format='1d_cut', frequencies=[8e9, 12e9]))
        assert 'f=12 GHz' in widget._data_axes[0].get_lines()[1].get_label()

    def test_markers_and_masks_keep_their_place(self, widget):
        from antenna_pattern_viewer.pattern_markers import Marker, MarkerConfig
        from antenna_pattern_viewer.spec_mask import SpecMask
        from antenna_pattern_viewer.units import set_frequency_unit

        widget.set_marker_config(MarkerConfig(markers=[Marker(kind='point', axis='frequency',
                                                              x=10e9)]))
        widget.set_masks([SpecMask(name='min', kind='lower', axis='frequency',
                                   points=[(8e9, 100.0), (12e9, 100.0)])])
        widget.markers_check.setChecked(True)
        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        mhz_value = widget.marker_readout.rows()[0][4]
        assert widget.marker_readout.rows()[0][3] == '10000.00 MHz'
        assert 'MHz' in widget._mask_text
        set_frequency_unit('GHz')
        widget.frequency_unit_changed()
        row = widget.marker_readout.rows()[0]
        assert row[3] == '10.00 GHz' and row[4] == mhz_value
        assert 'GHz' in widget._mask_text and 'violated' in widget._mask_text
        assert widget.marker_config.markers[0].position_text() == '10'
        assert widget.cursors._x(10.0) == 'f = 10.00 GHz'

    def test_old_marker_configs_were_mhz(self):
        from antenna_pattern_viewer.pattern_markers import MarkerConfig

        old = {'version': 2, 'markers': [{'kind': 'max', 'axis': 'frequency', 'x_min': 9000.0,
                                          'x_max': 11000.0},
                                         {'kind': 'point', 'axis': 'theta', 'x': 10.0}]}
        config = MarkerConfig.from_dict(old)
        assert (config.markers[0].x_min, config.markers[0].x_max) == (9e9, 11e9)
        assert config.markers[1].x == 10.0
        assert MarkerConfig.from_dict(config.to_dict()).markers[0].x_min == 9e9

    def test_limits_against_frequency_are_dropped_on_a_unit_change(self, widget):
        from antenna_pattern_viewer.units import set_frequency_unit

        widget.update_plot(pattern=make_pattern(freqs=FREQS), **base())
        widget.x_phi_min_edit.setText('9000')
        widget.save_current_axis_limits(widget.current_limits_key)
        set_frequency_unit('GHz')
        widget.frequency_unit_changed()
        assert widget.x_phi_min_edit.text() == ''
        assert widget._data_axes[0].get_xlim()[1] < 20


class TestStatisticOver:
    def test_explicit_choice(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=FREQS),
                           **base(plot_format='1d_cut', frequencies=[8e9, 9e9, 10e9],
                                  phi_angles=[0.0, 90.0]),
                           statistics_enabled=True, options={'statistic_over': 'frequency'})
        line = widget._data_axes[0].get_lines()[0]
        assert 'Frequencies (3)' in line.get_label()
        widget.update_plot(pattern=make_pattern(freqs=FREQS),
                           **base(plot_format='1d_cut', frequencies=[8e9, 9e9, 10e9],
                                  phi_angles=[0.0, 90.0]),
                           statistics_enabled=True, options={'statistic_over': 'phi'})
        assert 'φ angles (2)' in widget._data_axes[0].get_lines()[0].get_label()

    def test_panel_choice_and_old_sessions(self, qapp, model):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        p = make_pattern(freqs=FREQS)
        model.set_pattern(p)
        panel.on_pattern_loaded(p)
        panel.set_plot_format('1d_cut')
        panel.enable_statistics.setChecked(True)
        assert panel.statistic_over_row.isVisibleTo(panel)
        assert panel.get_current_parameters()['statistic_over'] == 'phi'
        panel.statistic_over_combo.setCurrentIndex(1)
        assert 'frequencies' in panel.statistics_hint.text()
        # A session saved before the choice: several frequencies, one cut
        panel.apply_parameters({'statistics_enabled': True, 'selected_frequencies': [8e9, 9e9],
                                'selected_phi': [0.0]})
        assert panel.get_statistic_over() == 'frequency'
        panel.apply_parameters({'selected_frequencies': [8e9], 'selected_phi': [0.0, 90.0]})
        assert panel.get_statistic_over() == 'phi'
        panel.set_plot_format('freq_cut')
        assert not panel.statistic_over_row.isVisibleTo(panel)
