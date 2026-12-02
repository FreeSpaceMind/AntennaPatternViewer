"""
Reflector-oriented analysis in the viewer: the metric categories, beam
pointing and polarization metrics, reflector aperture and main-beam
efficiency, squint between two patterns, the Metric Settings rows each
uses, and u-v / az-el maps that resample to the data and to the zoom.
"""
import numpy as np
import pytest

from farfield_spherical import FarFieldSpherical
from farfield_spherical.polarization import polarization_xy2tp

FREQS = np.array([10e9, 12e9])


def narrow_beam(theta0=1.2, phi0=40.0, sigma=0.3, cx_ratio=0.02, gain_db=45.0):
    """A ~0.5 degree beam pointing off axis, on a fine cap plus a coarse rest of sphere."""
    theta = np.concatenate([np.arange(0, 5, 0.05), np.arange(5, 180.01, 1.0)])
    phi = np.arange(0, 360, 2.0)
    th, ph = np.meshgrid(np.radians(theta), np.radians(phi), indexing='ij')
    t0, p0 = np.radians(theta0), np.radians(phi0)
    cosang = np.sin(th) * np.sin(t0) * np.cos(ph - p0) + np.cos(th) * np.cos(t0)
    psi = np.degrees(np.arccos(np.clip(cosang, -1, 1)))
    amp = 10 ** (gain_db / 20) * np.exp(-(psi / sigma) ** 2) + 1e-3
    co = np.stack([amp, amp])
    e_theta, e_phi = polarization_xy2tp(phi, co, cx_ratio * co)
    return FarFieldSpherical(theta, phi, FREQS, e_theta, e_phi, polarization='x')


@pytest.fixture
def widget(qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import QSettings
    from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

    monkeypatch.setattr(PlotWidget, '_settings',
                        lambda self: QSettings(str(tmp_path / 's.ini'), QSettings.Format.IniFormat))
    w = PlotWidget()
    w.resize(900, 700)
    return w


def sweep(widget, pattern, metric, **options):
    widget.update_plot(pattern=pattern, frequencies=[10e9], phi_angles=[0.0], theta_angles=[0.0],
                       value_type='gain', show_cross_pol=False, unwrap_phase=True,
                       plot_format='sweep', component='e_co', sweep_metric=metric,
                       pattern_name='dish', options=options)
    ax = widget._data_axes[0]
    assert not any('Error' in t.get_text() for t in ax.texts), [t.get_text() for t in ax.texts]
    return ax


class TestBeamMetrics:
    def test_peak_direction_is_refined(self, widget):
        from farfield_spherical import theta_phi_to_azel

        ax = sweep(widget, narrow_beam(), 'peak_direction')
        az, el = theta_phi_to_azel(1.2, 40.0)
        lines = {l.get_label(): l.get_ydata() for l in ax.get_lines()}
        assert np.allclose(lines['Azimuth'], az, atol=0.01)
        assert np.allclose(lines['Elevation'], el, atol=0.01)

    def test_pointing_error_from_the_target(self, widget):
        ax = sweep(widget, narrow_beam(), 'pointing_error', target_theta=1.0, target_phi=40.0)
        assert np.allclose(ax.get_lines()[0].get_ydata(), 0.2, atol=0.01)
        assert 'target θ = 1°' in ax.get_title()

    def test_xpd_within_contour(self, widget):
        ax = sweep(widget, narrow_beam(cx_ratio=0.02), 'xpd_contour', xpd_contour_db=3.0)
        assert np.allclose(ax.get_lines()[0].get_ydata(), 20 * np.log10(50), atol=0.05)
        assert '−3 dB contour' in ax.get_title()

    def test_aperture_and_main_beam_efficiency(self, widget):
        import farfield_spherical as ffs

        p = narrow_beam()
        ax = sweep(widget, p, 'reflector_aperture_efficiency', reflector_diameter=3.0)
        assert np.allclose(ax.get_lines()[0].get_ydata(), 100 * ffs.aperture_efficiency(p, 3.0))
        assert 'D = 3 m' in ax.get_title()
        ax = sweep(widget, p, 'main_beam_efficiency')
        assert 'first-null cone' in ax.get_title()
        values = ax.get_lines()[0].get_ydata()
        assert np.all((values > 90) & (values <= 100))
        ax = sweep(widget, p, 'main_beam_efficiency', main_beam_half_angle=0.1)
        assert np.all(ax.get_lines()[0].get_ydata() < values)

    def test_squint_needs_a_second_pattern(self, widget):
        widget.update_plot(pattern=narrow_beam(), frequencies=[10e9], phi_angles=[0.0],
                           value_type='gain', show_cross_pol=False, unwrap_phase=True,
                           plot_format='sweep', component='e_co', sweep_metric='pattern_squint')
        assert 'tick one in the pattern list' in widget.error_label.text()

    def test_squint_between_patterns(self, qapp, model):
        from pathlib import Path
        from antenna_pattern_viewer.pattern_instance import PatternInstance
        from antenna_pattern_viewer.widgets.plot_2d_widget import Plot2DWidget

        tab = Plot2DWidget(model)
        rhcp = PatternInstance(pattern=narrow_beam(theta0=0.3, phi0=90.0),
                               source_file=Path('rhcp.ffd'))
        lhcp = PatternInstance(pattern=narrow_beam(theta0=0.3, phi0=270.0),
                               source_file=Path('lhcp.ffd'))
        model.add_instance(rhcp)
        model.add_instance(lhcp)
        model.add_to_comparison(lhcp.instance_id)
        model.update_view_params({'plot_type': 'sweep', 'sweep_metric': 'pattern_squint'})
        line, = tab.plot_widget._data_axes[0].get_lines()
        assert line.get_label() == 'rhcp.ffd vs lhcp.ffd'
        assert np.allclose(line.get_ydata(), 0.6, atol=0.02)


class TestSettingsShownPerMetric:
    def test_each_metric_shows_its_input(self, qapp, model):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        model.set_pattern(narrow_beam())
        panel.on_pattern_loaded(model.pattern)
        panel.set_plot_format('sweep')
        s = panel.analysis_settings
        rows = {'reflector_aperture_efficiency': s.diameter_row, 'pointing_error': s.target_row,
                'xpd_contour': s.contour_row, 'main_beam_efficiency': s.cone_row,
                'spillover_efficiency': s.feed_row}
        for metric, row in rows.items():
            panel.set_sweep_metric(metric)
            shown = [r for r in rows.values() if r.isVisibleTo(panel)]
            assert shown == [row], metric
        panel.set_sweep_metric('peak_direction')
        assert not s.isVisibleTo(panel) and not panel.phi_group.isVisibleTo(panel)

    def test_settings_round_trip(self, qapp, model):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        panel.apply_parameters({'plot_type': 'sweep', 'sweep_metric': 'main_beam_efficiency',
                                'reflector_diameter': 13.5, 'target_theta': 0.7,
                                'target_phi': 15.0, 'xpd_contour_db': 3.0,
                                'main_beam_half_angle': 0.25})
        params = panel.get_current_parameters()
        assert params['sweep_metric'] == 'main_beam_efficiency'
        assert panel.metric_category_combo.currentData() == 'gain'
        for key, value in (('reflector_diameter', 13.5), ('target_theta', 0.7),
                           ('target_phi', 15.0), ('xpd_contour_db', 3.0),
                           ('main_beam_half_angle', 0.25)):
            assert params[key] == value, key


class TestResampledMaps:
    def map(self, widget, pattern, projection='uv'):
        widget.update_plot(pattern=pattern, frequencies=[10e9], phi_angles=[0.0],
                           value_type='gain', show_cross_pol=False, unwrap_phase=True,
                           plot_format='2d_polar', component='e_co', pattern_key='dish',
                           options={'map_projection': projection})
        return widget._data_axes[0]

    @staticmethod
    def mesh_step(ax):
        mesh = next(c for c in ax.collections if hasattr(c, 'get_coordinates'))
        xs = np.unique(mesh.get_coordinates()[..., 0])
        return float(np.min(np.diff(xs)))

    def test_partial_data_fills_the_map(self, widget):
        cap = narrow_beam()
        keep = cap.theta_angles <= 4.0
        small = FarFieldSpherical(cap.theta_angles[keep], cap.phi_angles, FREQS,
                                  cap.data.e_theta.values[:, keep, :],
                                  cap.data.e_phi.values[:, keep, :], polarization='x')
        ax = self.map(widget, small, 'azel')
        assert ax.get_xlim()[1] <= 4.5            # not the whole sphere

    def test_zoom_resamples_the_window(self, widget, qapp):
        ax = self.map(widget, narrow_beam())
        coarse = self.mesh_step(ax)
        ax.set_xlim(0.0, 0.04)
        ax.set_ylim(0.0, 0.04)
        widget.resample_map_to_view()
        ax = widget._data_axes[0]
        assert ax.get_xlim() == pytest.approx((0.0, 0.04))
        assert self.mesh_step(ax) < coarse / 10
        # Redrawing for the same window does not resample again
        before = widget._map_drawn
        widget.resample_map_to_view()
        assert widget._map_drawn == before

    def test_reset_scale_forgets_the_zoom(self, widget):
        ax = self.map(widget, narrow_beam())
        ax.set_xlim(0.0, 0.04)
        widget.resample_map_to_view()
        assert widget._map_zoom
        widget.reset_scale()
        assert not widget._map_zoom
        assert widget._data_axes[0].get_xlim()[1] > 0.5


def test_impossible_efficiency_is_flagged(qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import QSettings
    from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

    monkeypatch.setattr(PlotWidget, '_settings',
                        lambda self: QSettings(str(tmp_path / 's.ini'), QSettings.Format.IniFormat))
    widget = PlotWidget()
    ax = sweep(widget, narrow_beam(gain_db=45.0), 'reflector_aperture_efficiency',
               reflector_diameter=1.0)
    assert 'Above 100 %: check the diameter' in ax.get_title()
    ax = sweep(widget, narrow_beam(gain_db=45.0), 'reflector_aperture_efficiency',
               reflector_diameter=3.0)
    assert 'Above 100 %' not in ax.get_title()
