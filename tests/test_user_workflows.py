import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
from PySide6.QtCore import Qt, QTimer
from openpyxl import load_workbook

from xps_core.export_xps import export_excel

from app import App, application
from xps_core.fitting import AUTO, fit_spectrum, state_profile, template_states
from xps_core.presets import FREE, PRESETS, region_name
from xps_core.models import Sample, Spectrum
from xps_core.user_store import UserStore, catalog, defaults


class UserWorkflowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = application()

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        env = patch.dict(os.environ, APRXPS_CONFIG_DIR=str(self.folder / "config"))
        env.start()
        self.addCleanup(env.stop)
        self.w = App()
        self.w.show()
        self.addCleanup(lambda: self.w.close())

    def restart(self):
        self.w.close()
        self.w = App()
        self.w.show()

    def modal(self, action):
        QTimer.singleShot(0, lambda: action(self.qt.activeModalWidget()))

    def spectrum(self, name, center=285.1):
        path = self.folder / (name + ".csv")
        x = np.arange(center-5, center+5.01, .05)
        y = 100 + 800*np.exp(-((x-center)/.6)**2) + 200*np.exp(-((x-center-2)/.6)**2)
        np.savetxt(path, np.column_stack((x,y)), header="BE,counts/s", comments="", delimiter=",")
        return path

    def test_blank_start_and_orbital_recognition(self):
        self.assertEqual(self.w.samples, [])
        self.assertEqual(self.w.dataset.count(), 1)
        self.assertTrue(self.w.empty.isVisible())
        self.assertTrue(self.w.import_btn.isVisible())
        self.assertFalse(self.w.calibration.isEnabled())
        self.assertEqual(self.w.store.data, defaults())
        self.assertFalse(PRESETS)
        for name in ("C 1s", "O 1s", "N 1s", "Bi 4f", "Te 3d", "Fe 2p", "Ti 2p", "Cu 2p", "Si 2p"):
            self.assertEqual(region_name("Test_" + name.lower().replace(" ", "") + " Scan"), name)
        self.assertEqual(region_name("Xx2p"), "")
        self.assertEqual(region_name("take1s"), "")
        self.assertEqual(region_name("Survey"), "XPS Survey")

    def test_empty_library_import_calibrate_stack_drag_fit_and_restart(self):
        paths = [self.spectrum("A_C1s"), self.spectrum("B_C1s", 284.9)]
        self.modal(lambda d: d.apply.click())
        self.w.import_files(paths)
        self.assertEqual([s.status for s in self.w.samples], [AUTO, AUTO])
        self.assertAlmostEqual(self.w.current.shift_ev, -.3, places=4)
        self.assertEqual(len(self.w.chart.series_lines), 2)
        self.w.side.offset.setValue(72)
        self.w.side.normalize.setChecked(False)
        self.w.chart.views.set_index(1)
        self.assertEqual(self.w.side.template.currentText(), FREE)
        self.w.side.add_peak.click()
        chart = self.w.chart
        chart.move_peak("Peak 2", 286.8, 301)
        chart.move_boundary(0, self.w.window()[0] - .1)
        window = self.w.window()
        self.w.side.run.click()
        result = self.w.current.fits["C 1s"]
        self.assertEqual(len(result.peaks), 2)
        self.assertAlmostEqual(result.peaks[0].center, 284.8, delta=.03)
        self.assertAlmostEqual(result.peaks[1].center, 286.8, delta=.03)
        self.assertEqual(self.w.store.data["library"], [])
        self.restart()
        self.assertEqual(len(self.w.recent_menu.actions()), 2)
        self.assertEqual(self.w.side.offset.value(), 72)
        self.assertFalse(self.w.side.normalize.isChecked())
        self.modal(lambda d: d.use_saved.click())
        self.w.recent_menu.actions()[0].trigger()
        self.assertAlmostEqual(self.w.current.shift_ev, -.3, places=4)
        self.w.chart.views.set_index(1)
        self.assertEqual(self.w.window(), window)
        self.assertEqual(len(self.w.chart.handles), 2)
        self.assertAlmostEqual(self.w.drafts[self.w.current, "C 1s"].seeds["Peak 2"][0], 286.8)

    def test_library_editor_roundtrip_and_demo_isolation(self):
        rows = [
            ["Fe 2p", "A", "710.1", "0.8", "13", "2:1", False, "O 1s"],
            ["Fe 2p", "B", "712.2", "0.7", "12.9", "3:2", True, "O 1s"],
            ["O 1s", "C", "531", "0.5", "0", "1:0", False, ""],
        ]

        def create(d):
            with patch("ui_library.QInputDialog.getText", return_value=("My group", True)):
                d.new_group()
            for row in rows:
                d.insert(row)
            d.accept()

        self.modal(create)
        self.w.library_btn.click()
        self.restart()
        model = self.w.active_presets()["Fe 2p"]
        self.assertEqual(model.linked, "O 1s")
        self.assertEqual([(s.label, s.radius, s.oxide) for s in model.states], [("A",.8,False),("B",.7,True)])
        self.assertEqual(model.states[1].ratio, (3,2))
        self.assertEqual(model.states[1].split, 12.9)
        settings = self.w.store.path.read_bytes()
        self.w.demo_btn.click()
        self.assertEqual([s.name for s in self.w.samples], ["Sample-A", "Sample-B", "Sample-C"])
        self.assertEqual(tuple(self.w.current.spectra), ("Core 1", "C 1s"))
        self.w.side.offset.setValue(99)
        self.modal(lambda d: d.apply.click())
        self.w.calibration.click()
        self.w.chart.views.set_index(1)
        self.w.side.states.item(1).setCheckState(Qt.CheckState.Unchecked)
        self.w.side.run.click()
        self.assertIn("Core 1", self.w.current.fits)
        self.restart()
        self.assertEqual(self.w.store.path.read_bytes(), settings)
        self.assertEqual(self.w.side.offset.value(), 65)

        def edit(d):
            d.table.item(0, 2).setText("710.3")
            d.table.selectRow(1)
            d.remove_states()
            d.accept()

        self.modal(edit)
        self.w.library_btn.click()
        self.assertEqual(self.w.active_presets()["Fe 2p"].states[0].center, 710.3)
        self.assertEqual(len(self.w.active_presets()["Fe 2p"].states), 1)
        self.modal(lambda d: (d.delete_group(), d.accept()))
        self.w.library_btn.click()
        self.restart()
        self.assertEqual(self.w.store.data["selected_ids"], [])
        self.assertEqual(self.w.active_presets(), {})

    def test_manual_shift_and_platform_reimport_on_carbon_spectrum(self):
        path = self.spectrum("A_C1s")

        def manual(d):
            d.manual.click()
            d.offset.setValue(.245)
            d.apply.click()

        self.modal(manual)
        self.w.import_files([path])
        self.assertEqual(self.w.current.status, "手工平移")
        self.restart()
        self.modal(lambda d: d.use_saved.click())
        self.w.import_files([path])
        self.assertAlmostEqual(self.w.current.shift_ev, .245)
        self.modal(lambda d: d.skip.click())
        self.w.import_files([path])
        self.assertEqual((self.w.current.status, self.w.current.shift_ev), ("平台已校", 0.))
        self.restart()
        self.modal(lambda d: d.use_saved.click())
        self.w.import_files([path])
        self.assertEqual((self.w.current.status, self.w.current.shift_ev), ("平台已校", 0.))

    def test_user_model_with_state_specific_doublets(self):
        models = catalog([
            ["Ti 2p", "A", "456", ".6", "5.8", "2:1", False, ""],
            ["Ti 2p", "B", "458", ".5", "5.7", "3:2", True, ""],
        ])
        x = np.arange(445, 480, .05)
        raw = np.full_like(x, 40.)
        for p, state in template_states("Ti 2p", models):
            raw += state_profile(x, state.center, 1., 300., .3, p)
        sample = Sample("Test", {"Ti 2p": Spectrum(x, raw)})
        result = fit_spectrum(sample, "Ti 2p", method="Linear", presets=models)
        for peak, (split, ratio) in zip(result.peaks, ((5.8, 2.), (5.7, 1.5))):
            self.assertAlmostEqual(peak.partner_be - peak.center, split)
            self.assertAlmostEqual(peak.area / peak.partner_area, ratio)
        self.assertAlmostEqual(result.oxide_percent(), 50., delta=.1)
        sample.fits["Ti 2p"] = result
        models.clear()
        path = self.folder / "snapshot.xlsx"
        export_excel(path, [sample], sample)
        book = load_workbook(path, read_only=True)
        try:
            rows = list(book["Fit_Parameters"].values)[1:]
            self.assertEqual([(r[12], r[13]) for r in rows], [(5.8, "2:1"), (5.7, "3:2")])
        finally:
            book.close()
        free = fit_spectrum(sample, "Ti 2p")
        self.assertEqual(len(free.peaks), 1)
        self.assertIsNone(free.peaks[0].partner_be)

    def test_atomic_write_failure_leaves_last_settings(self):
        store = UserStore()
        store.save()
        before = json.loads(store.path.read_text(encoding="utf-8"))
        store.data["preferences"]["offset"] = 84
        with patch("xps_core.user_store.os.replace", side_effect=OSError("busy")):
            with self.assertRaises(OSError):
                store.save()
        self.assertEqual(UserStore().data, before)
        self.assertEqual(list(store.path.parent.iterdir()), [store.path])
        with self.assertRaises(ValueError):
            catalog([["Fe 2p","A","nan","1","0","1:0",False,""]])
