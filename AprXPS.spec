# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from importlib.metadata import distribution, PackageNotFoundError
import sys

root = Path(SPECPATH)
# Retain the notices supplied by each runtime wheel, including vendored libraries.
notices = [(str(root / "docs" / "licenses"), "licenses/Qt"),
           (str(Path(sys.base_prefix) / "LICENSE.txt"), "licenses/Python")]
for name in ("PySide6", "PySide6-Essentials", "PySide6-Addons", "shiboken6", "numpy", "scipy",
             "matplotlib", "openpyxl", "xlrd", "pillow", "contourpy", "cycler", "fonttools",
             "kiwisolver", "pyparsing", "python-dateutil", "packaging", "et-xmlfile", "pyinstaller",
             "tzdata", "six"):
    try:
        dist = distribution(name)
    except PackageNotFoundError:
        if name in ("tzdata", "six"):
            continue
        raise
    for file in dist.files or ():
        if any(part.endswith(".dist-info") for part in file.parts) and (
                "licenses" in file.parts or file.name.lower().startswith(("licen", "copying", "notice"))):
            notices.append((str(dist.locate_file(file)), f"licenses/{name}-{dist.version}/{file.parent.as_posix()}"))
a = Analysis([str(root / "app.py")], pathex=[str(root)], binaries=[],
             datas=[(str(root / "assets"), "assets"), *notices],
             hiddenimports=["matplotlib.backends.backend_qtagg", "PySide6.QtSvg"],
             hooksconfig={"matplotlib":{"backends":["QtAgg"]}},
             excludes=["tkinter","_tkinter","IPython","pytest","notebook","PyQt5","PyQt6","PySide2",
                       "PySide6.QtPdf", "PySide6.QtPdfWidgets"])
# Qt image-format hooks may collect the PDF image plugin independently of QtPdf imports.
excluded_files = {"qt6pdf.dll", "qt6pdfwidgets.dll", "qpdf.dll",
                  "qt6virtualkeyboard.dll", "qtvirtualkeyboardplugin.dll"}
a.binaries = [entry for entry in a.binaries if Path(entry[0]).name.lower() not in excluded_files]
a.datas = [entry for entry in a.datas if Path(entry[0]).name.lower() not in excluded_files]
archive = PYZ(a.pure)
exe = EXE(archive,a.scripts,[],exclude_binaries=True,name="AprXPS",
          icon=str(root / "assets" / "aprxps.ico"),console=False,upx=False)
collection = COLLECT(exe,a.binaries,a.datas,name="AprXPS",upx=False)
