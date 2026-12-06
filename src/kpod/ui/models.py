"""Generic Qt list model exposing dataclass fields as roles, and its filter."""

from dataclasses import fields

from PySide6.QtCore import (
    Property, QAbstractListModel, QByteArray, QModelIndex, QSortFilterProxyModel, Qt, Signal, Slot,
)

from kpod.backend import matches, query_terms, search_key


class DataclassListModel(QAbstractListModel):
    countChanged = Signal()

    def __init__(self, item_type: type, parent=None):
        super().__init__(parent)
        self._fields = [f.name for f in fields(item_type)]
        self._items: list = []
        self._keys: list[str] = []  # precomputed search_key per item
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

    def search_key(self, row: int) -> str:
        return self._keys[row]

    def items(self) -> list:
        return list(self._items)

    def find(self, item_id: str):
        """The item with this id, or None."""
        return next((i for i in self._items if i.id == item_id), None)

    def set_items(self, items: list) -> None:
        self.beginResetModel()
        self._items = list(items)
        self._keys = [search_key(i) for i in self._items]
        self.endResetModel()

    def append_items(self, items: list) -> None:
        if not items:
            return
        start = len(self._items)
        self.beginInsertRows(QModelIndex(), start, start + len(items) - 1)
        self._items.extend(items)
        self._keys.extend(search_key(i) for i in items)
        self.endInsertRows()


class FilterModel(QSortFilterProxyModel):
    """Filters a DataclassListModel with a local text query (see backend.search)."""

    filterTextChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._text = ""
        self._terms: list[str] = []

    @Property(str, notify=filterTextChanged)
    def filterText(self):
        return self._text

    @filterText.setter
    def filterText(self, text):
        if text == self._text:
            return
        self.beginFilterChange()
        self._text = text
        self._terms = query_terms(text)
        self.endFilterChange(QSortFilterProxyModel.Direction.Rows)
        self.filterTextChanged.emit()

    def filterAcceptsRow(self, row, parent):
        if not self._terms:
            return True
        return matches(self.sourceModel().search_key(row), self._terms)

    @Slot(int, result=int)
    def sourceRow(self, row):
        """Row of the source model shown at `row` (e.g. a song's position in its playlist)."""
        return self.mapToSource(self.index(row, 0)).row()

    @Slot(int, result=str)
    def itemId(self, row):
        """Id of the item shown at `row` ("" if out of range)."""
        source = self.sourceRow(row)
        return self.sourceModel()._items[source].id if source >= 0 else ""

    def items(self) -> list:
        """Source items currently accepted, in view order."""
        source = self.sourceModel()
        return [source._items[self.mapToSource(self.index(row, 0)).row()]
                for row in range(self.rowCount())]
