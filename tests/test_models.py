"""DataclassListModel roles and FilterModel filtering."""

import pytest

pytest.importorskip("PySide6.QtCore")

from PySide6.QtCore import Qt  # noqa: E402

from kpod.backend import Artist  # noqa: E402
from kpod.ui.models import DataclassListModel, FilterModel  # noqa: E402

ARTISTS = [Artist("1", "Björk", 9), Artist("2", "Beck", 14), Artist("3", "Bjørn Torske", 5)]


@pytest.fixture
def model(qapp):
    m = DataclassListModel(Artist)
    m.set_items(ARTISTS)
    return m


def test_roles(model):
    names = {bytes(v).decode(): k for k, v in model.roleNames().items()}
    assert set(names) == {"itemId", "name", "album_count"}  # "id" is reserved in QML
    index = model.index(1, 0)
    assert model.data(index, names["itemId"]) == "2"
    assert model.data(index, names["name"]) == "Beck"
    assert model.data(index, Qt.DisplayRole) is None
    assert model.data(model.index(9, 0), names["name"]) is None


def test_count_and_append(model):
    counts = []
    model.countChanged.connect(lambda: counts.append(model.count))
    model.append_items([Artist("4", "Bonobo", 7)])
    model.append_items([])
    assert counts == [4] and model.rowCount() == 4
    assert model.search_key(3) == "bonobo"


def test_filter(model):
    f = FilterModel()
    f.setSourceModel(model)
    f.filterText = "bjo"
    assert [a.name for a in f.items()] == ["Björk"]  # ø is not o
    f.filterText = "b"
    assert f.rowCount() == 3
    f.filterText = "  "
    assert f.items() == ARTISTS


def test_filter_follows_source_changes(model):
    f = FilterModel()
    f.setSourceModel(model)
    f.filterText = "bonobo"
    assert f.rowCount() == 0
    model.append_items([Artist("4", "Bonobo", 7)])
    assert [a.id for a in f.items()] == ["4"]


def test_filter_rows_map_to_source(model):
    f = FilterModel()
    f.setSourceModel(model)
    f.filterText = "torske"
    assert (f.sourceRow(0), f.itemId(0)) == (2, "3")
    assert (f.sourceRow(5), f.itemId(5)) == (-1, "")
