"""PlayQueue navigation."""

from kpod.backend import PlayQueue


def test_navigation():
    q = PlayQueue()
    assert q.current is None and not q.has_next and not q.has_previous
    assert q.set(["a", "b", "c"], 1) == "b"
    assert q.has_previous and q.has_next
    assert q.next() == "c" and q.next() is None and q.current == "c"
    assert q.previous() == "b" and q.previous() == "a" and q.previous() is None
    q.clear()
    assert q.current is None and q.items == []


def test_set_out_of_range_starts_at_first():
    q = PlayQueue()
    assert q.set(["a", "b"], 7) == "a"
    assert q.set([], 0) is None and q.index == -1


def test_set_copies_the_list():
    items = ["a"]
    q = PlayQueue()
    q.set(items)
    items.append("b")
    assert q.items == ["a"]
