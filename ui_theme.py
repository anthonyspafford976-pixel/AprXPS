"""Warm Qt palette, native SVG icon engines and a keyboard-accessible segmented control."""
import os
import unicodedata
from pathlib import Path

from PySide6.QtCore import Qt, Signal, QSize
from PySide6.QtGui import QFont, QFontDatabase, QIcon
from PySide6.QtWidgets import QButtonGroup, QFrame, QHBoxLayout, QPushButton

ASSETS = Path(__file__).resolve().parent / "assets"
BRAND_PNG = ASSETS / "brand" / "aprxps-brand.png"


def plain_text(value):
    """Flatten typographic indices in imported labels and core diagnostics."""
    return "".join(unicodedata.normalize("NFKC", c)
                   if unicodedata.decomposition(c).startswith(("<super>", "<sub>"))
                   else c for c in value)


def icon(name, size=18):
    if name == "aprxps":
        brand = QIcon(str(ASSETS / "aprxps.ico"))
        brand.addFile(str(BRAND_PNG))
        return brand
    # Qt's SVG icon engine paints at the display's native device-pixel ratio.
    return QIcon(str(ASSETS / (name + ".svg")))


def install_theme(app):
    app.setStyle("Fusion")
    if os.name == "nt" and app.platformName() == "offscreen" and not QFontDatabase.families():
        fonts = Path(os.environ["SystemRoot"]) / "Fonts"
        for filename in ("segoeui.ttf","seguisb.ttf","segoeuib.ttf","msyh.ttc","msyhbd.ttc"):
            QFontDatabase.addApplicationFont(str(fonts / filename))
    font = QFont(["Segoe UI", "Microsoft YaHei UI"])
    font.setPixelSize(14)
    app.setFont(font)
    app.setWindowIcon(icon("aprxps"))
    qss = (ASSETS / "aprxps.qss").read_text(encoding="utf-8")
    app.setStyleSheet(qss.replace("@ASSETS@", ASSETS.as_posix()))


class Segmented(QFrame):
    changed = Signal(int)

    def __init__(self, labels, index=0, parent=None):
        super().__init__(parent)
        self.setObjectName("segments")
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        row = QHBoxLayout(self)
        row.setContentsMargins(3, 3, 3, 3)
        row.setSpacing(2)
        for i, label in enumerate(labels):
            button = QPushButton(label)
            button.setProperty("role", "segment")
            button.setCheckable(True)
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            button.setMinimumHeight(34)
            self.group.addButton(button, i)
            row.addWidget(button, 1)
        self.group.button(index).setChecked(True)
        self.group.idToggled.connect(self._toggle)

    def _toggle(self, index, checked):
        if checked:
            self.changed.emit(index)

    def set_index(self, index):
        self.group.button(index).setChecked(True)

    def index(self):
        return self.group.checkedId()



