"""Generic Qt list model exposing dataclass fields as roles."""

from dataclasses import fields

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, Qt, Property, Signal


class DataclassListModel(QAbstractListModel):
    countChanged = Signal()

    def __init__(self, item_type: type, parent=None):
        super().__init__(parent)
        self._fields = [f.name for f in fields(item_type)]
        self._items: list = []
        self.rowsInserted.connect(self.countChanged)
        self.rowsRemoved.connect(self.countChanged)
        self.modelReset.connect(self.countChanged)

    def roleNames(self):
        # "id" is reserved in QML, expose it as "itemId".
        names = ["itemId" if n == "id" else n for n in self._fields]
        return {Qt.UserRole + i: QByteArray(n.encode()) for i, n in enumerate(names)}

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self._items)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._items):
            return None
        i = role - Qt.UserRole
        if 0 <= i < len(self._fields):
            return getattr(self._items[index.row()], self._fields[i])
        return None

    @Property(int, notify=countChanged)
    def count(self):
        return len(self._items)

    def set_items(self, items: list) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def append_items(self, items: list) -> None:
        if not items:
            return
        start = len(self._items)
        self.beginInsertRows(QModelIndex(), start, start + len(items) - 1)
        self._items.extend(items)
        self.endInsertRows()
