import csv
import io
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile
from xml.etree import ElementTree
import numpy as np
from openpyxl import load_workbook

from model_cases import demo_series, fit_spectrum
from xps_core.export_xps import curve_columns,export_excel,origin_tsv
from xps_core.fitting import RATIO_TITLE,calibrate,main_peak
from xps_core.models import Sample,Spectrum


class ExportTests(unittest.TestCase):
    def test_stack_keeps_independent_x_and_display_values(self):
        a = Sample("A",{"C 1s":Spectrum([287,286,285,284],[20,50,3,10])})
        b = Sample("B",{"C 1s":Spectrum([286.5,285.5,284.5],[11,2,8])})
        calibrate(b,"手工平移",0.2)
        text = origin_tsv([a,b],"C 1s",offset=0.75)
        header,*rows = list(csv.reader(io.StringIO(text),delimiter="\t"))
        j = header.index("B | C 1s | BE (eV)")
        self.assertEqual(rows[0][0],"287")
        self.assertEqual(float(rows[0][j]),286.7)
        self.assertEqual(rows[-1][j],"")
        k = header.index("B | C 1s | Display (a.u.)")
        np.testing.assert_allclose([float(row[k]) for row in rows[:3]],[1.75,.75,1.4166666667])
        self.assertEqual(rows[0][header.index("A | C 1s | Background (counts/s)")],"")

    def test_fitted_curve_window_and_av_values(self):
        s = demo_series()[0]
        spec = s.spectra["Te 3d"]
        spec.av["Envelope"] = np.full_like(spec.raw,88.)
        fit = fit_spectrum(s,"Te 3d",window=(588.5,570))
        s.fits["Te 3d"] = fit
        full = curve_columns(s,"Te 3d")
        self.assertTrue(np.isnan(full["Envelope (counts/s)"][0]))
        self.assertEqual(full["AV Envelope (counts/s)"][0],88)
        tsv = origin_tsv([s],"Te 3d","fit")
        header,*rows = list(csv.reader(io.StringIO(tsv),delimiter="\t"))
        self.assertEqual(len(rows),len(fit.x))
        for name,curve in (("Envelope",fit.envelope),("Background",fit.bg),("Residual",fit.residual),
                           ("Raw",fit.raw),*fit.curves.items()):
            k = header.index(f"{s.name} | Te 3d | {name} (counts/s)")
            np.testing.assert_allclose([float(r[k]) for r in rows],curve)

    def test_workbook_numbers_metadata_and_missing_reference(self):
        samples = demo_series()[:2]
        ref,s = samples
        del ref.spectra["Bi 4f"]
        s.name = "=sample/A"
        calibrate(s)
        s.fits["Sb 3d"] = fit_spectrum(s,"Sb 3d")
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"results.xlsx"
            export_excel(path,samples,ref)
            book = load_workbook(path,data_only=False)
            try:
                self.assertEqual(book.sheetnames[:2],["Shift_And_Ratio","Fit_Parameters"])
                self.assertEqual(len(book.sheetnames),2+sum(len(v.spectra) for v in samples))
                summary = list(book.worksheets[0].values)
                self.assertIn("氧化态 · "+RATIO_TITLE,summary[0])
                row = next(t for t in summary if t[0]==s.name and t[3]=="Sb 3d")
                self.assertEqual(row[2],ref.name)
                self.assertAlmostEqual(row[5],s.shift_ev)
                self.assertAlmostEqual(row[7],main_peak(s,"Sb 3d")-main_peak(ref,"Sb 3d"))
                self.assertAlmostEqual(row[8],s.fits["Sb 3d"].oxide_percent())
                self.assertIsNone(next(t for t in summary if t[0]==s.name and t[3]=="Bi 4f")[7])
                params = list(book.worksheets[1].values)
                self.assertEqual(len(params),5)
                self.assertEqual(book.worksheets[1]["A2"].data_type,"s")
                self.assertEqual(params[1][13],"3:2")
                self.assertAlmostEqual(params[1][9],params[1][7]+params[1][8])
                self.assertAlmostEqual(params[1][14]+params[2][14],100)
                curves = list(book[row[-1]].values)
                self.assertAlmostEqual(curves[1][0],s.energy("Sb 3d")[0])
                self.assertAlmostEqual(curves[1][1],s.spectra["Sb 3d"].raw[0])
            finally:
                book.close()
            with ZipFile(path) as archive:
                for item in ("docProps/core.xml","docProps/app.xml"):
                    root = ElementTree.fromstring(archive.read(item))
                    for node in root.iter():
                        if node.tag.split("}")[-1] in ("creator","lastModifiedBy","Company","Manager"):
                            self.assertFalse(node.text)
