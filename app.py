"""Desktop workspace for series comparison and constrained single-spectrum fits."""
import sys
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QApplication, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel,
    QListWidgetItem, QMainWindow, QMenu, QMessageBox, QSplitter, QVBoxLayout, QWidget,
)

from ui_chart import CalibrationDialog, ChartPanel, sample_color
from ui_panels import Sidebar, Summary, button, label
from ui_theme import BRAND_PNG, install_theme, plain_text
from ui_library import LibraryDialog
from xps_core.user_store import UserStore, catalog
from xps_core.demo import demo_presets, demo_series
from xps_core.export_xps import export_excel, origin_tsv
from xps_core.fitting import (AUTO, SB_WARNING, FitResult, Peak, background, fit_spectrum, health_check,
                              main_peak, pseudo_voigt, state_profile, template_states)
from xps_core.io_xps import read_sample
from xps_core.presets import FREE, State, free_preset, region_name

CHECKED = Qt.CheckState.Checked
UNCHECKED = Qt.CheckState.Unchecked
USER_ROLE = Qt.ItemDataRole.UserRole
PENDING = "● 参数已改，待重新拟合"
DASH = "—"


@dataclass(frozen=True)
class FitSettings:
    template: str
    high: float
    low: float
    states: tuple
    presets: dict
    seeds: dict = field(default_factory=dict)


def fit_with_handles(sample, region, settings):
    """Use edited initial values with the same physical model and bounds as the core fit."""
    terms = [(p, s) for p, s in template_states(settings.template, settings.presets) if s.label in settings.states]
    axis = sample.energy(region)
    mask = (axis >= settings.low) & (axis <= settings.high)
    x, raw = axis[mask], sample.spectra[region].raw[mask]
    if len(x) < max(8, 4 * len(terms)):
        raise ValueError("拟合窗口内有效数据点不足")
    bg = background(x, raw)
    scale = float(np.max(raw - bg))
    if scale <= np.finfo(float).eps:
        raise ValueError("所选窗口未检测到正峰")
    signal = (raw - bg) / scale
    initial, lower, upper = [], [], []
    for preset, state in terms:
        if state.label in settings.seeds:
            center, width, height = settings.seeds[state.label]
            area = height / (scale * state_profile(center, center, width, 1, .30, preset))
        else:
            center, width = state.center, 1.
            area = max(.02, np.interp(center, x[::-1], signal[::-1]) * sum(preset.ratio) / preset.ratio[0])
        if not x[-1] <= center <= center + preset.split <= x[0]:
            raise ValueError(f"窗口未覆盖 {state.label} 的主峰与伴峰")
        initial.extend((center, width, area))
        lower.extend((state.bounds[0], .2, 0.))
        upper.extend((state.bounds[1], 5., np.inf))

    def curves(vector):
        return [state_profile(x, c, w, a, .30, preset)
                for (preset, _), (c, w, a) in zip(terms, vector.reshape(-1, 3))]

    if settings.presets[settings.template].o1s_overlap:
        anchor = x >= 535.5
        n = sum(p.region == settings.template for p, _ in terms)
        if x[-1] > 537 or x[0] < 540 or anchor.sum() <= 3 * n:
            raise ValueError(plain_text(SB_WARNING))

        def anchor_residual(vector):
            model = np.zeros(anchor.sum())
            for (preset, _), (c, w, a) in zip(terms[:n], vector.reshape(-1, 3)):
                model += a * preset.ratio[1] / sum(preset.ratio) * pseudo_voigt(x[anchor], c + preset.split, w, .30)
            return model - signal[anchor]
        stop = 3 * n
        initial[:stop] = least_squares(anchor_residual, initial[:stop], bounds=(lower[:stop], upper[:stop])).x

    result = least_squares(lambda v: sum(curves(v)) - signal, initial, bounds=(lower, upper),
                           x_scale="jac", max_nfev=1000)
    if not result.success:
        raise ValueError("分峰拟合未收敛，请调整窗口或化学态")
    components, peaks, boundary = {}, [], []
    for i, ((preset, state), (center, width, area), curve) in enumerate(
            zip(terms, result.x.reshape(-1, 3), curves(result.x))):
        major, minor = preset.ratio
        unit = area * scale / (major + minor)
        peaks.append(Peak(preset.region, state.label, center, width, unit * major,
                          center + preset.split if minor else None, unit * minor, state.oxide))
        components[state.label] = scale * curve
        if (min(center - state.bounds[0], state.bounds[1] - center, width - .2, 5 - width) < .002
                or area < .0001 or result.active_mask[3*i:3*i+3].any()):
            boundary.append(state.label)
    notes = health_check(peaks, boundary, settings.presets)
    if settings.template == "Ag 3d" and len(terms) > 1:
        notes.append("Ag 化学态峰位接近，面积比例对模型敏感，可结合 Ag MNN 谱核验")
    return FitResult(x, raw, bg, bg + sum(components.values()), components, peaks,
                     .30, "Shirley", settings.template, notes, {(p.region,s.label):p for p,s in terms})


def application():
    qt = QApplication.instance()
    if qt is None:
        qt = QApplication(sys.argv[:1])
        qt.setApplicationName("AprXPS")
        qt.setApplicationVersion("1.2")
        install_theme(qt)
    return qt


def check_item(widget, text, checked):
    item = QListWidgetItem(text, widget)
    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
    item.setCheckState(CHECKED if checked else UNCHECKED)
    return item


def r_squared(raw, envelope):
    valid = np.isfinite(raw) & np.isfinite(envelope)
    if not valid.any():
        return DASH
    raw = raw[valid]
    total = np.sum((raw - raw.mean()) ** 2)
    if total == 0:
        return DASH
    return f"{1 - np.sum((raw - envelope[valid]) ** 2) / total:.4f}"


class App(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("AprXPS")
        self.setAcceptDrops(True)
        self.collections = {0: []}
        self.store = UserStore()
        self.demo_models = demo_presets()
        self.references = {}
        self.excluded = set()
        self.colors = {}
        self.drafts = {}
        self.baselines = {}
        self.busy = False
        self.last_folder = None
        workspace = QWidget()
        workspace.setObjectName("workspace")
        self.setCentralWidget(workspace)
        page = QVBoxLayout(workspace)
        page.setContentsMargins(16, 10, 16, 8)
        page.setSpacing(8)
        self._header(page)
        self.side, self.chart = Sidebar(), ChartPanel()
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(8)
        self.split.addWidget(self.side)
        self.split.addWidget(self.chart)
        self.split.setStretchFactor(1, 1)
        self.split.setSizes([340, 900])
        page.addWidget(self.split, 1)
        self.empty = QLabel("拖入样品文件，开始谱图分析\n\n支持 XLS、XLSX、CSV 和 TXT")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.setObjectName("emptyWorkspace")
        page.addWidget(self.empty, 1)
        foot = QHBoxLayout()
        self.dot = QLabel()
        self.dot.setObjectName("statusDot")
        self.dot.setFixedSize(8, 8)
        self.status = Summary()
        self.context = label("", "muted")
        foot.addWidget(self.dot)
        foot.addWidget(self.status, 1)
        foot.addWidget(self.context)
        page.addLayout(foot)
        self.restore_display()
        self._connect()
        self.activate_collection(0)
        if self.store.error:
            self.set_status(self.store.error, "warning")
        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1360, screen.width() - 25), min(860, screen.height() - 60))

    def _header(self, page):
        head = QHBoxLayout()
        head.setSpacing(10)
        page.addLayout(head)
        logo = QLabel()
        logo.setFixedSize(40, 40)
        logo.setPixmap(QPixmap(str(BRAND_PNG)).scaled(40, 40, Qt.AspectRatioMode.KeepAspectRatio,
                                                     Qt.TransformationMode.SmoothTransformation))
        head.addWidget(logo)
        brand = QLabel("AprXPS")
        brand.setObjectName("brandTitle")
        head.addWidget(brand)
        divider = QFrame()
        divider.setObjectName("mastDivider")
        divider.setFixedSize(1, 24)
        head.addWidget(divider)
        self.dataset = QComboBox()
        self.dataset.setAccessibleName("当前系列")
        self.dataset.addItem("导入系列")
        head.addWidget(self.dataset)
        self.import_btn = button("导入样品文件", "primary", image="upload")
        head.addWidget(self.import_btn)
        self.recent_btn = button("最近", "quiet")
        self.recent_menu = QMenu(self.recent_btn)
        self.recent_btn.setMenu(self.recent_menu)
        head.addWidget(self.recent_btn)
        self.update_recent_menu()
        self.calibration = button("C 1s 校准", "quiet")
        head.addWidget(self.calibration)
        self.library_btn = button("元素组与模板", "quiet")
        self.library_btn.clicked.connect(self.edit_library)
        head.addWidget(self.library_btn)
        self.demo_btn = button("载入通用合成示例", "quiet")
        self.demo_btn.clicked.connect(self.load_demo)
        head.addWidget(self.demo_btn)
        head.addStretch()
        save = button("导出", image="download")
        save.setObjectName("exportButton")
        self.menu = QMenu(save)
        for ext, dpi in (("png", 300), ("png", 600), ("svg", 300)):
            caption = f"当前谱图 PNG ({dpi} DPI)" if ext == "png" else "当前谱图 SVG"
            self.menu.addAction(caption, lambda checked=False, e=ext, d=dpi: self.choose_image(e, d))
        self.menu.addSeparator()
        self.menu.addAction("当前视图数据 Origin TSV（复制）", self.copy_tsv)
        self.menu.addAction("整个系列汇总 Excel…", self.choose_excel)
        self.open_folder = self.menu.addAction("打开结果文件夹", self.open_last_folder)
        self.open_folder.setEnabled(False)
        save.setMenu(self.menu)
        head.addWidget(save)

    @contextmanager
    def updating(self):
        previous, self.busy = self.busy, True
        try:
            yield
        finally:
            self.busy = previous

    def _connect(self):
        s = self.side

        def bind(signal, action):
            def handle(*args):
                if not self.busy:
                    action(*args)
            signal.connect(handle)

        bind(self.dataset.currentIndexChanged, self.activate_collection)
        bind(s.include.currentRowChanged, self.select_sample)
        bind(s.include.itemChanged, self.check_sample)
        bind(self.chart.region.currentTextChanged, lambda _: self.refresh())
        bind(self.chart.views.changed, lambda _: self.sync_region())
        bind(s.template.currentTextChanged, self.change_template)
        bind(s.normalize.toggled, self.change_normalize)
        bind(s.offset.valueChanged, self.change_offset)
        bind(s.states.itemChanged, lambda _: self.settings_changed())
        bind(self.chart.windowChanged, self.window_changed)
        bind(self.chart.peakChanged, self.peak_changed)
        s.reference.clicked.connect(self.set_reference)
        self.calibration.clicked.connect(self.review_calibration)
        self.import_btn.clicked.connect(self.choose_import)
        s.run.clicked.connect(self.run_fit)
        s.add_peak.clicked.connect(self.add_free_peak)

    @property
    def samples(self):
        return self.collections[self.dataset.currentIndex()]

    @property
    def current(self):
        i = self.side.include.currentRow()
        return self.samples[i] if 0 <= i < len(self.samples) else None

    @property
    def reference(self):
        return self.references.get(self.dataset.currentIndex())

    @property
    def region(self):
        return self.chart.region.currentData() or ""

    def set_status(self, text, severity="normal"):
        self.status.setText(plain_text(text))
        for widget in (self.dot, self.status):
            widget.setProperty("severity", severity)
            widget.style().unpolish(widget)
            widget.style().polish(widget)

    def save_settings(self):
        try:
            self.store.save()
        except OSError as exc:
            self.set_status(f"本地配置保存失败 · {exc}", "warning")

    def restore_display(self):
        prefs = self.store.data["preferences"]
        with self.updating():
            self.side.normalize.setChecked(prefs.get("normalize", True) is True)
            offset = prefs.get("offset", 65)
            self.side.offset.setValue(offset if type(offset) is int and 0 <= offset <= 200 else 65)

    def change_normalize(self, checked):
        self.draw_series()
        if self.dataset.currentIndex() == 0:
            self.store.data["preferences"]["normalize"] = checked
            self.save_settings()

    def load_demo(self):
        if 1 not in self.collections:
            self.collections[1] = demo_series()
            self.dataset.addItem("临时合成示例")
        self.dataset.setCurrentIndex(1)

    def edit_library(self):
        data = self.store.data
        dlg = LibraryDialog(data["library"], data["selected_ids"], self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            data["library"] = dlg.groups
            data["selected_ids"] = [dlg.groups[dlg.index]["id"]] if dlg.index >= 0 else []
            self.save_settings()
            for key in list(self.drafts):
                if key[0] in self.collections[0]:
                    del self.drafts[key], self.baselines[key]
            self.refresh()
        dlg.deleteLater()

    def active_presets(self):
        if self.dataset.currentIndex() == 1:
            return self.demo_models
        data = self.store.data
        return next((catalog(g["rows"]) for g in data["library"] if g["id"] in data["selected_ids"]), {})

    def activate_collection(self, index):
        if index == 0:
            self.restore_display()
        self.library_btn.setVisible(index == 0)
        self.demo_btn.setVisible(index == 0)
        if self.samples and self.reference is None:
            self.references[index] = self.samples[0]
        self.reload_samples()
        self.set_status("临时合成示例 · 设置仅在本次示例会话中生效" if index else "可拖入 XLS、XLSX、CSV 或 TXT 文件")

    def reload_samples(self, index=0):
        s = self.side
        with self.updating():
            s.include.clear()
            for v in self.samples:
                if v not in self.colors:
                    self.colors[v] = sample_color(len(self.colors))
                item = check_item(s.include, v.name, v not in self.excluded)
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEditable)
                item.setData(USER_ROLE, (v is self.reference, self.colors[v]))
                item.setToolTip(plain_text(v.name + "\n" + "\n\n".join(
                    r + "\n" + "\n".join(f"{k}   {value}" for k, value in spec.metadata.items())
                    for r, spec in v.spectra.items())))
            s.include.setCurrentRow(index if self.samples else -1)
        self.empty.setVisible(not self.samples)
        self.split.setVisible(bool(self.samples))
        self.context.setText(f"{len(self.samples)} 个样品")
        self.select_sample(s.include.currentRow())

    def select_sample(self, index):
        s, v = self.side, self.current
        with self.updating():
            self.calibration.setEnabled(bool(self.samples))
            s.reference.setText("当前对照样" if v and v is self.reference else "设为对照样")
            s.reference.setEnabled(v is not None and v is not self.reference)
        self.sync_region()

    def sync_region(self):
        combo = self.chart.region
        previous = self.region
        if self.chart.views.index():
            regions = self.current.spectra if self.current else {}
        else:
            regions = dict.fromkeys(r for v in self.samples for r in v.spectra)
        with self.updating():
            combo.clear()
            for r in regions:
                combo.addItem(plain_text(r), r)
            if previous in regions:
                combo.setCurrentIndex(combo.findData(previous))
        self.refresh()

    def refresh(self):
        mode = self.chart.views.index()
        self.side.set_mode(mode)
        with self.updating():
            for i, sample in enumerate(self.samples):
                item = self.side.include.item(i)
                if mode:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsUserCheckable)
                    item.setData(Qt.ItemDataRole.CheckStateRole, None)
                else:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                    item.setCheckState(UNCHECKED if sample in self.excluded else CHECKED)
        self.chart.pending.hide()
        if mode:
            self.configure_fit()
            self.chart.single(self.current, self.region, self.window())
            self.draw_handles()
            self.show_fit_results()
        else:
            self.draw_series()
            self.show_series_results()

    def sample_record(self, sample):
        return self.store.data["last_params"].setdefault(str(Path(sample.source).resolve()), {})

    def remember_calibration(self, samples):
        for sample in samples:
            self.sample_record(sample)["calibration"] = dict(status=sample.status, shift=sample.shift_ev)
        self.save_settings()

    def remember_fit(self):
        if self.dataset.currentIndex() or not self.current:
            return
        settings = self.drafts[self.current, self.region]
        groups = self.store.data["selected_ids"]
        group_key = groups[0] if groups else ""
        saved = self.store.data["preferences"].setdefault("fit", {}).setdefault(group_key, {})
        saved[self.region] = dict(template=settings.template, states=settings.states)
        record = self.sample_record(self.current).setdefault("regions", {})
        record[self.region] = dict(group=groups, template=settings.template, states=settings.states,
                                   high=settings.high, low=settings.low, shift=self.current.shift_ev,
                                   free=[s.center for s in settings.presets[FREE].states], seeds=settings.seeds)
        self.save_settings()

    def restore_fit(self, settings):
        sample = self.current
        record = self.store.data["last_params"].get(str(Path(sample.source).resolve()), {})
        ids = self.store.data["selected_ids"]
        group_key = ids[0] if ids else ""
        pref = self.store.data["preferences"].get("fit", {}).get(group_key, {}).get(self.region, {})
        preferred = pref.get("template")
        if preferred in settings.presets:
            labels = tuple(s.label for _,s in template_states(preferred, settings.presets))
            if preferred != FREE:
                labels = tuple(name for name in labels if name in pref.get("states", labels))
            settings = replace(settings, template=preferred, states=labels)
        draft = record.get("regions", {}).get(self.region, {})
        if draft.get("group") != self.store.data["selected_ids"] or draft.get("shift") != sample.shift_ev:
            return settings
        try:
            template = draft["template"]
            hi, lo = draft["high"], draft["low"]
            if template not in settings.presets or not settings.low <= lo < hi <= settings.high:
                return settings
            centers = draft["free"]
            if not centers or not all(settings.low <= c <= settings.high for c in centers):
                return settings
            states = tuple(State(f"Peak {i}", c, settings.high-settings.low) for i,c in enumerate(centers, 1))
            presets = {**settings.presets, FREE: replace(settings.presets[FREE], states=states)}
            terms = template_states(template, presets)
            chosen = tuple(s.label for _,s in terms if s.label in draft["states"])
            seeds = {}
            for p, s in terms:
                if s.label in draft["seeds"]:
                    c, w, h = draft["seeds"][s.label]
                    if s.bounds[0] <= c <= s.bounds[1] and .2 <= w <= 5 and np.isfinite(h) and h >= 0:
                        seeds[s.label] = (c, w, h)
            return FitSettings(template, hi, lo, chosen, presets, seeds)
        except (KeyError, TypeError, ValueError):
            return settings

    def add_free_peak(self):
        key = self.current, self.region
        settings = self.drafts[key]
        free = settings.presets[FREE]
        positions = sorted(float(handle.get_xdata()[0]) for handle in self.chart.handles.values())
        edges = [settings.low, *positions, settings.high]
        left, right = max(zip(edges, edges[1:]), key=lambda pair: pair[1] - pair[0])
        center = (left + right) / 2
        state = State(f"Peak {len(free.states)+1}", center, float(np.ptp(self.current.energy(self.region))))
        presets = {**settings.presets, FREE: replace(free, states=(*free.states, state))}
        self.drafts[key] = replace(settings, presets=presets, states=(*settings.states, state.label))
        self.remember_fit()
        self.refresh()

    def configure_fit(self):
        s, v, r = self.side, self.current, self.region
        key = (v, r)
        if key not in self.drafts:
            presets = dict(self.active_presets())
            template = r if r in presets else region_name(r)
            template = template if template in presets else FREE
            x = v.energy(r) if v and r else np.zeros(1)
            hi, lo = float(x[0]), float(x[-1])
            presets[FREE] = free_preset(x, v.spectra[r].raw if v and r else x)
            states = tuple(state.label for _, state in template_states(template, presets))
            settings = FitSettings(template, hi, lo, states, presets)
            if v and r and self.dataset.currentIndex() == 0:
                settings = self.restore_fit(settings)
            self.drafts[key] = self.baselines[key] = settings
        settings = self.drafts[key]
        for field in (s.template, s.states):
            field.setEnabled(bool(v and r))
        with self.updating():
            s.template.clear()
            s.template.addItems(settings.presets)
            s.template.setCurrentText(settings.template)
            self.populate_states(settings.states)
        self.update_feedback()

    def populate_states(self, chosen=None):
        s = self.side
        s.states.clear()
        template = s.template.currentText()
        presets = self.drafts[self.current, self.region].presets
        s.add_peak.setVisible(template == FREE and self.current is not None)
        if template in presets:
            for p, state in template_states(template, presets):
                item = check_item(s.states, f"{state.label}   ·   {state.center:.2f} eV",
                                  chosen is None or state.label in chosen)
                item.setData(USER_ROLE, state.label)
                a, b = state.bounds
                item.setToolTip(f"{p.region}   {a:.2f}–{b:.2f} eV   ΔE {p.split:.2f} eV   {p.ratio[0]}:{p.ratio[1]}")

    def change_template(self, template):
        with self.updating():
            self.populate_states()
        self.settings_changed()

    def settings_changed(self):
        s = self.side
        chosen = tuple(s.states.item(i).data(USER_ROLE) for i in range(s.states.count())
                       if s.states.item(i).checkState() == CHECKED)
        key = (self.current, self.region)
        settings = self.drafts[key]
        template = s.template.currentText()
        self.drafts[key] = replace(settings, template=template, states=chosen,
                                   seeds=settings.seeds if settings.template == template else {})
        self.remember_fit()
        self.update_feedback()
        self.draw_handles()

    def window(self):
        settings = self.drafts[self.current, self.region]
        return settings.high, settings.low

    def draw_handles(self):
        fit = self.current.fits.get(self.region) if self.current else None
        self.chart.edit_peaks(self.drafts[self.current, self.region], fit)

    def window_changed(self, window):
        key = (self.current, self.region)
        self.drafts[key] = replace(self.drafts[key], high=window[0], low=window[1])
        self.remember_fit()
        self.update_feedback()
        self.draw_handles()

    def peak_changed(self, name, seed):
        key = (self.current, self.region)
        settings = self.drafts[key]
        self.drafts[key] = replace(settings, seeds={**settings.seeds, name: seed})
        self.remember_fit()
        self.update_feedback()

    def validation_error(self):
        v, r = self.current, self.region
        if not v or not r:
            return "请先选择样品和谱区"
        settings = self.drafts[v, r]
        if not settings.template:
            return "请选择适用于该谱区的元素模板"
        hi, lo = self.window()
        if settings.high <= settings.low or hi <= lo:
            return "拟合窗高端须大于低端"
        x = v.energy(r)
        if hi > x[0] or lo < x[-1]:
            return f"拟合窗越界 · 谱区 {x[-1]:.4f}–{x[0]:.4f} eV"
        if not any(state.label in settings.states for state in settings.presets[settings.template].states):
            return "请至少勾选一个当前元素的化学态"
        if settings.presets[settings.template].o1s_overlap and (lo > 537 or hi < 540):
            return plain_text(SB_WARNING)
        return ""

    def update_feedback(self):
        s = self.side
        key = (self.current, self.region)
        settings = self.drafts[key]
        fit = self.current.fits.get(self.region) if self.current else None
        pending = settings != self.baselines[key]
        if fit:
            constraints = {(p.region,s.label):p for p,s in template_states(settings.template, settings.presets)
                           if s.label in settings.states}
            pending |= fit.template != settings.template or fit.constraints != constraints
        self.chart.pending.setText(PENDING if pending else "")
        self.chart.pending.setVisible(pending)
        error = self.validation_error()
        s.reason.setText(error)
        s.reason.setVisible(bool(error))
        s.run.setEnabled(not error)
        s.update_sizes()

    def run_fit(self):
        v, r = self.current, self.region
        if self.validation_error():
            return
        settings = self.drafts[v, r]
        try:
            if any(name in settings.seeds for name in settings.states):
                result = fit_with_handles(v, r, settings)
            else:
                result = fit_spectrum(v, r, self.window(), template=settings.template, states=settings.states,
                                      presets=settings.presets)
        except ValueError as exc:
            self.set_status(str(exc), "warning")
            return
        v.fits[r] = result
        self.drafts[v, r] = self.baselines[v, r] = replace(settings, seeds={})
        self.refresh()
        self.set_status(f"{v.name} · {r} 拟合完成")

    def check_sample(self, item):
        v = self.samples[self.side.include.row(item)]
        if item.text() != v.name:
            name = plain_text(item.text().strip())
            if not name or any(other is not v and other.name == name for other in self.samples):
                self.set_status("样品名需非空且唯一", "warning")
                with self.updating():
                    item.setText(v.name)
                return
            v.name = name
            with self.updating():
                item.setText(name)
                item.setToolTip(name + "\n" + item.toolTip().partition("\n")[2])
            self.refresh()
            return
        if item.checkState() == CHECKED:
            self.excluded.discard(v)
        else:
            self.excluded.add(v)
        if not self.chart.views.index():
            self.refresh()

    def set_reference(self):
        if self.current:
            self.references[self.dataset.currentIndex()] = self.current
            self.reload_samples(self.side.include.currentRow())

    def review_calibration(self):
        before = {v: v.shift_ev for v in self.samples}
        dialog = CalibrationDialog(self.samples, self, self.side.include.currentRow())
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for key in list(self.drafts):
                sample, _ = key
                if sample in before and before[sample] != sample.shift_ev:
                    del self.drafts[key], self.baselines[key]
            if self.dataset.currentIndex() == 0:
                self.remember_calibration(self.samples)
            self.refresh()
            self.set_status("系列荷电校准已复核")
        dialog.deleteLater()

    def included(self):
        return [v for v in self.samples if v not in self.excluded]

    def draw_series(self):
        offset = self.side.offset.value() / 100
        self.side.offset_label.setText(f"纵向偏移　{offset:.2f} × 强度跨度")
        self.chart.series(self.included(), self.region, self.colors, self.side.normalize.isChecked(), offset)

    def change_offset(self, value):
        self.side.offset_label.setText(f"纵向偏移　{value / 100:.2f} × 强度跨度")
        self.chart.update_offset(value / 100)
        if self.dataset.currentIndex() == 0:
            self.store.data["preferences"]["offset"] = value
            self.save_settings()

    def show_series_results(self):
        ref, r = self.reference, self.region
        included = self.included()
        peaks = {v: main_peak(v, r) for v in included if r in v.spectra}
        ref_peak = peaks.get(ref)
        ref_text = ref.name if ref else DASH
        if ref and ref_peak is None:
            if r in ref.spectra:
                ref_peak = main_peak(ref, r)
            else:
                ref_text += "（缺少此谱区）"
        summary = f"对照样 {ref_text}　·　已勾选 {len(included)} 个，{len(peaks)} 个含此谱区"
        rows = [(v.name, f"{v.status} {v.shift_ev:+.3f} eV",
                 f"{peak:.3f}", f"{peak - ref_peak:+.3f}" if ref_peak is not None else DASH)
                for v, peak in peaks.items()]
        self.chart.results.display(False, summary, rows)

    def show_fit_results(self):
        v, r = self.current, self.region
        fit = v.fits.get(r) if v else None
        spec = v.spectra.get(r) if v else None
        rows = []
        if fit:
            fractions = fit.fractions()
            for p in fit.peaks:
                rows.append((r if p.region == FREE else p.region, p.state, f"{p.center:.3f}",
                             f"{p.partner_be:.3f}" if p.partner_be is not None else DASH,
                             f"{p.fwhm:.3f}", f"{p.total:.2f}", f"{fractions.get(p.state, 0):.2f}"))
            note = "；".join(fit.warnings) or "体检通过"
            summary = f"本次拟合　·　R2 {r_squared(fit.raw, fit.envelope)}　·　{note}"
        elif spec and "Envelope" in spec.av:
            summary = f"Avantage 导入包络　·　R2 {r_squared(spec.raw, spec.av['Envelope'])}　·　无约束参数供体检"
            rows = [(DASH, name, DASH, DASH, DASH, DASH, DASH) for name in spec.av
                    if name not in ("Background", "Envelope")]
        else:
            summary = "待拟合　·　R2 —"
        self.chart.results.display(True, plain_text(summary), rows)

    def update_recent_menu(self):
        self.recent_menu.clear()
        for path in self.store.data["recent"]:
            if isinstance(path, str):
                self.recent_menu.addAction(path, lambda checked=False, p=path: self.import_files([p]))
        self.recent_btn.setVisible(bool(self.recent_menu.actions()))

    def choose_import(self):
        recent = self.store.data["recent"]
        folder = str(Path(recent[0]).parent) if recent and isinstance(recent[0], str) else ""
        paths, _ = QFileDialog.getOpenFileNames(self, "批量导入样品", folder, "XPS 数据 (*.xls *.xlsx *.csv *.txt)")
        if paths:
            self.import_files(paths)

    def import_files(self, paths):
        successes, errors, batch = [], [], []
        dest = self.collections[0]
        start = len(dest)
        names = {v.name for v in dest}
        for path in paths:
            try:
                v = read_sample(path)
                v.name = plain_text(v.name)
                original, n = v.name, 1
                while v.name in names:
                    n += 1
                    v.name = f"{original} ({n})"
                names.add(v.name)
                batch.append(v)
                successes.append(Path(path).name)
            except Exception as exc:
                errors.append(f"{Path(path).name} · {exc}")
        if successes:
            params = self.store.data["last_params"]
            for sample in batch:
                record = params.get(str(Path(sample.source).resolve()), {}).get("calibration", {})
                status, shift = record.get("status"), record.get("shift")
                if status in ("手工平移", "平台已校", AUTO) and isinstance(shift, (int, float)) and np.isfinite(shift):
                    sample.status, sample.shift_ev = status, shift
            dialog = CalibrationDialog(batch, self, importing=True,
                                       prefer_platform=self.store.data["preferences"].get("platform", False))
            accepted = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            if not accepted:
                self.set_status("已取消本次导入")
                return
            self.store.data["preferences"]["platform"] = dialog.platform_choice
            dest.extend(batch)
            with self.updating():
                self.dataset.setCurrentIndex(0)
            self.library_btn.show()
            self.demo_btn.show()
            self.restore_display()
            recent = [str(Path(v.source).resolve()) for v in batch]
            self.store.data["recent"] = list(dict.fromkeys(recent + self.store.data["recent"]))[:20]
            self.update_recent_menu()
            self.remember_calibration(batch)
            self.references.setdefault(0, dest[0])
            self.reload_samples(start)
        summary = f"导入成功 {len(successes)} 个，失败 {len(errors)} 个"
        if not successes:
            summary += f"；仍停留在原系列（{self.dataset.currentText()}）"
        self.set_status(summary, "warning" if errors else "normal")
        if errors:
            report = QMessageBox(QMessageBox.Icon.Warning, "样品导入结果", summary, parent=self)
            report.setTextFormat(Qt.TextFormat.PlainText)
            report.setInformativeText("\n".join(errors[:3]))
            report.setDetailedText("\n".join(["成功", *successes, "失败", *errors]))
            report.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
            report.open()

    def dragEnterEvent(self, event):
        if any(Path(u.toLocalFile()).suffix.lower() in (".xls", ".xlsx", ".csv", ".txt")
               for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        self.import_files([u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()])
        event.acceptProposedAction()

    def copy_tsv(self):
        try:
            if self.chart.views.index():
                text = origin_tsv([self.current] if self.current else [], self.region, "fit")
            else:
                text = origin_tsv(self.included(), self.region, "series",
                                  self.side.normalize.isChecked(), self.side.offset.value() / 100)
            QApplication.clipboard().setText(text)
            self.set_status("当前视图数据已复制，可粘贴至 Origin")
        except ValueError as exc:
            self.set_status(str(exc), "warning")

    def choose_image(self, ext, dpi):
        visible = self.current if self.chart.views.index() else any(self.region in v.spectra for v in self.included())
        if not visible:
            self.set_status("当前视图无可导出的曲线", "warning")
            return
        self.choose_file(ext, lambda path: self.chart.save(path, dpi))

    def choose_excel(self):
        if not self.samples:
            self.set_status("请先导入样品或选择示例系列", "warning")
            return
        self.choose_file("xlsx", lambda path: export_excel(path, self.samples, self.reference))

    def choose_file(self, ext, save):
        filename, _ = QFileDialog.getSaveFileName(self, "导出结果", str((self.last_folder or Path(".")) / f"AprXPS.{ext}"),
                                                   f"{ext.upper()} (*.{ext})")
        if filename:
            path = Path(filename)
            if not path.suffix:
                path = path.with_suffix("." + ext)
            try:
                save(path)
                self.last_folder = path.resolve().parent
                self.open_folder.setEnabled(True)
                self.set_status(f"已保存 · {path.name}")
            except (OSError, ValueError) as exc:
                self.set_status(f"导出失败 · {exc}", "warning")

    def open_last_folder(self):
        if self.last_folder and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.last_folder))):
            self.set_status("无法打开结果文件夹", "warning")


if __name__ == "__main__":
    qt = application()
    window = App()
    window.show()
    sys.exit(qt.exec())
