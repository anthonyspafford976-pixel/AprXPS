"""Render the actual Qt windows at 1440 x 880, including the modal review."""
import json
import os
import tempfile
from pathlib import Path
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from PySide6.QtCore import QPoint, QTimer
from app import App, application


def render(config):
    config.write_text(json.dumps({"screens": [{"name": "Preview", "width": 1700, "height": 1080}]}))
    os.environ["QT_QPA_PLATFORM"] = "offscreen:configfile=" + os.path.relpath(config)

    qt = application()
    out = ROOT / "work"
    out.mkdir(exist_ok=True)
    os.environ["APRXPS_CONFIG_DIR"] = str(config.parent)
    win = App()
    win.demo_btn.click()
    win.resize(1440, 880)
    win.move(80, 60)
    win.show()

    def grab(name, dialog=None):
        qt.processEvents()
        win.chart.canvas.draw()
        if dialog:
            dialog.canvas.draw()
        qt.processEvents()
        corner = win.mapToGlobal(QPoint(0, 0))
        frame = win.screen().grabWindow(0, corner.x(), corner.y(), win.width(), win.height())
        assert frame.width() == 1440 and frame.height() == 880
        assert frame.save(str(out / f"preview_{name}.png"))

    def capture_calibration():
        modal = qt.activeModalWidget()
        try:
            grab("calibrate", modal)
        finally:
            modal.apply.click()

    QTimer.singleShot(100, capture_calibration)
    win.calibration.click()
    grab("series")
    win.chart.views.set_index(1)
    win.side.run.click()
    assert win.region in win.current.fits and win.chart.handles
    grab("fit")
    win.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(dir=ROOT / "tests") as tmp:
        render(Path(tmp) / "screen.json")
