"""Edit a staged copy of the user's element groups and region constraints."""
from copy import deepcopy
from uuid import uuid4

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog,
                               QTableWidget, QTableWidgetItem, QVBoxLayout)

from ui_panels import button, label
from xps_core.user_store import catalog


class LibraryDialog(QDialog):
    def __init__(self, groups, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle("元素组与谱区模板")
        self.resize(960, 440)
        self.groups = deepcopy(groups)
        self.index = -1
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        bar.addWidget(label("当前元素组"))
        self.group = QComboBox()
        bar.addWidget(self.group, 1)
        for text, action in (("新建组", self.new_group), ("重命名", self.rename_group), ("删除组", self.delete_group)):
            control = button(text)
            bar.addWidget(control)
            control.clicked.connect(action)
        self.group.addItems([g["name"] for g in self.groups])
        self.table = QTableWidget(0, 8)
        self.table.setHorizontalHeaderLabels(["谱区", "态名", "中心 eV", "搜索半宽 eV", "劈裂 eV",
                                              "主:伴面积", "氧化态", "关联谱区"])
        self.table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(self.table)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        add = button("新增化学态")
        remove = button("删除所选行")
        actions.addWidget(add)
        actions.addWidget(remove)
        add.clicked.connect(self.add_state)
        remove.clicked.connect(self.remove_states)
        self.error = label("", "warning")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        idx = next((i for i,g in enumerate(self.groups) if g["id"] in selected), 0)
        self.group.setCurrentIndex(idx)
        self.switch(self.group.currentIndex())
        self.group.currentIndexChanged.connect(self.switch)

    def stash(self):
        if self.index >= 0:
            self.groups[self.index]["rows"] = [
                [self.table.item(i,j).checkState() == Qt.CheckState.Checked if j == 6
                 else self.table.item(i,j).text().strip() for j in range(8)]
                for i in range(self.table.rowCount())]

    def switch(self, index):
        self.stash()
        self.index = index
        self.table.setRowCount(0)
        if index >= 0:
            for row in self.groups[index]["rows"]:
                self.insert(row)

    def insert(self, values):
        i = self.table.rowCount()
        self.table.insertRow(i)
        for j, value in enumerate(values):
            item = QTableWidgetItem("" if j == 6 else str(value))
            if j == 6:
                item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
                item.setCheckState(Qt.CheckState.Checked if value else Qt.CheckState.Unchecked)
            self.table.setItem(i,j,item)

    def group_name(self, initial=""):
        name, ok = QInputDialog.getText(self, "元素组", "组名", text=initial)
        name = name.strip()
        if ok and name and (name == initial or name not in [g["name"] for g in self.groups]):
            return name
        if ok:
            self.error.setText("组名须非空且唯一")
        return ""

    def new_group(self):
        name = self.group_name()
        if name:
            self.groups.append(dict(id=uuid4().hex, name=name, rows=[]))
            self.group.addItem(name)
            self.group.setCurrentIndex(len(self.groups)-1)

    def rename_group(self):
        if self.index >= 0:
            name = self.group_name(self.group.currentText())
            if name:
                self.groups[self.index]["name"] = name
                self.group.setItemText(self.index, name)

    def delete_group(self):
        if self.index >= 0:
            i, self.index = self.index, -1
            self.groups.pop(i)
            self.group.removeItem(i)

    def add_state(self):
        if self.index < 0:
            self.new_group()
        if self.index >= 0:
            self.insert(["", "", "0", "0.65", "0", "1:0", False, ""])
            self.table.setCurrentCell(self.table.rowCount()-1, 0)
            self.table.editItem(self.table.currentItem())

    def remove_states(self):
        for i in sorted({idx.row() for idx in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(i)

    def accept(self):
        self.stash()
        for i, g in enumerate(self.groups):
            try:
                catalog(g["rows"])
            except (TypeError, ValueError) as exc:
                self.group.setCurrentIndex(i)
                self.error.setText(f"{g['name']} · {exc}")
                return
        super().accept()
