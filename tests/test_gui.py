import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
import unicodedata
from pathlib import Path
from unittest.mock import patch

import numpy as np
from openpyxl import load_workbook
from PIL import Image
from PySide6.QtCore import Qt, QUrl, QMimeData, QPointF, QPoint, QTimer
from PySide6.QtGui import QDropEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget

from app import App, application, PENDING, r_squared
from ui_panels import FIT_HEADERS, SERIES_HEADERS
from ui_chart import CalibrationDialog
from ui_theme import Segmented, plain_text
from xps_core.fitting import SB_WARNING, state_profile
from model_cases import PRESETS, demo_series
from generate_synthetic_biff8 import generate
from scipy.optimize import least_squares


class DesktopTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = application()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.directory = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        isolated = patch.dict(os.environ, APRXPS_CONFIG_DIR=self.tmp.name)
        isolated.start()
        self.addCleanup(isolated.stop)
        self.w = App()
        self.w.demo_models = PRESETS
        self.w.collections[1] = demo_series()
        self.w.dataset.addItem("数值回归系列")
        self.w.dataset.setCurrentIndex(1)
        self.w.resize(1160, 800)
        self.w.show()
        self.qt.processEvents()
        self.s = self.w.side
        self.chart = self.w.chart
        self.results = self.chart.results

    def tearDown(self):
        self.w.close()
        self.w.deleteLater()
        self.qt.processEvents()
        self.tmp.cleanup()

    def fit_mode(self, region):
        self.chart.views.group.button(1).click()
        self.chart.region.setCurrentText(region)

    def export(self, text, name):
        path = self.directory / name
        with patch("app.QFileDialog.getSaveFileName", return_value=(str(path), "")):
            next(a for a in self.w.menu.actions() if text in a.text()).trigger()
        return path

    def headers(self):
        table = self.results.table
        return [table.horizontalHeaderItem(i).text() for i in range(table.columnCount())]

    def table_values(self):
        table = self.results.table
        return [[table.item(i, j).text() for j in range(table.columnCount())]
                for i in range(table.rowCount())]

    def test_layout_mode_sizes_and_collapsible_results(self):
        self.assertEqual(self.w.windowTitle(), "AprXPS")
        self.assertEqual(self.w.findChildren(Segmented), [self.chart.views])
        self.assertEqual(len(self.w.findChildren(QTableWidget)), 1)
        self.assertEqual(self.s.width(), 340)
        self.assertEqual((self.s.minimumWidth(), self.s.maximumWidth()), (310, 420))
        self.assertEqual(self.chart.count(), 2)
        self.assertEqual(self.chart.orientation(), Qt.Orientation.Vertical)
        self.assertAlmostEqual(self.chart.sizes()[0] / sum(self.chart.sizes()), .72, delta=.03)
        for removed in ("editor", "doping", "status_choice", "hi", "lo", "method", "gl"):
            self.assertFalse(hasattr(self.s, removed))
        self.assertEqual(self.s.include.sizeHintForRow(0), 34)
        self.assertEqual(self.results.table.rowHeight(0), 30)
        self.assertEqual(self.headers(), SERIES_HEADERS)
        self.assertTrue(self.s.normalize.isVisible())
        self.assertFalse(self.s.run.isVisible())
        self.assertFalse(any("DPI" in b.text() for b in self.w.findChildren(QPushButton)))
        self.assertEqual(self.s.include.item(0).text(), self.w.reference.name)
        self.assertTrue(self.s.include.item(0).data(Qt.ItemDataRole.UserRole)[0])
        self.fit_mode("Sb 3d")
        self.assertEqual(self.s.stack.currentIndex(), 1)
        self.assertEqual(self.headers(), FIT_HEADERS)
        self.assertFalse(self.s.normalize.isVisible())
        self.assertTrue(self.s.run.isVisible())
        self.assertEqual(self.s.template.currentText(), "Sb 3d")
        self.assertEqual(self.s.states.count(), 4)
        self.chart.setSizes([900, 0])
        self.assertEqual(self.chart.sizes()[1], 0)
        self.chart.setSizes([720, 280])
        self.assertGreater(self.chart.sizes()[1], 0)
        self.w.split.setSizes([310, 850])
        self.qt.processEvents()
        for field in (self.s.template, self.s.run):
            self.assertGreaterEqual(field.height(), 34)
            self.assertLessEqual(field.geometry().right(), self.s.width())

    def test_demo_workflows_tsv_and_print_exports(self):
        w, s = self.w, self.s
        for dpi, region in ((300, "Bi 4f"), (600, "Te 3d")):
            with self.subTest(region=region):
                self.chart.views.set_index(0)
                s.include.item(2).setCheckState(Qt.CheckState.Checked)
                self.assertEqual(len(w.samples), 3)
                self.next_modal("apply")
                w.calibration.click()
                self.assertIn("284.8", w.current.status)
                self.chart.region.setCurrentText(region)
                s.include.item(2).setCheckState(Qt.CheckState.Unchecked)
                s.offset.setValue(50)
                self.assertEqual(self.results.table.rowCount(), 2)
                self.assertEqual(len(self.chart.ax.lines), 2)
                self.assertTrue(self.chart.ax.xaxis_inverted())
                w.copy_tsv()
                self.assertEqual(self.qt.clipboard().text().splitlines()[0].count("BE (eV)"), 2)
                self.fit_mode(region)
                s.run.click()
                self.qt.processEvents()
                self.assertGreater(self.results.table.rowCount(), 1)
                self.assertIn("本次拟合", self.results.summary.text())
                self.assertIn("R2 0.", self.results.summary.text())
                self.assertEqual(self.chart.figure.axes, [self.chart.ax])
                self.assertTrue(self.chart.ax.xaxis_inverted())
                self.assertEqual(len(self.chart.handles), s.states.count())
                next(a for a in w.menu.actions() if "TSV" in a.text()).trigger()
                header = self.qt.clipboard().text().splitlines()[0]
                self.assertEqual(header.count("BE (eV)"), 1)
                self.assertIn("Envelope", header)
                self.assertIn("Residual", header)
                path = self.export(f"{dpi} DPI", f"figure{dpi}.png")
                with Image.open(path) as img:
                    self.assertAlmostEqual(img.info["dpi"][0], dpi, delta=1)
                    self.assertGreater(img.width, 1500)
                self.assertTrue(w.open_folder.isEnabled())
        svg = self.export("SVG", "fit.svg").read_text(encoding="utf-8")
        self.assertIn("<svg", svg)
        self.assertIn("Binding energy", svg)
        for overlay in ("fit-window-", "peak-handle", "peak-preview", "Residual"):
            self.assertNotIn(overlay, svg)
        self.assertEqual(len(self.chart.guides), 2)
        self.assertTrue(all(g.get_visible() for g in self.chart.guides))

    def test_fit_edits_keep_plot_table_zoom_and_draft(self):
        s, w = self.s, self.w
        self.fit_mode("Sb 3d")
        s.run.click()
        previous = w.current.fits["Sb 3d"]
        rows = self.table_values()
        self.assertEqual(len(rows), 4)
        envelope = next(line for line in self.chart.ax.lines if line.get_label() == "Envelope")
        limits = self.chart.ax.get_xlim()
        self.chart.ax.set_xlim(535, 532)
        high = w.window()[0]
        self.chart.move_boundary(0, 535)
        self.assertIs(w.current.fits["Sb 3d"], previous)
        self.assertIn(envelope, self.chart.ax.lines)
        self.assertEqual(self.chart.ax.get_xlim(), (535, 532))
        self.assertEqual(self.chart.guides[0].get_xdata()[0], 535)
        self.assertEqual(self.table_values(), rows)
        self.assertEqual(s.reason.text(), plain_text(SB_WARNING))
        self.assertFalse(s.run.isEnabled())
        self.assertTrue(self.chart.pending.isVisible())
        self.assertEqual(self.chart.pending.text(), PENDING)
        self.chart.reset()
        self.assertEqual(self.chart.ax.get_xlim(), limits)
        self.chart.views.set_index(0)
        self.assertFalse(self.chart.pending.isVisible())
        self.fit_mode("Sb 3d")
        self.assertEqual(w.window()[0], 535)
        self.assertTrue(self.chart.pending.isVisible())
        self.chart.move_boundary(0, high)
        self.assertFalse(self.chart.pending.isVisible())
        s.states.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.assertIs(w.current.fits["Sb 3d"], previous)
        self.assertEqual(self.table_values(), rows)
        self.assertTrue(self.chart.pending.isVisible())
        with patch("app.fit_spectrum", side_effect=ValueError("拟合未收敛")):
            s.run.click()
        self.assertIs(w.current.fits["Sb 3d"], previous)
        self.assertTrue(self.chart.pending.isVisible())
        s.run.click()
        self.assertIsNot(w.current.fits["Sb 3d"], previous)
        self.assertEqual(self.results.table.rowCount(), 3)
        self.assertFalse(self.chart.pending.isVisible())

    def test_seeded_sb_oxygen_keeps_element_constraints_and_partner_anchor(self):
        self.fit_mode("Sb 3d")
        self.s.run.click()
        chart = self.chart
        old = self.w.current.fits["Sb 3d"]
        name = old.peaks[0].state
        c, y = (values[0] for values in chart.handles[name].get_data())
        chart.move_peak(name, c + .08, .9 * y)
        with patch("app.least_squares", wraps=least_squares) as solver:
            self.s.run.click()
        fit = self.w.current.fits["Sb 3d"]
        self.assertEqual(solver.call_count, 2)
        self.assertAlmostEqual(solver.call_args_list[0].args[1][0], c + .08)
        self.assertEqual(fit.template, "Sb 3d")
        self.assertAlmostEqual(fit.oxide_percent(), old.oxide_percent(), delta=.1)
        for peak in fit.peaks:
            if peak.region == "Sb 3d":
                self.assertAlmostEqual(peak.partner_be - peak.center, 9.34)
                self.assertAlmostEqual(peak.area / peak.partner_area, 1.5)
        for region in ("Sb 3d", "O 1s"):
            total = sum(fit.fractions()[peak.state] for peak in fit.peaks if peak.region == region)
            self.assertAlmostEqual(total, 100)

    def test_cancel_review_preserves_fit_and_draft_then_apply_invalidates_only_changed_sample(self):
        self.next_modal("apply")
        self.w.calibration.click()
        self.fit_mode("Te 3d")
        self.s.run.click()
        first = self.w.current
        fit = first.fits[self.w.region]
        hi, lo = self.w.window()
        self.chart.move_boundary(0, hi - .25)
        self.s.include.setCurrentRow(1)
        self.s.run.click()
        second = self.w.current
        other_fit = second.fits[self.w.region]
        self.s.include.setCurrentRow(0)

        def review(accept):
            modal = self.qt.activeModalWidget()
            modal.set_peak(modal.positions[first] + .15)
            if accept:
                modal.apply.click()
            else:
                modal.reject()

        QTimer.singleShot(0, lambda: review(False))
        self.w.calibration.click()
        self.assertIs(first.fits[self.w.region], fit)
        self.assertEqual(self.w.window(), (hi - .25, lo))
        QTimer.singleShot(0, lambda: review(True))
        self.w.calibration.click()
        self.assertFalse(first.fits)
        self.assertIs(second.fits[self.w.region], other_fit)
        self.assertFalse(self.chart.pending.isVisible())
        self.assertAlmostEqual(self.w.window()[0], hi - .15)

    def test_dirty_fit_exports_last_success_and_drafts_follow_sample(self):
        self.fit_mode("Te 3d")
        self.s.run.click()
        self.w.copy_tsv()
        fitted_tsv = self.qt.clipboard().text()
        high = self.w.window()[0]
        self.chart.move_boundary(0, high - .5)
        self.s.include.setCurrentRow(1)
        self.assertFalse(self.chart.pending.isVisible())
        self.assertEqual(self.w.window()[0], self.w.current.energy("Te 3d")[0])
        self.s.include.setCurrentRow(0)
        self.assertTrue(self.chart.pending.isVisible())
        self.assertEqual(self.w.window()[0], high - .5)
        self.w.copy_tsv()
        self.assertEqual(self.qt.clipboard().text(), fitted_tsv)
        book = load_workbook(self.export("Excel", "pending.xlsx"), read_only=True)
        try:
            params = list(book["Fit_Parameters"].values)
            gl_column = params[0].index("GL 洛伦兹 (%)")
            self.assertEqual({row[gl_column] for row in params[1:]}, {30})
        finally:
            book.close()
        with patch.object(self.chart.figure, "savefig", side_effect=OSError("write failed")):
            with self.assertRaises(OSError):
                self.chart.save(self.directory / "failed.svg", 300)
        self.assertTrue(all(line.get_visible() for line in self.chart.guides))

    def test_compact_window_keeps_action_inside_sidebar(self):
        self.w.resize(990, 700)
        self.w.split.setSizes([310, 800])
        self.fit_mode("Sb 3d")
        self.chart.move_boundary(0, 535)
        self.qt.processEvents()
        run_bottom = self.s.run.mapTo(self.s, self.s.run.rect().bottomRight()).y()
        self.assertLess(run_bottom, self.s.height())
        self.assertTrue(self.s.samples_card.rect().contains(self.s.include.geometry()))

    def test_r_squared_masks_missing_imported_points_and_constant_signal(self):
        self.assertEqual(r_squared(np.array([1., 2., 3., 7.]), np.array([1., 2., 2., np.nan])), "0.5000")
        self.assertEqual(r_squared(np.ones(3), np.ones(3)), "—")
        self.assertEqual(r_squared(np.ones(3), np.full(3, np.nan)), "—")

    def test_validation_bounds_reversed_and_empty_states(self):
        self.fit_mode("Te 3d")
        s = self.s
        high, low = self.w.window()
        self.chart.move_boundary(0, high + 5)
        self.chart.move_boundary(1, low - 5)
        self.assertEqual(self.w.window(), (high, low))
        self.chart.move_boundary(0, low - 5)
        self.assertGreater(*self.w.window())
        self.chart.move_boundary(0, high)
        for i in range(s.states.count()):
            s.states.item(i).setCheckState(Qt.CheckState.Unchecked)
        self.assertFalse(s.run.isEnabled())
        self.assertIn("勾选", s.reason.text())
        s.template.setCurrentText("C 1s")
        self.assertEqual(s.states.count(), 1)
        self.assertEqual(s.states.item(0).checkState(), Qt.CheckState.Checked)

    def test_identity_colors_and_offset_updates_only_artists(self):
        colors = {line.get_label(): line.get_color() for line in self.chart.ax.lines}
        self.s.include.item(0).setCheckState(Qt.CheckState.Unchecked)
        for line in self.chart.ax.lines:
            self.assertEqual(line.get_color(), colors[line.get_label()])
        lines = list(self.chart.ax.lines)
        before = lines[1].get_ydata().copy()
        with patch("app.main_peak", side_effect=AssertionError("peak recalculated")), \
             patch.object(self.results, "display", side_effect=AssertionError("table rebuilt")):
            self.s.offset.setValue(100)
            self.assertEqual(lines, list(self.chart.ax.lines))
            np.testing.assert_allclose(lines[1].get_ydata() - before, .35)
            self.assertEqual(self.chart.ax.get_ylabel(), "Normalized intensity (offset)")
            self.assertEqual(len(self.chart.ax.get_yticklabels()), 0)
            self.assertFalse(self.chart.legend.get_visible())
            self.assertTrue(all(text.get_visible() for text in self.chart.ax.texts))
            self.s.offset.setValue(0)
            self.assertTrue(self.chart.ax.get_yticklabels())
            self.assertTrue(self.chart.legend.get_visible())

    def test_mixed_and_failed_import_reports(self):
        good = self.directory / "A_C1s.csv"
        good.write_text("BE,counts/s\n285,10\n284,15\n283,11", encoding="utf-8")
        bad = self.directory / "missing.xls"
        w = self.w
        before = w.current
        w.import_files([bad])
        self.assertIs(w.current, before)
        self.assertIn("仍停留在原系列", w.status.text())
        self.assertEqual(w.dot.property("severity"), "warning")
        report = w.findChild(QMessageBox)
        self.assertIn("成功 0 个，失败 1 个", report.text())
        self.assertIn(bad.name, report.informativeText())
        report.accept()
        self.next_modal("skip")
        w.import_files([good, bad])
        self.assertEqual(w.dataset.currentIndex(), 0)
        self.assertEqual(len(w.samples), 1)
        report = next(box for box in w.findChildren(QMessageBox) if box.isVisible())
        self.assertIn("成功 1 个，失败 1 个", report.text())
        self.assertIn(good.name, report.detailedText())
        self.assertIn(bad.name + " · ", report.detailedText())
        report.accept()

    def test_batch_drop_imported_envelope_reference_edit_and_excel(self):
        w, s = self.w, self.s
        fixture = generate(self.directory / "synthetic.xls")
        csvfile = self.directory / "B_Bi4f.csv"
        csvfile.write_text("BE,Counts / s\n158,10\n157,28\n156,11\n", encoding="utf8")
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(p.resolve())) for p in (fixture, csvfile)])
        drop = QDropEvent(QPointF(50, 50), Qt.DropAction.CopyAction, mime, Qt.MouseButton.LeftButton,
                          Qt.KeyboardModifier.NoModifier)
        self.next_modal("skip")
        w.dropEvent(drop)
        self.assertEqual(len(w.samples), 2)
        self.fit_mode("Te 3d")
        self.assertEqual(len(self.chart.figure.axes), 1)
        self.assertIn("Avantage 导入包络", self.results.summary.text())
        self.assertIn("R2", self.results.summary.text())
        w.copy_tsv()
        self.assertIn("AV component A", self.qt.clipboard().text().splitlines()[0])
        self.assertIn("Residual", self.qt.clipboard().text().splitlines()[0])
        self.chart.move_boundary(0, w.window()[0] - .15)
        self.assertIn("Avantage 导入包络", self.results.summary.text())
        self.assertTrue(self.chart.pending.isVisible())
        s.include.setCurrentRow(1)
        self.assertEqual(self.chart.region.currentText(), "Bi 4f")
        s.include.item(1).setText("对照 B")
        s.reference.click()
        self.assertEqual(w.reference.name, "对照 B")
        def manual():
            modal = self.qt.activeModalWidget()
            modal.offset.setValue(.2)
            modal.apply.click()
        QTimer.singleShot(0, manual)
        w.calibration.click()
        self.assertEqual(w.current.shift_ev, .2)
        w.dataset.setCurrentIndex(1)
        w.dataset.setCurrentIndex(0)
        self.assertEqual(w.reference.name, "对照 B")
        self.chart.views.set_index(0)
        self.chart.region.setCurrentText("Te 3d")
        self.assertIn("缺少此谱区", self.results.summary.text())
        self.assertIn("已勾选 2 个，1 个含此谱区", self.results.summary.text())
        self.assertEqual(self.results.table.item(0, 3).text(), "—")
        s.include.item(1).setCheckState(Qt.CheckState.Unchecked)
        book = load_workbook(self.export("Excel", "batch.xlsx"), read_only=True)
        try:
            names = {row[0] for row in book["Shift_And_Ratio"].values}
            self.assertTrue({v.name for v in w.samples}.issubset(names))
            self.assertIsNone(book.properties.lastModifiedBy)
        finally:
            book.close()

    def next_modal(self, action):
        QTimer.singleShot(0, lambda: getattr(self.qt.activeModalWidget(), action).click())

    def mouse_point(self, canvas, axes, x, y):
        px, py = axes.transData.transform((x, y))
        ratio = canvas.devicePixelRatioF()
        return QPoint(round(px / ratio), round(canvas.height() - py / ratio))

    def test_mouse_drag_preview_and_actual_optimizer_seed(self):
        self.fit_mode("Te 3d")
        self.s.run.click()
        fit = self.w.current.fits["Te 3d"]
        chart = self.chart
        self.qt.processEvents()
        chart.canvas.draw()
        hi, lo = self.w.window()
        y = np.mean(chart.ax.get_ylim())
        start = self.mouse_point(chart.canvas, chart.ax, hi, y)
        end = self.mouse_point(chart.canvas, chart.ax, hi - .8, y)
        QTest.mousePress(chart.canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(chart.canvas, end)
        self.assertEqual(self.w.window(), (hi, lo))
        QTest.mouseRelease(chart.canvas, Qt.MouseButton.LeftButton, pos=end)
        self.assertAlmostEqual(self.w.window()[0], hi - .8, delta=.05)
        self.assertIs(self.w.current.fits["Te 3d"], fit)
        self.qt.processEvents()
        chart.canvas.draw()
        name = fit.peaks[0].state
        center, height = (v[0] for v in chart.handles[name].get_data())
        start = self.mouse_point(chart.canvas, chart.ax, center, height)
        end = self.mouse_point(chart.canvas, chart.ax, center - .22, height * .70)
        QTest.mousePress(chart.canvas, Qt.MouseButton.LeftButton, pos=start)
        QTest.mouseMove(chart.canvas, end)
        self.assertTrue(chart.previews[name].get_visible())
        QTest.mouseRelease(chart.canvas, Qt.MouseButton.LeftButton, pos=end)
        settings = self.w.drafts[self.w.current, "Te 3d"]
        c, width, net = settings.seeds[name]
        self.assertAlmostEqual(c, center - .22, delta=.05)
        self.assertAlmostEqual(net + chart._base(c), height * .7, delta=20)
        svg = self.export("SVG", "pending.svg").read_text(encoding="utf8")
        self.assertNotIn("peak-preview", svg)
        with patch("app.least_squares", wraps=least_squares) as solver:
            self.s.run.click()
        result = self.w.current.fits["Te 3d"]
        self.assertIsNot(result, fit)
        initial = solver.call_args.args[1]
        self.assertEqual(initial[0], c)
        expected_net = (initial[2] * max(result.raw-result.bg) *
                        state_profile(c, c, width, 1, .3, PRESETS["Te 3d"]))
        self.assertAlmostEqual(expected_net, net)
        self.assertEqual((result.method, result.gl), ("Shirley", .30))
        self.assertAlmostEqual(result.peaks[0].center, fit.peaks[0].center, delta=.04)
        self.assertFalse(chart.pending.isVisible())

    def test_import_modal_staging_cancel_then_batch_missing_carbon(self):
        good = self.directory / "A_C1s.csv"
        good.write_text("BE,Raw\n286,1\n285,10\n284,2", encoding="utf8")
        no_c = self.directory / "B_Bi4f.csv"
        no_c.write_text("BE,Raw\n158,10\n157,25\n156,12", encoding="utf8")
        before = self.w.current
        QTimer.singleShot(0, lambda: self.qt.activeModalWidget().reject())
        self.w.import_files([good])
        self.assertIs(before, self.w.current)
        self.assertEqual(self.w.collections[0], [])
        observed = []
        def interact():
            dlg = self.qt.activeModalWidget()
            observed.extend([type(dlg), dlg.isModal(), dlg.list.count(), self.w.current is before, dlg.marker is not None])
            dlg.canvas.draw()
            xy = self.mouse_point(dlg.canvas, dlg.ax, 284.96, 5)
            end = self.mouse_point(dlg.canvas, dlg.ax, 285.2, 5)
            QTest.mousePress(dlg.canvas, Qt.MouseButton.LeftButton, pos=xy)
            QTest.mouseMove(dlg.canvas, end)
            QTest.mouseRelease(dlg.canvas, Qt.MouseButton.LeftButton, pos=end)
            dlg.list.setCurrentRow(1)
            observed.extend([dlg.marker is None, dlg.offset.isVisible()])
            dlg.offset.setValue(.31)
            dlg.apply.click()
        QTimer.singleShot(0, interact)
        self.w.import_files([good, no_c])
        self.assertEqual(observed, [CalibrationDialog, True, 2, True, True, True, True])
        self.assertAlmostEqual(self.w.samples[0].shift_ev, -.4, delta=.02)
        self.assertAlmostEqual(self.w.samples[1].shift_ev, .31)
        before = [sample.shift_ev for sample in self.w.samples]
        self.next_modal("apply")
        self.w.calibration.click()
        self.assertEqual(before, [sample.shift_ev for sample in self.w.samples])
        second = self.directory / "C_C1s.csv"
        second.write_bytes(good.read_bytes())
        self.next_modal("skip")
        self.w.import_files([second])
        self.assertEqual(self.w.current.status, "平台已校")
        self.assertEqual(self.w.current.shift_ev, 0)

    def test_table_alignment_long_names_and_double_click_rename(self):
        view = self.s.include
        item = view.item(0)
        point = view.visualItemRect(item).center()
        QTest.mouseClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        QTest.mouseDClick(view.viewport(), Qt.MouseButton.LeftButton, pos=point)
        editor = view.findChild(QLineEdit)
        self.assertIsNotNone(editor)
        long_name = "热处理后复测样品" * 28
        editor.setText(long_name)
        QTest.keyClick(editor, Qt.Key.Key_Return)
        self.qt.processEvents()
        self.assertEqual(self.w.reference.name, long_name)
        self.assertIn(long_name, item.toolTip())
        self.assertIn(long_name, self.results.summary.toolTip())
        self.assertEqual(view.textElideMode(), Qt.TextElideMode.ElideRight)
        self.assertEqual(self.w.width(), 1160)
        item.setText(view.item(1).text())
        self.assertEqual(item.text(), long_name)
        for mode in (0, 1):
            self.chart.views.set_index(mode)
            if mode:
                self.s.run.click()
            table = self.results.table
            self.qt.processEvents()
            widths = []
            for col in range(table.columnCount()):
                widths.append(table.columnWidth(col))
                self.assertEqual(table.horizontalHeader().sectionResizeMode(col), QHeaderView.ResizeMode.Stretch)
                self.assertEqual(table.horizontalHeaderItem(col).textAlignment(), Qt.AlignmentFlag.AlignCenter)
                for row in range(table.rowCount()):
                    self.assertEqual(table.item(row, col).textAlignment(), Qt.AlignmentFlag.AlignCenter)
            self.assertLessEqual(max(widths) - min(widths), 1)

    def test_no_unicode_indices_in_ui_and_demo_names(self):
        texts = [self.w.dataset.itemText(i) for i in range(self.w.dataset.count())]
        texts.extend(s.name for s in self.w.samples)
        self.fit_mode("Sb 3d")
        self.s.run.click()
        self.chart.move_boundary(0, 535)
        texts.extend(w.text() for w in self.w.findChildren(QLabel))
        texts.extend(self.s.states.item(j).text() for j in range(self.s.states.count()))
        self.assertFalse(any(unicodedata.decomposition(c).startswith(("<sub>", "<super>"))
                             for text in texts for c in text))
