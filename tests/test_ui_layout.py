"""
The interface reorganisation: the selection controls (typed ranges, units,
stepper), the View panel's order and display mode, the plot toolbar with
its Axes popover and Export menu, the error banner that keeps the previous
plot, pattern colours and compare checkboxes, and the main window's
Readout dock, extra 2D views, View menu shortcuts and session support.
"""
import numpy as np
import pytest

from tests.conftest import make_pattern

FREQS = np.linspace(8e9, 12e9, 9)


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path):
    from PyQt6.QtCore import QSettings

    QSettings.setPath(QSettings.Format.NativeFormat, QSettings.Scope.UserScope, str(tmp_path))
    QSettings.setPath(QSettings.Format.IniFormat, QSettings.Scope.UserScope, str(tmp_path))
    yield


# ----------------------------------------------------------- value selector

class TestParseSelection:
    @pytest.mark.parametrize('text, expected', [
        ('0, 90', [0, 6]), ('8-12', list(range(9))), ('30 to 60', [2, 3, 4]),
        ('0:180:45', [0, 3, 6, 9, 12]), ('0 to 90 step 45', [0, 3, 6]), ('all', list(range(24))),
        ('-15', [0]), ('', [])])
    def test_forms(self, text, expected):
        from antenna_pattern_viewer.widgets.value_selector import parse_selection

        values = np.arange(0, 360, 15.0) if text not in ('8-12',) else np.linspace(8, 12, 9)
        assert parse_selection(text, values) == expected

    def test_negative_ranges(self):
        from antenna_pattern_viewer.widgets.value_selector import parse_selection

        theta = np.arange(-90, 91, 10.0)
        assert [theta[i] for i in parse_selection('-30--10', theta)] == [-30.0, -20.0, -10.0]
        assert [theta[i] for i in parse_selection('-20-20', theta)] == [-20.0, -10.0, 0.0, 10.0, 20.0]

    def test_bad_text(self):
        from antenna_pattern_viewer.widgets.value_selector import parse_selection

        with pytest.raises(ValueError):
            parse_selection('abc', [1.0, 2.0])
        with pytest.raises(ValueError):
            parse_selection('1:2:0', [1.0, 2.0])


class TestValueSelector:
    @pytest.fixture
    def freq(self, qapp):
        from antenna_pattern_viewer.widgets.value_selector import ValueSelector

        selector = ValueSelector("Frequencies", 'frequency')
        selector.set_values(FREQS, select_rows=[0])
        return selector

    def test_summary_units_and_typed_entry(self, freq):
        freq.set_unit('GHz')
        assert freq.summary.text() == '1 of 9: 8 GHz'
        assert freq.list.item(0).text() == '8 GHz'
        freq.entry.setText('9-10')
        freq.apply_entry()
        assert freq.selected_values() == [9e9, 9.5e9, 10e9]
        freq.set_unit('MHz')
        assert freq.selected_values() == [9e9, 9.5e9, 10e9]     # the selection survives
        assert '9000.00–10000.00 MHz' in freq.summary.text() or '3 of 9' in freq.summary.text()

    def test_bad_entry_is_reported(self, freq):
        freq.entry.setText('nonsense')
        freq.apply_entry()
        assert freq.message.isVisibleTo(freq) and freq.selected_rows() == [0]

    def test_stepper_and_play(self, freq):
        seen = []
        freq.selection_changed.connect(lambda: seen.append(freq.selected_rows()))
        freq.step(1)
        freq.step(1)
        assert freq.selected_rows() == [2] and freq.slider.value() == 2
        freq.step(-1)
        assert freq.selected_rows() == [1]
        freq.select_rows([8])
        freq.step(1, wrap=True)
        assert freq.selected_rows() == [0]
        freq.toggle_play()
        assert freq.timer.isActive() and 'Pause' in freq.play_btn.text()
        freq.toggle_play()
        assert not freq.timer.isActive()
        assert seen

    def test_list_can_be_hidden(self, freq):
        freq.list_toggle.setChecked(False)
        assert not freq.list.isVisibleTo(freq)


# ----------------------------------------------------------------- panel

class TestViewPanel:
    @pytest.fixture
    def panel(self, qapp, model):
        from antenna_pattern_viewer.widgets.view_panel import ViewPanel

        panel = ViewPanel(model)
        p = make_pattern(freqs=FREQS)
        model.set_pattern(p)
        panel.on_pattern_loaded(p)
        return panel

    def test_plot_settings_come_first(self, panel):
        layout = panel.plot_group.parentWidget().layout()
        order = [layout.itemAt(i).widget() for i in range(layout.count()) if layout.itemAt(i).widget()]
        assert order.index(panel.plot_group) < order.index(panel.freq_group)
        assert order.index(panel.freq_group) < order.index(panel.comparison_group)

    def test_statistic_is_a_display_mode(self, panel):
        assert panel.traces_radio.isChecked() and not panel.statistic_box.isVisibleTo(panel)
        panel.enable_statistics.setChecked(True)
        assert panel.statistic_box.isVisibleTo(panel)
        assert panel.get_current_parameters()['statistics_enabled']
        panel.apply_parameters({'statistics_enabled': False})
        assert panel.traces_radio.isChecked()

    def test_groups_that_do_not_apply_are_hidden(self, panel):
        panel.set_plot_format('amp_phase')
        assert not panel.stats_group.isVisibleTo(panel)
        panel.set_plot_format('2d_polar')
        assert not panel.phi_group.isVisibleTo(panel) and not panel.show_cross_pol.isVisibleTo(panel)
        panel.set_plot_format('sweep')
        panel.set_sweep_metric('directivity')
        assert not panel.phi_group.isVisibleTo(panel)
        panel.set_sweep_metric('hpbw')
        assert panel.phi_group.isVisibleTo(panel)

    def test_comparison_status_knows_the_format(self, panel):
        panel.update_comparison_status(2, {'compatible': False, 'common_frequencies': [1e9],
                                           'common_phi': [0.0, 90.0]})
        assert 'common frequencies' in panel.comparison_status.text()
        panel.set_plot_format('freq_cut')
        assert 'own frequencies' in panel.comparison_status.text()
        panel.set_plot_format('polar_cut')
        assert 'active pattern only' in panel.comparison_status.text()

    def test_renames(self, panel):
        names = {panel.plot_format_combo.itemText(i) for i in range(panel.plot_format_combo.count())}
        panel.set_plot_format('1d_cut')
        names = {panel.plot_format_combo.itemText(i) for i in range(panel.plot_format_combo.count())}
        assert '2D Map' in names and '2D Polar' not in names
        assert panel.analysis_settings.title() == 'Metric Settings'

    def test_format_and_axis_shortcut_helpers(self, panel):
        panel.set_plot_format('1d_cut')
        panel.select_format_index(1)
        assert panel.get_plot_format() == '2d_polar'
        panel.cycle_x_axis()
        assert panel.get_x_axis() == 'frequency'


# ---------------------------------------------------------------- toolbar

class TestPlotToolbar:
    @pytest.fixture
    def widget(self, qapp):
        from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

        return PlotWidget()

    def base(self, **kw):
        params = dict(frequencies=[8e9], phi_angles=[0.0], value_type='gain',
                      show_cross_pol=False, unwrap_phase=True, plot_format='1d_cut',
                      component='e_co', pattern_key='k')
        params.update(kw)
        return params

    def test_on_screen_dpi_is_pinned(self, widget):
        assert widget.figure.dpi == pytest.approx(100.0 * widget.canvas.device_pixel_ratio)

    def test_axes_popover_marks_set_limits(self, widget):
        assert widget.axes_btn.text() == 'Axes'
        widget.y_theta_min_edit.setText('-30')
        assert widget.axes_btn.text() == 'Axes •'
        assert widget.reset_scale_btn.parentWidget() is widget.axes_panel

    def test_export_menu(self, widget):
        texts = [a.text() for a in widget.export_btn.menu().actions()]
        assert texts == ['Figure…', 'Plot data (CSV)…', 'Marker readings (CSV)…']

    def test_marker_readings_export(self, widget, tmp_path, monkeypatch):
        from PyQt6.QtWidgets import QFileDialog

        widget.update_plot(pattern=make_pattern(), **self.base())
        widget.markers_check.setChecked(True)
        out = tmp_path / 'm.csv'
        monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (str(out), ''))
        widget.export_marker_readings()
        assert out.read_text(encoding='utf-8').startswith('Marker,Trace,Reading')

    def test_a_failed_plot_keeps_the_previous_one(self, widget):
        p = make_pattern(freqs=np.array([10e9]))
        errors = []
        widget.error_occurred.connect(errors.append)
        widget.update_plot(pattern=p, **self.base())
        good_lines = len(widget._data_axes[0].get_lines())
        widget.update_plot(pattern=p, **self.base(value_type='group_delay'))
        assert len(widget._data_axes[0].get_lines()) == good_lines       # the gain cut again
        assert widget.error_banner.isVisibleTo(widget)
        assert 'Showing the previous plot' in widget.error_label.text()
        assert errors and 'two frequencies' in errors[0]
        widget.update_plot(pattern=p, **self.base(phi_angles=[90.0]))
        assert not widget.error_banner.isVisibleTo(widget)

    def test_without_a_previous_plot_the_reason_is_drawn(self, widget):
        widget.update_plot(pattern=make_pattern(freqs=np.array([10e9])),
                           **self.base(value_type='group_delay'))
        assert any('two frequencies' in t.get_text() for t in widget.figure.axes[0].texts)
        assert widget.error_banner.isVisibleTo(widget)


# ------------------------------------------------------------- pattern list

class TestPatternColours:
    def test_distinct_colours_and_compare_checkboxes(self, qapp, model, instance_factory):
        from PyQt6.QtCore import Qt
        from antenna_pattern_viewer.widgets.pattern_list_widget import PatternListWidget

        widget = PatternListWidget(model)
        a, b, c = (instance_factory(n) for n in 'abc')
        for inst in (a, b, c):
            model.add_instance(inst)
        assert len({a.color, b.color, c.color}) == 3
        item_a, item_b = widget._items[a.instance_id], widget._items[b.instance_id]
        assert not (item_a.flags() & Qt.ItemFlag.ItemIsUserCheckable)       # active
        item_b.setCheckState(Qt.CheckState.Checked)
        assert [i.instance_id for i in model.get_comparison_instances()] == [b.instance_id]
        item_b.setCheckState(Qt.CheckState.Unchecked)
        assert model.get_comparison_instances() == []
        assert not item_b.icon().isNull()

    def test_comparison_plot_uses_the_pattern_colours(self, qapp, model, instance_factory):
        from matplotlib.colors import to_hex
        from antenna_pattern_viewer.widgets.plot_2d_widget import Plot2DWidget

        tab = Plot2DWidget(model)
        a, b = instance_factory('a'), instance_factory('b')
        model.add_instance(a)
        model.add_instance(b)
        model.set_instance_color(b.instance_id, '#123456')
        model.add_to_comparison(b.instance_id)
        model.update_view_params({'plot_type': '1d_cut', 'selected_phi': [0.0]})
        colours = [to_hex(l.get_color()) for l in tab.plot_widget._data_axes[0].get_lines()]
        assert colours == [a.color, '#123456']


# ------------------------------------------------------------- main window

class TestMainWindow:
    @pytest.fixture
    def window(self, qapp, instance_factory):
        from antenna_pattern_viewer import AntennaPatternWidget

        from PyQt6.QtCore import QCoreApplication, QEvent

        w = AntennaPatternWidget()
        w.data_model.add_instance(instance_factory('a', freqs=FREQS))
        yield w
        # Destroy it now, not whenever garbage collection gets to it: a
        # redraw queued by a half-destroyed window would land in a later test
        w.close()
        w.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)

    def test_readouts_live_in_the_dock(self, window):
        readouts = window.plot_2d.plot_widget.readouts
        assert window.readout_stack.indexOf(readouts) >= 0
        assert window.readout_dock.widget() is window.readout_stack

    def test_second_view_has_its_own_format(self, window):
        panel = window.left_panel.view_panel
        panel.set_plot_format('1d_cut')
        second = window.add_2d_view()
        assert window.active_view is second and second.view_label.isVisibleTo(second)
        panel.set_plot_format('freq_cut')                        # edits the second view
        assert second.plot_widget.current_plot_format == 'freq_cut'
        assert window.plot_2d.plot_widget.current_plot_format == '1d_cut'
        assert window.data_model.get_view_param('plot_type') == '1d_cut'
        window.set_active_view(window.plot_2d)                   # the panel follows
        assert panel.get_plot_format() == '1d_cut'
        window.set_active_view(second)
        assert panel.get_plot_format() == 'freq_cut'
        assert window.readout_stack.currentWidget() is second.plot_widget.readouts

    def test_closing_a_view_returns_to_the_first(self, window):
        second = window.add_2d_view()
        dock = window.extra_views[0][0]
        dock.close()
        assert window.extra_views == [] and window.active_view is window.plot_2d

    def test_view_menu_shortcuts(self, window):
        panel = window.left_panel.view_panel
        panel.set_plot_format('1d_cut')
        window._name_format_actions()
        assert window.format_actions[1].text() == '2D Map'
        assert window.format_actions[1].shortcut().toString() == 'Ctrl+2'
        window.format_actions[1].trigger()
        assert panel.get_plot_format() == '2d_polar'
        rows = panel.freq_group.selected_rows()
        next(a for a in window.findChildren(type(window.new_view_action))
             if a.shortcut().toString() == 'Alt+Right').trigger()
        assert panel.freq_group.selected_rows() == [rows[0] + 1]

    def test_session_keeps_extra_views(self, window):
        from antenna_pattern_viewer.session import collect_session, restore_session

        second = window.add_2d_view()
        window.left_panel.view_panel.set_plot_format('coverage_ccdf')
        data = collect_session(window)
        assert [v['plot_type'] for v in data['extra_views']] == ['coverage_ccdf']
        data['instances'] = []
        restore_session(window, data)
        assert len(window.extra_views) == 1
        assert window.extra_views[0][1].params()['plot_type'] == 'coverage_ccdf'

    def test_sidebar_labels(self, window):
        sidebar = window.left_panel.icon_sidebar
        sidebar.set_labels_visible(True)
        assert '\n' in sidebar.buttons[1].text() and sidebar.width() == 66
        sidebar.set_labels_visible(False)
        assert '\n' not in sidebar.buttons[1].text() and sidebar.width() == 48


# ------------------------------------------------------------- help renderer

class TestHelpTables:
    def render(self, md):
        from antenna_pattern_viewer.help.markdown_renderer import render_markdown_to_html
        return render_markdown_to_html(md)

    def test_escaped_bar_stays_in_its_cell(self):
        html = self.render("| a | b |\n|---|---|\n| **\\|A / B\\|** | ratio |\n")
        assert '<td><strong>|A / B|</strong></td>' in html
        assert html.count('<td>') == 2

    def test_a_paragraph_with_bars_is_not_a_table(self):
        html = self.render("The power is $|E|^2$ here.\n")
        assert '<table>' not in html and '|E|' in html

    def test_short_rows_are_padded(self):
        html = self.render("| a | b | c |\n|---|---|---|\n| x | y |\n")
        assert html.count('<td>') == 3


def test_every_doc_table_is_rectangular():
    """Each table row in both packages' docs has its header's cell count."""
    from pathlib import Path
    from antenna_pattern_viewer.help.markdown_renderer import MarkdownRenderer

    root = Path(__file__).resolve().parents[1]
    docs = list((root / 'docs').glob('*.md'))
    library = root.parent / 'FarFieldSpherical' / 'docs'
    docs += list(library.glob('*.md')) if library.exists() else []
    bad = []
    for path in docs:
        lines = path.read_text(encoding='utf-8').splitlines()
        width = None
        in_code = False
        for number, line in enumerate(lines, 1):
            stripped = line.strip()
            if stripped.startswith('```'):
                in_code = not in_code
                continue
            if in_code or not stripped.startswith('|'):
                width = None
                continue
            if MarkdownRenderer._is_table_rule(stripped):
                continue
            cells = len(MarkdownRenderer._split_row(stripped))
            if width is None:
                width = cells
            elif cells != width:
                bad.append(f"{path.name}:{number}")
    assert bad == []


def test_plot_data_export_is_utf8(qapp, tmp_path, monkeypatch):
    """The CSV headers carry θ and φ, which Windows' default code page cannot encode."""
    from PyQt6.QtWidgets import QFileDialog
    from antenna_pattern_viewer.widgets.plot_widget import PlotWidget

    widget = PlotWidget()
    widget.update_plot(pattern=make_pattern(), frequencies=[8e9], phi_angles=[0.0],
                       value_type='gain', show_cross_pol=False, unwrap_phase=True,
                       plot_format='1d_cut', component='e_co')
    out = tmp_path / 'data.csv'
    monkeypatch.setattr(QFileDialog, 'getSaveFileName', lambda *a, **k: (str(out), ''))
    widget.export_plotted_data()
    assert 'φ=0.0°' in out.read_text(encoding='utf-8')
