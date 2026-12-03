"""Sidebar controls and the shared results surface."""
from PySide6.QtCore import QRect, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox,
    QFrame, QHBoxLayout, QHeaderView, QLabel,
    QListWidget, QPushButton, QSizePolicy, QSlider, QStackedWidget,
    QStyle, QStyledItemDelegate, QStyleOptionViewItem, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from ui_theme import icon, plain_text


def label(text, role="section"):
    widget = QLabel(text)
    widget.setProperty("role", role)
    widget.setWordWrap(False)
    return widget


def button(text, role="", image=None):
    widget = QPushButton(text)
    widget.setProperty("role", role)
    widget.setMinimumHeight(34)
    if image:
        widget.setIcon(icon(image))
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    return widget


def card():
    frame = QFrame()
    frame.setProperty("role", "card")
    return frame


class Summary(QLabel):
    """Keep the header on one line while exposing the full text on hover."""
    def __init__(self):
        super().__init__()
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setProperty("role", "muted")

    def setText(self, text):
        super().setText(text)
        self.setToolTip(text)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
        painter.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter, text)


SERIES_HEADERS = ["样品", "荷电校正", "主峰 BE (eV)", "ΔBE (eV)"]
FIT_HEADERS = ["谱区", "化学态", "主峰 (eV)", "伴峰 (eV)", "FWHM (eV)", "完整面积", "面积占比 (%)"]


class Results(QFrame):
    def __init__(self):
        super().__init__()
        self.setProperty("role", "card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 10, 14, 12)
        header = QHBoxLayout()
        self.title = label("主峰位移")
        self.summary = Summary()
        header.addWidget(self.title)
        header.addWidget(self.summary, 1)
        layout.addLayout(header)
        self.table = QTableWidget()
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setDefaultAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.table)

    def display(self, fit_mode, summary, rows):
        headers = FIT_HEADERS if fit_mode else SERIES_HEADERS
        self.title.setText("分峰参数" if fit_mode else "主峰位移")
        self.summary.setText(summary)
        w = self.table
        w.setColumnCount(len(headers))
        w.setHorizontalHeaderLabels(headers)
        for j in range(len(headers)):
            w.horizontalHeaderItem(j).setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        w.setRowCount(len(rows))
        for i, row in enumerate(rows):
            for j, value in enumerate(row):
                value = plain_text(value)
                item = QTableWidgetItem(value)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                item.setToolTip(value)
                w.setItem(i, j, item)


class SampleDelegate(QStyledItemDelegate):
    """Use Qt's styled check indicator, with a persistent curve key and reference badge."""
    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        reference, color = index.data(Qt.ItemDataRole.UserRole)
        name = opt.text
        style = opt.widget.style()
        rect = style.subElementRect(QStyle.SubElement.SE_ItemViewItemText, opt, opt.widget)
        opt.text = ""
        style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        painter.drawEllipse(rect.left() + 4, rect.center().y() - 3, 7, 7)
        left = rect.left() + 17
        right = rect.right() - 6
        if reference:
            badge = QRect(right - 47, rect.center().y() - 10, 47, 21)
            painter.setBrush(QColor("#F1DFB6"))
            painter.drawRoundedRect(badge, 5, 5)
            painter.setPen(QColor("#78541D"))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, "对照样")
            right = badge.left() - 7
        text_rect = QRect(left, rect.top(), max(0, right - left), rect.height())
        painter.setPen(QColor("#3D3529" if not opt.features & QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator or opt.checkState == Qt.CheckState.Checked else "#847C70"))
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter,
                         opt.fontMetrics.elidedText(name, Qt.TextElideMode.ElideRight, text_rect.width()))
        painter.restore()


class Sidebar(QWidget):
    def __init__(self):
        super().__init__()
        self.setMinimumWidth(310)
        self.setMaximumWidth(420)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        samples = card()
        self.samples_card = samples
        layout.addWidget(samples)
        col = QVBoxLayout(samples)
        col.setContentsMargins(12, 10, 12, 10)
        col.setSpacing(6)
        heading = QHBoxLayout()
        heading.addWidget(label("样品"), 1)
        self.reference = button("设为对照样", "quiet")
        heading.addWidget(self.reference)
        col.addLayout(heading)
        self.include = QListWidget()
        self.include.setMinimumHeight(38)
        self.include.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.include.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.include.setEditTriggers(QAbstractItemView.EditTrigger.DoubleClicked |
                                     QAbstractItemView.EditTrigger.EditKeyPressed)
        self.include.setUniformItemSizes(True)
        self.include.setItemDelegate(SampleDelegate(self.include))
        col.addWidget(self.include, 1)
        self.stack = QStackedWidget()
        self.spacer = QWidget()
        layout.addWidget(self.stack)
        layout.addWidget(self.spacer, 1)
        self._build_series()
        self._build_fit()
        layout.addWidget(self.fit_action)

    def _build_series(self):
        page = card()
        col = QVBoxLayout(page)
        col.setContentsMargins(12, 12, 12, 14)
        self.normalize = QCheckBox("强度归一化至 0–1")
        self.normalize.setChecked(True)
        self.offset_label = label("", "muted")
        self.offset = QSlider(Qt.Orientation.Horizontal)
        self.offset.setRange(0, 200)
        self.offset.setValue(65)
        self.offset.setAccessibleName("纵向偏移")
        for w in (self.normalize, self.offset_label, self.offset):
            col.addWidget(w)
        self.stack.addWidget(page)

    def _build_fit(self):
        page = card()
        col = QVBoxLayout(page)
        col.setContentsMargins(12, 10, 12, 12)
        col.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(label("元素模板"))
        self.template = QComboBox()
        top.addWidget(self.template, 1)
        col.addLayout(top)
        heading = QHBoxLayout()
        heading.addWidget(label("化学态", "muted"), 1)
        self.add_peak = button("添加自由峰", "quiet")
        heading.addWidget(self.add_peak)
        col.addLayout(heading)
        self.states = QListWidget()
        self.states.setUniformItemSizes(True)
        col.addWidget(self.states)
        self.stack.addWidget(page)
        self.fit_action = card()
        col = QVBoxLayout(self.fit_action)
        col.setContentsMargins(12, 10, 12, 12)
        hint = label("拖动虚线调整拟合范围，拖动峰顶圆点调整初值。", "muted")
        hint.setWordWrap(True)
        col.addWidget(hint)
        self.reason = label("", "warning")
        self.reason.setWordWrap(True)
        self.run = button("自动拟合", "primary")
        self.run.setObjectName("fitButton")
        self.run.setFixedHeight(44)
        for w in (self.reason, self.run):
            col.addWidget(w)

    def update_sizes(self):
        self.fit_height()
        rows_height = max(38, min(8, self.include.count()) * 34 + 2)
        self.include.setMaximumHeight(rows_height)
        self.samples_card.setMaximumHeight(rows_height + 62)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.update_sizes()

    def set_mode(self, index):
        self.fit_action.setVisible(bool(index))
        self.stack.setCurrentIndex(index)
        # QStackedWidget otherwise reserves the inactive fit form's height.
        for i in range(self.stack.count()):
            policy = QSizePolicy.Policy.Preferred if i == index else QSizePolicy.Policy.Ignored
            self.stack.widget(i).setSizePolicy(QSizePolicy.Policy.Preferred, policy)
        self.update_sizes()

    def fit_height(self):
        visible_rows = 3 if self.height() < 600 else 4
        self.states.setFixedHeight(34 * min(visible_rows, max(1, self.states.count())) + 2)
        self.stack.setFixedHeight(self.stack.currentWidget().sizeHint().height())
