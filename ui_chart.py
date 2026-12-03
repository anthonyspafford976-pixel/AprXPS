"""QtAgg figures for series overlays and constrained fits."""
from colorsys import hls_to_rgb
from dataclasses import replace

import numpy as np
from matplotlib import rcParams
from matplotlib.backends.backend_qtagg import FigureCanvasQTAgg, NavigationToolbar2QT
from matplotlib.colors import to_hex
from matplotlib.figure import Figure
from matplotlib.ticker import MaxNLocator
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout, QListWidget,
                               QListWidgetItem, QSizePolicy, QSplitter, QVBoxLayout)

from ui_panels import Results, button, card, label
from ui_theme import Segmented, plain_text
from xps_core.fitting import AUTO, calibrate, background, state_profile, template_states
from xps_core.export_xps import stack_curves

PALETTE = ("#AB7017", "#367FA8", "#348875", "#A8596F", "#77629F", "#8A7355")
INK = "#38342E"
rcParams.update({"font.family": ["Segoe UI", "Microsoft YaHei", "DejaVu Sans"],
                 "svg.fonttype": "none", "axes.unicode_minus": False, "legend.frameon": False})


def sample_color(index):
    if index < len(PALETTE):
        return PALETTE[index]
    return to_hex(hls_to_rgb((index * 0.61803399) % 1, 0.40, 0.48))


def plot_name(text, limit=28):
    text = plain_text(text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


class ChartPanel(QSplitter):
    windowChanged = Signal(tuple)
    peakChanged = Signal(str, tuple)

    def __init__(self):
        super().__init__(Qt.Orientation.Vertical)
        self.setHandleWidth(8)
        plot = card()
        self.addWidget(plot)
        col = QVBoxLayout(plot)
        col.setContentsMargins(14, 10, 14, 8)
        bar = QHBoxLayout()
        self.views = Segmented(["系列对比", "单谱分峰"])
        self.region = QComboBox()
        self.region.setAccessibleName("当前谱区")
        self.region.setMinimumContentsLength(6)
        self.region.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        bar.addWidget(self.views)
        bar.addWidget(self.region)
        bar.addStretch()
        self.zoom = button("", "tool", "zoom")
        self.zoom.setCheckable(True)
        home = button("", "tool", "reset")
        for control, name in ((self.zoom, "框选放大"), (home, "复位视图")):
            control.setFixedSize(34, 34)
            control.setAccessibleName(name)
            control.setToolTip(name)
            bar.addWidget(control)
        col.addLayout(bar)
        self.pending = label("", "notice")
        col.addWidget(self.pending, 0, Qt.AlignmentFlag.AlignLeft)
        self.pending.hide()
        self.figure = Figure(figsize=(7, 4.3), layout="constrained", facecolor="white")
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(160, 120)
        self.canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        col.addWidget(self.canvas, 1)
        self.navigation = NavigationToolbar2QT(self.canvas, plot)
        self.navigation.hide()
        self.zoom.clicked.connect(self.navigation.zoom)
        home.clicked.connect(self.reset)
        self.results = Results()
        self.addWidget(self.results)
        self.setCollapsible(0, False)
        self.setCollapsible(1, True)
        self.setSizes([720, 280])
        self.guides = []
        self.series_lines = []

        self.handles = {}
        self.previews = {}
        self.drag = None
        for event, callback in (("button_press_event", self._press),
                                ("motion_notify_event", self._motion),
                                ("button_release_event", self._release)):
            self.canvas.mpl_connect(event, callback)

    def _axes(self):
        self.figure.clear()
        self.navigation.update()
        self.guides.clear()
        self.series_lines.clear()
        self.handles.clear()
        self.previews.clear()
        self.drag = None
        self.ax = self.figure.subplots()
        for ax in self.figure.axes:
            ax.spines[["top", "right"]].set_visible(False)
            ax.spines[["left", "bottom"]].set_color("#A59A89")
            ax.tick_params(colors=INK, direction="out", labelsize=9)
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
        self.figure.axes[-1].set_xlabel("Binding energy (eV)")
        self.ax.xaxis.set_inverted(True)

    def _finish(self):
        self.full_view = [(ax.get_xlim(), ax.get_ylim()) for ax in self.figure.axes]
        self.canvas.draw_idle()

    def reset(self):
        for ax, (x, y) in zip(self.figure.axes, self.full_view):
            ax.set_xlim(x)
            ax.set_ylim(y)
        self.canvas.draw_idle()

    def series(self, samples, region, colors, normalized, offset):
        self._axes()
        self.normalized = normalized
        self.ax.set_title(plot_name(region) or "系列对比", loc="left", fontsize=13, color=INK)
        curves = list(stack_curves(samples, region, normalized, 0))
        self.span = 1 if normalized else max((np.ptp(y) for _, y in curves), default=1)
        units = sorted({s.spectra[region].unit for s, _ in curves})
        self.intensity_label = "Normalized intensity" if normalized else f"Intensity ({' / '.join(units)})"
        for sample, base in curves:
            x = sample.energy(region)
            color = colors[sample]
            line, = self.ax.plot(x, base, color=color, lw=1.35, label=plot_name(sample.name))
            annotation = self.ax.annotate(plot_name(sample.name), (x[-1], base[-1]),
                                          xytext=(6, 0), textcoords="offset points",
                                          color=color, va="center", fontsize=9)
            self.series_lines.append((line, annotation, base))
        if curves:
            self.legend = self.ax.legend(fontsize=9, loc="upper left", bbox_to_anchor=(1, 1))
        else:
            self.legend = None
            self.ax.text(.5, .5, "选择含此谱区的样品以显示谱图", transform=self.ax.transAxes, ha="center")
        self.series_xlim = self.ax.get_xlim()
        self.update_offset(offset)

    def update_offset(self, offset):
        for i, (line, annotation, base) in enumerate(self.series_lines):
            y = base + i * offset * self.span
            line.set_ydata(y)
            annotation.xy = (line.get_xdata()[-1], y[-1])
            annotation.set_visible(offset >= .30)
        if self.legend:
            self.legend.set_visible(offset < .30)
        hide_ticks = self.normalized and offset > 0
        self.ax.tick_params(axis="y", labelleft=not hide_ticks, left=not hide_ticks)
        self.ax.set_ylabel("Normalized intensity (offset)" if hide_ticks else self.intensity_label)
        self.ax.relim()
        self.ax.autoscale(enable=True, axis="y")
        self.full_view = [(self.series_xlim, self.ax.get_ylim())]
        self.canvas.draw_idle()

    def single(self, sample, region, window):
        spec = sample.spectra.get(region) if sample else None
        fit = sample.fits.get(region) if sample else None
        imported = spec.av if spec else {}
        envelope = fit.envelope if fit else imported.get("Envelope")
        self._axes()
        self.component_colors = {}
        self.ax.set_title(f"{plot_name(sample.name)}  ·  {plot_name(region)}" if spec else "单谱分峰",
                          loc="left", fontsize=13, color=INK)
        if spec:
            self.energy = sample.energy(region)
            x = fit.x if fit else self.energy
            self.raw = spec.raw
            self.ax.plot(self.energy, self.raw, ".", ms=2.2, color="#777570", label="Raw")
            self.ax.set_ylabel(f"Intensity ({spec.unit})")
            bg = fit.bg if fit else imported.get("Background")
            if bg is not None:
                self.ax.plot(x, bg, "--", lw=.9, color="#837D72", label=fit.method if fit else "AV background")
            components = fit.curves if fit else {k: v for k, v in imported.items()
                                                  if k not in ("Envelope", "Background")}
            for i, (name, curve) in enumerate(components.items()):
                color = self.component_colors[name] = sample_color(i)
                top = bg + curve if fit else curve
                if bg is not None:
                    self.ax.fill_between(x, bg, top, color=color, alpha=.13)
                self.ax.plot(x, top, lw=1, color=color, label=plot_name(name))
            if envelope is not None:
                self.ax.plot(x, envelope, lw=1.6, color="#50382E",
                             label="Envelope" if fit else "Avantage envelope")
            if components or envelope is not None or bg is not None:
                self.ax.legend(fontsize=8, ncols=2)
            # Guides are editor overlays. Their positions must not autoscale the data.
            self.ax.set_xlim(self.ax.get_xlim())
            for i, value in enumerate(window):
                line = self.ax.axvline(value, ls="--", lw=1.2, color="#BF8628", alpha=.85)
                line.set_gid(f"fit-window-{i}")
                self.guides.append(line)
        self._finish()

    def set_window(self, window):
        for line, value in zip(self.guides, window):
            line.set_xdata([value, value])
        self.canvas.draw_idle()

    def edit_peaks(self, settings, fit=None):
        for artist in (*self.handles.values(), *self.previews.values()):
            artist.remove()
        self.handles.clear()
        self.previews.clear()
        self.terms = {}
        if not self.guides or not settings.template:
            return
        x = self.energy
        mask = (x <= settings.high) & (x >= settings.low)
        self.edit_x = x[mask]
        if mask.sum() < 2:
            self.canvas.draw_idle()
            return
        raw = self.raw[mask]
        try:
            self.edit_bg = background(self.edit_x, raw)
        except ValueError:
            self.canvas.draw_idle()
            return
        peaks = {p.state: p for p in fit.peaks} if fit and fit.template == settings.template else {}
        for index, (preset, state) in enumerate(template_states(settings.template, settings.presets)):
            name = state.label
            if name not in settings.states:
                continue
            peak = peaks.get(name)
            if fit and fit.constraints.get((preset.region, name)) != preset:
                peak = None
            center = peak.center if peak else state.center
            width = peak.fwhm if peak else 1.0
            height = (state_profile(center, center, width, peak.total, .30, preset) if peak else
                      max(1e-8, np.interp(center, self.edit_x[::-1], (raw - self.edit_bg)[::-1])))
            center, width, height = settings.seeds.get(name, (center, width, height))
            if not self.edit_x[-1] <= center <= self.edit_x[0]:
                continue
            self.terms[name] = (preset, state, width)
            color = self.component_colors.get(name, sample_color(index))
            line, = self.ax.plot([], [], ":", color=color, lw=1.5, visible=False)
            line.set_gid("peak-preview")
            handle, = self.ax.plot([], [], "o", ms=7, color=color, mec="white", mew=1.2, zorder=8)
            handle.set_gid("peak-handle")
            self.previews[name], self.handles[name] = line, handle
            self._position_peak(name, center, height, name in settings.seeds)
        self.canvas.draw_idle()

    def _base(self, center):
        return np.interp(center, self.edit_x[::-1], self.edit_bg[::-1])

    def _position_peak(self, name, center, height, preview):
        preset, _, width = self.terms[name]
        self.handles[name].set_data([center], [self._base(center) + height])
        if preview:
            area = height / state_profile(center, center, width, 1, .30, preset)
            y = self.edit_bg + state_profile(self.edit_x, center, width, area, .30, preset)
            self.previews[name].set_data(self.edit_x, y)
            self.previews[name].set_visible(True)

    def move_peak(self, name, energy, intensity, commit=True):
        """Place a handle in plot coordinates; store its net height above Shirley."""
        if name not in self.handles or not np.isfinite([energy, intensity]).all():
            return
        preset, state, width = self.terms[name]
        low = max(state.bounds[0], self.edit_x[-1])
        high = min(state.bounds[1], self.edit_x[0] - preset.split)
        if low > high:
            return
        center = float(np.clip(energy, low, high))
        height = max(1e-8, intensity - self._base(center))
        self._position_peak(name, center, height, True)
        if commit:
            self.peakChanged.emit(name, (center, width, height))
        self.canvas.draw_idle()

    def move_boundary(self, index, energy, commit=True):
        if index not in (0, 1) or not self.guides or not np.isfinite(energy):
            return
        hi, lo = (g.get_xdata()[0] for g in self.guides)
        step = np.min(-np.diff(self.energy))
        if index == 0:
            hi = float(np.clip(energy, min(self.energy[0], lo + step), self.energy[0]))
        else:
            lo = float(np.clip(energy, self.energy[-1], max(self.energy[-1], hi - step)))
        self.set_window((hi, lo))
        if commit:
            self.windowChanged.emit((hi, lo))

    def _hit(self, event):
        if self.navigation.mode or event.inaxes is not self.ax:
            return None
        for name, handle in self.handles.items():
            if handle.contains(event)[0]:
                return "peak", name
        for i, line in enumerate(self.guides):
            if line.contains(event)[0]:
                return "boundary", i
        return None

    def _press(self, event):
        if event.button == 1:
            self.drag = self._hit(event)

    def _motion(self, event, commit=False):
        if self.drag is None:
            hit = self._hit(event)
            if hit:
                cursor = Qt.CursorShape.SizeHorCursor if hit[0] == "boundary" else Qt.CursorShape.SizeAllCursor
                self.canvas.setCursor(cursor)
            elif not self.navigation.mode:
                self.canvas.unsetCursor()
            return
        # Keep coordinates valid when releasing just outside the plot.
        x, y = self.ax.transData.inverted().transform((event.x, event.y))
        kind, target = self.drag
        if kind == "boundary":
            self.move_boundary(target, x, commit)
        else:
            self.move_peak(target, x, y, commit)

    def _release(self, event):
        if self.drag and event.button == 1:
            self._motion(event, commit=True)
            self.drag = None

    def save(self, path, dpi):
        overlays = [*self.guides, *self.handles.values(), *self.previews.values()]
        visible = [artist.get_visible() for artist in overlays]
        for artist in overlays:
            artist.set_visible(False)
        try:
            self.figure.savefig(path, dpi=dpi, bbox_inches="tight", facecolor="white")
        finally:
            for artist, shown in zip(overlays, visible):
                artist.set_visible(shown)
            self.canvas.draw_idle()


class CalibrationDialog(QDialog):
    """Stage absolute offsets on native energy axes until the batch is accepted."""
    def __init__(self, samples, parent=None, selected=0, importing=False, prefer_platform=False):
        super().__init__(parent)
        self.setWindowTitle("C 1s 荷电校准")
        self.setModal(True)
        self.resize(860, 540)
        self.samples = list(samples)
        self.positions = {}
        self.offsets = {}
        self.importing = importing
        self.manual_edits = {s for s in samples if s.status == "手工平移"}
        self.dragging = False
        self.marker = None
        page = QVBoxLayout(self)
        page.setContentsMargins(20, 18, 20, 18)
        page.setSpacing(12)
        page.addWidget(label("C 1s 荷电校准"))
        area = QHBoxLayout()
        page.addLayout(area, 1)
        self.list = QListWidget()
        self.list.setFixedWidth(176)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.setTextElideMode(Qt.TextElideMode.ElideRight)
        area.addWidget(self.list)
        plot = card()
        stack = QVBoxLayout(plot)
        area.addWidget(plot, 1)
        self.figure = Figure(layout="constrained")
        self.ax = self.figure.subplots()
        self.canvas = FigureCanvasQTAgg(self.figure)
        self.canvas.setMinimumSize(200, 160)
        stack.addWidget(self.canvas)
        self.readout = label("", "muted")
        stack.addWidget(self.readout)
        self.manual = QCheckBox("手动输入偏移量")
        self.manual.toggled.connect(self._manual_mode)
        stack.addWidget(self.manual)
        self.offset = QDoubleSpinBox()
        self.offset.setRange(-100, 100)
        self.offset.setDecimals(3)
        self.offset.setSingleStep(.05)
        self.offset.setSuffix(" eV")
        self.offset.setAccessibleName("手动能量偏移")
        self.offset.valueChanged.connect(self._offset_changed)
        stack.addWidget(self.offset)
        actions = QHBoxLayout()
        page.addLayout(actions)
        actions.addStretch()
        self.skip = button("数据已校准，直接进入")
        self.apply = button("一键校准全部到 284.8 eV 并进入分析", "primary")
        self.use_saved = button("沿用上次校准")
        self.use_saved.setVisible(importing and all(s.status != "未校正" for s in samples))
        self.use_saved.clicked.connect(self.accept)
        actions.addWidget(self.use_saved)
        actions.addWidget(self.skip)
        actions.addWidget(self.apply)
        (self.skip if prefer_platform else self.apply).setDefault(True)
        self.platform_choice = prefer_platform
        self.skip.clicked.connect(lambda: self.finish(skip=True))
        self.apply.clicked.connect(lambda: self.finish(skip=False))
        for sample in self.samples:
            item = QListWidgetItem(plain_text(sample.name), self.list)
            item.setToolTip(f"{item.text()} · {sample.status} {sample.shift_ev:+.3f} eV")
            self.offsets[sample] = sample.shift_ev
            try:
                shift = sample.shift_ev if sample.status == AUTO else calibrate(replace(sample, fits={}))
            except ValueError:
                item.setToolTip(item.text() + " · 可手动输入偏移或跳过")
                continue
            self.positions[sample] = 284.8 - shift
        self.list.currentRowChanged.connect(self._select)
        self.list.setCurrentRow(selected)
        self.canvas.mpl_connect("button_press_event", self._press)
        self.canvas.mpl_connect("motion_notify_event", self._move)
        self.canvas.mpl_connect("button_release_event", self._release)

    @property
    def sample(self):
        return self.samples[self.list.currentRow()]

    def _select(self, row):
        self.dragging = False
        sample = self.sample
        spec = sample.spectra.get("C 1s")
        self.ax.clear()
        self.marker = None
        self.ax.spines[["top", "right"]].set_visible(False)
        self.ax.set_axis_on()
        if spec is not None:
            self.ax.plot(spec.be, spec.raw, color=PALETTE[0], lw=1.4)
            self.ax.set_xlabel("Binding energy (eV)")
            self.ax.set_ylabel(f"Intensity ({spec.unit})")
            self.ax.xaxis.set_inverted(True)
        else:
            self.ax.set_axis_off()
            self.ax.text(.5, .5, "缺少 C 1s 谱区", transform=self.ax.transAxes,
                         ha="center", color=INK, fontsize=14)
        if sample in self.positions and sample not in self.manual_edits:
            self.set_peak(self.positions[sample])
        else:
            self.readout.setText(("未检测到完整主峰，可点选图中峰位、输入偏移或跳过。" if spec
                                  else "可输入该样品的偏移量，保留原值即跳过此样品。"))
        self.offset.blockSignals(True)
        self.offset.setValue(self.offsets[sample])
        self.offset.blockSignals(False)
        self.manual.blockSignals(True)
        self.manual.setChecked(sample in self.manual_edits)
        self.manual.blockSignals(False)
        self.manual.setVisible(sample in self.positions)
        self.offset.setVisible(sample not in self.positions or sample in self.manual_edits)
        if sample in self.manual_edits:
            self.readout.setText("按输入值平移该样品的全部谱区")
        self.canvas.draw_idle()

    def _manual_mode(self, checked):
        if checked:
            self.manual_edits.add(self.sample)
        else:
            self.manual_edits.discard(self.sample)
        self._select(self.list.currentRow())

    def _offset_changed(self, value):
        self.offsets[self.sample] = value
        self.manual_edits.add(self.sample)

    def set_peak(self, energy):
        spec = self.sample.spectra.get("C 1s")
        if spec is None or not np.isfinite(energy):
            return
        peak = float(np.clip(energy, spec.be[-1], spec.be[0]))
        self.manual_edits.discard(self.sample)
        self.manual.blockSignals(True)
        self.manual.setChecked(False)
        self.manual.blockSignals(False)
        self.manual.show()
        self.positions[self.sample] = peak
        if self.marker is None:
            self.marker = self.ax.axvline(peak, ls="--", lw=1.3, color="#986219")
        else:
            self.marker.set_xdata([peak, peak])
        self.readout.setText(f"主峰 {peak:.3f} eV     偏移 {284.8 - peak:+.3f} eV     ·     点击或拖动调整峰位")
        self.offset.hide()
        self.canvas.draw_idle()

    def _press(self, event):
        if event.button == 1 and event.inaxes is self.ax:
            self.dragging = True
            self.set_peak(event.xdata)

    def _move(self, event):
        if self.dragging and event.inaxes is self.ax:
            self.set_peak(event.xdata)

    def _release(self, event):
        self._move(event)
        self.dragging = False

    def finish(self, skip):
        self.platform_choice = skip
        for sample in self.samples:
            if not skip and sample in self.positions and sample not in self.manual_edits:
                calibrate(sample, "手工平移", 284.8 - self.positions[sample])
                sample.status = AUTO
            elif not skip and sample in self.manual_edits:
                calibrate(sample, "手工平移", self.offsets[sample])
            elif skip and (self.importing or sample.status == "未校正"):
                calibrate(sample, "平台已校")
        self.accept()
