"""
The marker table: the marker model and its evaluation (point, max/min with
a search range, beam analysis, references), migration of the first marker
system's settings, targets in a comparison, markers on frequency plots,
the dialog, the readout table and the session state. Also the collapsible
text readout and the tight layout that must survive every replot.
"""
import numpy as np
import pytest

from .conftest import make_pattern

COMMON = dict(frequencies=[8e9], phi_angles=[0.0, 90.0], value_type='gain', show_cross_pol=True,
              unwrap_phase=True, plot_format='1d_cut', component='e_co', pattern_key='k')
FREQS = np.linspace(8e9, 12e9, 9)


@pytest.fixture
def widget(qapp, tmp_path, monkeypatch):
    from PyQt6.QtCore import QSettings
    from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

    monkeypatch.setattr(PlotWidget, '_settings',
                        lambda self: QSettings(str(tmp_path / 's.ini'), QSettings.Format.IniFormat))
    w = PlotWidget()
    w.resize(1000, 700)
    w.show()
    return w


def _trace(name='t', x=None, y=None, **kw):
    from antenna_pattern_viewer.pattern_markers import Trace

    x = np.arange(-90, 91, 1.0) if x is None else np.asarray(x, float)
    y = -3.0 * (x / 10.0) ** 2 if y is None else np.asarray(y, float)
    return Trace(name=name, pattern=kw.pop('pattern', 'p'), x=x, y=y, **kw)


def _config(*markers):
    from antenna_pattern_viewer.pattern_markers import MarkerConfig

    return MarkerConfig(markers=list(markers))


class TestModel:
    def test_round_trip(self):
        from antenna_pattern_viewer.pattern_markers import Marker, MarkerConfig

        config = _config(Marker(name='A', kind='max', axis='frequency', x_min=9000.0, x_max=11000.0,
                                target='pattern:b', color='#ff0000', label=False),
                         Marker(name='B', kind='point', x=12.5))
        config.markers[1].reference = config.markers[0].id
        again = MarkerConfig.from_dict(config.to_dict())
        assert again == config

    def test_position_text_parsing(self):
        from antenna_pattern_viewer.pattern_markers import Marker

        m = Marker(kind='max')
        m.set_position_text('11000 : 9000')
        assert (m.x_min, m.x_max) == (9000.0, 11000.0) and m.position_text() == '9000 : 11000'
        m.set_position_text(' : 20')
        assert (m.x_min, m.x_max) == (None, 20.0)
        m.set_position_text('')
        assert (m.x_min, m.x_max) == (None, None)
        with pytest.raises(ValueError):
            m.set_position_text('20')
        a = Marker(kind='analysis')
        a.set_position_text('3, 10')
        assert a.levels_db == [3.0, 10.0]
        p = Marker(kind='point')
        p.set_position_text('-30')
        assert p.x == -30.0
        with pytest.raises(ValueError):
            p.set_position_text('abc')

    def test_names_and_removal_clear_references(self):
        config = _config()
        a = config.add('point', x=0.0)
        b = config.add('max')
        b.reference = a.id
        assert (a.name, b.name) == ('M1', 'M2')
        config.remove(a.id)
        assert b.reference is None and config.next_name() == 'M1'

    def test_migrates_the_first_marker_system(self):
        from antenna_pattern_viewer.pattern_markers import MarkerConfig

        old = {'default': {'peak': True, 'beamwidth': True, 'levels_db': [3.0, 10.0],
                           'sidelobe': False, 'nulls': False, 'custom_thetas': [-30.0, 30.0],
                           'labels': True},
               'per_pattern': {'b': {'peak': True, 'beamwidth': False, 'sidelobe': False,
                                     'nulls': False, 'custom_thetas': [], 'labels': False}},
               'disabled': []}
        config = MarkerConfig.from_dict(old)
        kinds = [(m.kind, m.target) for m in config.markers]
        assert kinds == [('analysis', '*'), ('point', '*'), ('point', '*'), ('analysis', 'pattern:b')]
        assert config.markers[0].levels_db == [3.0, 10.0] and not config.markers[0].sidelobe
        assert [m.x for m in config.markers[1:3]] == [-30.0, 30.0]
        assert config.markers[3].label is False


class TestEvaluation:
    def test_point_interpolates(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate

        r, = evaluate(_config(Marker(kind='point', x=15.0)), [_trace()], 'theta')
        assert (r.x, r.y) == (15.0, pytest.approx(-6.75))

    def test_point_outside_the_trace_gives_nothing(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate

        assert evaluate(_config(Marker(kind='point', x=400.0)), [_trace()], 'theta') == []

    def test_max_and_min_in_a_range(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate

        tr = _trace()
        hi, lo = evaluate(_config(Marker(kind='max', x_min=20.0, x_max=40.0),
                                  Marker(kind='min', x_min=-50.0, x_max=50.0)), [tr], 'theta')
        assert (hi.x, hi.y) == (20.0, pytest.approx(-12.0))
        assert abs(lo.x) == 50.0

    def test_markers_follow_their_axis(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate

        config = _config(Marker(name='T', kind='point', axis='theta', x=10.0),
                         Marker(name='F', kind='max', axis='frequency'),
                         Marker(name='A', kind='min', axis='any'),
                         Marker(name='B', kind='analysis'))
        names = lambda axis: [r.marker.name for r in evaluate(config, [_trace()], axis)]
        assert names('theta') == ['T', 'A', 'B']
        assert names('frequency') == ['F', 'A']

    def test_targets(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate

        traces = [_trace('a1', pattern='a'), _trace('a1 (cross)', pattern='a', cross=True),
                  _trace('b1', pattern='b')]
        def on(target):
            return [r.trace.name for r in evaluate(_config(Marker(kind='max', target=target)),
                                                   traces, 'theta')]
        assert on('*') == ['a1', 'b1']                     # cross-pol only when named
        assert on('pattern:b') == ['b1']
        assert on('trace:a1 (cross)') == ['a1 (cross)']

    def test_reference_gives_deltas_on_the_same_trace(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate, readout_rows

        ref = Marker(name='R', kind='max')
        m = Marker(name='D', kind='point', x=10.0, reference=ref.id)
        traces = [_trace('a'), _trace('b', y=-3.0 * (np.arange(-90, 91, 1.0) / 10.0) ** 2 - 5)]
        readings = evaluate(_config(ref, m), traces, 'theta')
        deltas = [(r.trace.name, r.dx, r.dy) for r in readings if r.marker is m]
        assert deltas == [('a', 10.0, pytest.approx(-3.0)), ('b', 10.0, pytest.approx(-3.0))]
        row = [r for r in readout_rows(readings, 'theta') if r[0] == 'D'][0]
        assert row[2] == 'Value (Δ vs R)' and row[5] == '+10.00°' and row[6] == '-3.00'

    def test_beam_analysis_needs_gain(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate

        marker = Marker(kind='analysis', levels_db=[10.0])
        r, = evaluate(_config(marker), [_trace()], 'theta')
        assert 10.0 in r.metrics.beamwidths
        assert evaluate(_config(marker), [_trace(gain=False)], 'theta') == []

    def test_trace_limit(self):
        from antenna_pattern_viewer.pattern_markers import Marker, MarkerConfig, evaluate

        config = MarkerConfig(markers=[Marker(kind='max')], trace_limit=2)
        traces = [_trace(f"t{i}") for i in range(5)]
        assert len(evaluate(config, traces, 'theta')) == 2

    def test_readout_rows_for_an_analysis(self):
        from antenna_pattern_viewer.pattern_markers import Marker, evaluate, readout_rows

        marker = Marker(name='M1', kind='analysis', levels_db=[3.0, 10.0], sidelobe=False)
        rows = readout_rows(evaluate(_config(marker), [_trace(y_unit='dBi')], 'theta'), 'theta')
        assert [r[2] for r in rows] == ['Peak', 'HPBW', 'BW 10 dB']
        assert rows[0][4] == '0.00 dBi'
        marker.readout = False
        assert readout_rows(evaluate(_config(marker), [_trace()], 'theta'), 'theta') == []


class TestInWidget:
    def test_comparison_targets_one_pattern(self, widget, qapp):
        from antenna_pattern_viewer.pattern_markers import Marker

        widget.update_comparison_plot([make_pattern(), make_pattern(beam_deg=10.0)], ['a', 'b'],
                                      frequencies=[8e9], phi_angles=[0.0, 90.0], value_type='gain',
                                      show_cross_pol=False)
        widget.set_marker_config(_config(Marker(name='P', kind='point', x=20.0, target='pattern:b')))
        widget.markers_check.setChecked(True)
        qapp.processEvents()
        rows = widget.marker_readout.rows()
        assert [r[1] for r in rows] == ['b: f=8000.0 MHz, φ=0.0°', 'b: f=8000.0 MHz, φ=90.0°']

    def test_point_marker_on_a_frequency_plot(self, widget, qapp):
        from antenna_pattern_viewer.pattern_markers import Marker

        widget.update_plot(pattern=make_pattern(freqs=FREQS), frequencies=[8e9], phi_angles=[0.0],
                           theta_angles=[0.0, 10.0], value_type='gain', show_cross_pol=False,
                           unwrap_phase=True, plot_format='freq_cut', component='e_co')
        widget.set_marker_config(_config(Marker(name='F', kind='point', axis='frequency', x=10000.0),
                                         Marker(name='T', kind='point', axis='theta', x=10.0)))
        widget.markers_check.setChecked(True)
        qapp.processEvents()
        rows = widget.marker_readout.rows()
        assert [r[0] for r in rows] == ['F', 'F']                 # the theta marker stays off
        assert rows[0][3] == '10000.00 MHz' and rows[0][4].endswith('dBi')
        assert widget._marker_artists

    def test_hidden_marker_reads_but_does_not_draw(self, widget, qapp):
        from antenna_pattern_viewer.pattern_markers import Marker

        widget.update_plot(pattern=make_pattern(), pattern_name='p', **dict(COMMON, show_cross_pol=False))
        widget.set_marker_config(_config(Marker(kind='max', axis='any', show=False)))
        widget.markers_check.setChecked(True)
        qapp.processEvents()
        assert widget._marker_artists == [] and len(widget.marker_readout.rows()) == 2

    def test_markers_do_not_rescale_the_axes(self, widget, qapp):
        from antenna_pattern_viewer.pattern_markers import Marker

        widget.update_plot(pattern=make_pattern(), pattern_name='p', **COMMON)
        before = widget._data_axes[0].get_ylim()
        widget.set_marker_config(_config(Marker(kind='min', axis='any')))
        widget.markers_check.setChecked(True)
        qapp.processEvents()
        assert widget._data_axes[0].get_ylim() == before

    def test_markers_survive_the_dialog_closing_and_a_replot(self, widget, qapp):
        widget.update_plot(pattern=make_pattern(), pattern_name='p', **COMMON)
        widget.open_markers_dialog()
        assert widget.markers_check.isChecked()          # opening the dialog turns markers on
        widget.markers_dialog.hide()
        widget.update_plot(pattern=make_pattern(beam_deg=10.0), pattern_name='p', **COMMON)
        assert widget._marker_artists

    def test_config_is_part_of_the_strip_state(self, widget):
        from antenna_pattern_viewer.pattern_markers import Marker

        widget.set_marker_config(_config(Marker(name='Z', kind='point', x=7.0)))
        state = widget.strip_state()
        other = widget.__class__()
        other.apply_strip_state(state)
        assert [(m.name, m.x) for m in other.marker_config.markers] == [('Z', 7.0)]

    def test_old_session_marker_config_loads(self, widget):
        widget.apply_strip_state({'marker_config': {'default': {'custom_thetas': [5.0]},
                                                    'per_pattern': {}, 'disabled': []}})
        assert [m.kind for m in widget.marker_config.markers] == ['analysis', 'point']


class TestDialog:
    def _open(self, widget):
        widget.update_comparison_plot([make_pattern(), make_pattern(beam_deg=10.0)], ['a', 'b'],
                                      frequencies=[8e9], phi_angles=[0.0], value_type='gain',
                                      show_cross_pol=False)
        widget.set_marker_config(_config())
        widget.open_markers_dialog()
        return widget.markers_dialog

    def test_add_edit_reference_and_remove(self, widget, qapp):
        from antenna_pattern_viewer.dialogs import markers_dialog as md

        d = self._open(widget)
        d.add_marker('max')
        point = d.add_marker('point')
        assert [m.name for m in widget.marker_config.markers] == ['M1', 'M2']
        assert widget.marker_config.markers[1].axis == 'theta'

        pos = d.table.cellWidget(1, md.C_POS)
        pos.setText('25')
        pos.editingFinished.emit()
        assert widget.marker_config.markers[1].x == 25.0

        target = d.table.cellWidget(0, md.C_TARGET)
        assert [target.itemText(i) for i in range(target.count())][:3] == [
            'All traces', 'Pattern: a', 'Pattern: b']
        target.setCurrentIndex(target.findData('pattern:a'))
        assert widget.marker_config.markers[0].target == 'pattern:a'

        ref = d.table.cellWidget(1, md.C_REF)
        ref.setCurrentIndex(ref.findText('M1'))
        assert widget.marker_config.markers[1].reference == widget.marker_config.markers[0].id
        assert any('Δ vs M1' in r[2] for r in widget.marker_readout.rows())

        d.table.selectRow(0)
        d.remove_selected()
        assert [m.name for m in widget.marker_config.markers] == ['M2']
        assert widget.marker_config.markers[0].reference is None

    def test_bad_position_is_flagged_not_applied(self, widget, qapp):
        from antenna_pattern_viewer.dialogs import markers_dialog as md

        d = self._open(widget)
        d.add_marker('point')
        pos = d.table.cellWidget(0, md.C_POS)
        before = widget.marker_config.markers[0].x
        pos.setText('ten')
        pos.editingFinished.emit()
        assert widget.marker_config.markers[0].x == before and 'd62728' in pos.styleSheet()

    def test_toggles_and_type_change(self, widget, qapp):
        from antenna_pattern_viewer.dialogs import markers_dialog as md
        from PyQt6.QtWidgets import QCheckBox

        d = self._open(widget)
        d.add_marker('max')
        d.table.cellWidget(0, md.C_LABEL).findChild(QCheckBox).setChecked(False)
        d.table.cellWidget(0, md.C_READOUT).findChild(QCheckBox).setChecked(False)
        m = widget.marker_config.markers[0]
        assert not m.label and not m.readout
        kind = d.table.cellWidget(0, md.C_KIND)
        kind.setCurrentIndex(kind.findData('analysis'))
        m = widget.marker_config.markers[0]
        assert m.kind == 'analysis' and m.axis == 'theta'
        assert not d.table.cellWidget(0, md.C_AXIS).isEnabled()
        d.table.selectRow(0)
        assert d.analysis_group.isVisibleTo(d)
        d.nulls_check.setChecked(True)
        assert widget.marker_config.markers[0].nulls

    def test_rename_keeps_names_unique(self, widget, qapp):
        from antenna_pattern_viewer.dialogs import markers_dialog as md

        d = self._open(widget)
        d.add_marker('max')
        d.add_marker('min')
        d.table.item(1, md.C_NAME).setText('M1')
        assert [m.name for m in widget.marker_config.markers] == ['M1', 'M2']
        d.table.item(1, md.C_NAME).setText('Band edge')
        assert widget.marker_config.markers[1].name == 'Band edge'

    def test_new_point_starts_at_cursor_a(self, widget, qapp):
        d = self._open(widget)
        widget.cursors._pinned = [(12.0, -1.0, 'a', 0)]
        widget.update_plot_formatting()
        assert d.add_marker('point').x == 12.0


class TestMarkerReadout:
    def test_rows_copy_and_collapse(self, qapp):
        from PyQt6.QtWidgets import QApplication
        from antenna_pattern_viewer.widgets.marker_readout import MarkerReadout

        panel = MarkerReadout()
        panel.set_rows([['M1', 't', 'Peak', '0.00°', '1.00 dBi', '', '']])
        assert panel.table.rowCount() == 1 and '1 reading' in panel.toggle.text()
        panel.copy_to_clipboard()
        assert 'M1\tt\tPeak' in QApplication.clipboard().text()
        panel.toggle.setChecked(True)
        assert not panel.table.isVisibleTo(panel)
        panel.toggle.setChecked(False)


class TestReadoutPanel:
    def test_collapses_and_reports_lines(self, qapp):
        from antenna_pattern_viewer.widgets.readout_panel import ReadoutPanel

        panel = ReadoutPanel()
        panel.setText("one\ntwo\nthree")
        assert panel.text() == "one\ntwo\nthree"
        assert panel.box.maximumHeight() == ReadoutPanel.MAX_HEIGHT
        panel.toggle.setChecked(True)
        assert not panel.box.isVisibleTo(panel) and '+2 more' in panel.toggle.text()
        panel.toggle.setChecked(False)
        assert panel.box.isVisibleTo(panel) and '3 lines' in panel.toggle.text()


class TestTightLayout:
    def test_engine_survives_every_format_and_replot(self, widget):
        from matplotlib.layout_engine import TightLayoutEngine

        for fmt in ('1d_cut', 'amp_phase', 'small_multiples', '2d_polar', 'polar_cut', 'sweep', '1d_cut'):
            kw = dict(COMMON, plot_format=fmt)
            widget.update_plot(pattern=make_pattern(freqs=np.array([8e9, 10e9])), **kw)
            assert isinstance(widget.figure.get_layout_engine(), TightLayoutEngine), fmt
        widget.update_comparison_plot([make_pattern(), make_pattern(beam_deg=10.0)], ['a', 'b'],
                                      frequencies=[8e9], phi_angles=[0.0], value_type='gain',
                                      show_cross_pol=False)
        assert isinstance(widget.figure.get_layout_engine(), TightLayoutEngine)

    def test_plotting_functions_do_not_disturb_an_engine(self):
        from matplotlib.figure import Figure
        from matplotlib.layout_engine import TightLayoutEngine
        from antenna_pattern_viewer.plotting import plot_pattern_cut

        fig = Figure(layout='tight')
        plot_pattern_cut(make_pattern(), frequency=8e9, phi=[0.0], ax=fig.add_subplot(111))
        assert isinstance(fig.get_layout_engine(), TightLayoutEngine)
        bare = Figure()
        plot_pattern_cut(make_pattern(), frequency=8e9, phi=[0.0], ax=bare.add_subplot(111))
        assert not isinstance(bare.get_layout_engine(), TightLayoutEngine)   # untouched figures still tighten once
