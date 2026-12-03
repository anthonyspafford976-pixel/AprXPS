import tempfile
import unittest
from pathlib import Path

import numpy as np
import xlrd
from openpyxl import Workbook

from generate_synthetic_biff8 import generate
from xps_core.io_xps import read_sample


class ImportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.fixture = Path(self.tmp.name)/"synthetic.xls"

    def test_binary_avantage_layout(self):
        generate(self.fixture)
        self.assertEqual(xlrd.open_workbook(str(self.fixture)).biff_version, 80)
        self.assertEqual(self.fixture.read_bytes()[:8],bytes.fromhex("d0cf11e0a1b11ae1"))
        s = read_sample(self.fixture)
        self.assertEqual(list(s.spectra),["Te 3d","Sb 3d","C 1s","Bi 4f","XPS Survey"])
        spec = s.spectra["Te 3d"]
        self.assertEqual(len(spec.be),91)
        self.assertTrue(np.all(np.diff(spec.be)<0))
        self.assertEqual(spec.be[0],590)
        self.assertEqual(spec.metadata["Source Gun Type"],"Al K Alpha")
        self.assertEqual(spec.metadata["Number of Scans"],"10")
        self.assertEqual(spec.metadata["Energy Step Size"],"0.100 eV")
        self.assertEqual(spec.unit,"counts/s")
        self.assertAlmostEqual(spec.raw[42],1000)
        self.assertEqual(spec.av["Background"][0],0)
        self.assertEqual(spec.av["Background"][1],200)
        np.testing.assert_allclose(spec.av["Envelope"],spec.raw)
        np.testing.assert_allclose(spec.av["AV component A"],spec.raw-200)

    def test_generated_biff8_physical_columns_and_nul(self):
        source = xlrd.open_workbook(str(generate(self.fixture)), on_demand=True)
        try:
            sheet = source.sheet_by_name("Te3d Scan")
            self.assertEqual(sheet.row_values(0)[:2], ["Axis", "Energy"])
            self.assertEqual(sheet.row_values(14)[:4], ["Binding Energy (E)", "", "Backgnd.", ""])
            self.assertEqual(sheet.row_values(15)[:4], ["eV", "", "counts/s", "counts/s"])
            self.assertIn("\x00", sheet.cell_value(16, 2))
            raw = sheet.col_values(3, 16)
        finally:
            source.release_resources()
        spec = read_sample(self.fixture).spectra["Te 3d"]
        np.testing.assert_array_equal(spec.raw, raw)
        np.testing.assert_allclose(spec.be, 590 - np.arange(91)/10)

    def test_avantage_xlsx_equivalent(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"A1.xlsx"
            source = xlrd.open_workbook(str(generate(self.fixture)))
            wb = Workbook()
            wb.remove(wb.active)
            for sheet in source.sheets():
                tab = wb.create_sheet(sheet.name)
                for i in range(sheet.nrows):
                    tab.append([x.replace("\x00","0") if isinstance(x,str) else x for x in sheet.row_values(i)])
            wb.save(path)
            wb.close()
            sample = read_sample(path)
            self.assertEqual(len(sample.spectra),5)
            spec = sample.spectra["Sb 3d"]
            np.testing.assert_allclose(spec.be,544-np.arange(91)/10)
            self.assertEqual(spec.av["Background"][0],0)

    def test_generic_single_sheet_xlsx_and_multiple_intensities(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d)/"specimen.xlsx"
            wb = Workbook()
            tab = wb.active
            tab.title = "Sheet1"
            tab.append(["BE (eV)","series A","series B"])
            for i in range(3):
                tab.append([10+i,i**2,20+i])
            wb.save(path)
            wb.close()
            s = read_sample(path)
            self.assertEqual(list(s.spectra),["series A","series B"])
            np.testing.assert_array_equal(s.spectra["series B"].raw,[22,21,20])

    def test_text_tables_and_encodings(self):
        with tempfile.TemporaryDirectory() as d:
            for n,(sep,header,encoding,ext) in enumerate((
                (",","Binding Energy (eV),Counts / s\n","utf-8-sig","csv"),
                (";","结合能;强度\n","gb18030","csv"),
                ("\t","BE\tIntensity\n","utf-16","txt"),
                ("   ","","utf-8","txt"),
            )):
                with self.subTest(sep=sep):
                    path = Path(d)/f"A{n}_C1s.{ext}"
                    path.write_text(header+"\n".join(f"{280+i}{sep}{10+i}" for i in range(4)),encoding=encoding)
                    spec = read_sample(path).spectra["C 1s"]
                    np.testing.assert_array_equal(spec.be,[283,282,281,280])
                    np.testing.assert_array_equal(spec.raw,[13,12,11,10])

    def test_whitespace_headings_and_decimal_comma(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"Te3d.txt"
            p.write_text("# Binding Energy (eV) Counts / s\n570 215\n571 361\n572 640\n")
            spec = read_sample(p).spectra["Te 3d"]
            self.assertEqual(spec.unit,"counts/s")
            np.testing.assert_equal(spec.be,[572,571,570])
            p.write_text("BE;Raw;Backgnd.;Te oxide;Envelope\n572,2;215;30;185;215\n"
                         "572,1;200;29;171;200\n572,0;180;29;151;180")
            spec = read_sample(p).spectra["Te 3d"]
            np.testing.assert_allclose(spec.be,[572.2,572.1,572.0])
            np.testing.assert_equal(spec.av["Te oxide"],[185,171,151])

    def test_invalid_file_and_duplicate_energy(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d)/"invalid.csv"
            for data in ("title\nnothing here","BE,Raw\n2,1\n2,2\n1,8"):
                p.write_text(data,encoding="utf8")
                with self.assertRaises(ValueError):
                    read_sample(p)
