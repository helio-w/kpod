"""PlayQueue navigation."""

import random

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


def test_jump():
    q = PlayQueue()
    q.set(["a", "b", "c"])
    assert q.jump(2) == "c" and not q.has_next
    assert q.jump(5) is None and q.current == "c"


def test_shuffle_keeps_current_and_played():
    q = PlayQueue(random.Random(1))
    items = [str(i) for i in range(20)]
    q.set(items, 0)
    q.next(), q.next()  # "0" and "1" played, "2" current
    q.shuffle = True
    assert q.items[:3] == ["0", "1", "2"] and q.current == "2"
    assert sorted(q.items) == sorted(items) and q.items != items
    q.next()
    now = q.current
    q.shuffle = False  # original order, still on the same item
    assert q.items == items and q.current == now and q.index == items.index(now)


def test_set_with_shuffle_starts_with_the_picked_item():
    q = PlayQueue(random.Random(2))
    q.shuffle = True
    items = [str(i) for i in range(20)]
    assert q.set(items, 7) == "7"
    assert q.index == 0 and q.items[0] == "7" and sorted(q.items) == sorted(items)
    q.shuffle = False
    assert q.items == items and q.current == "7"


def test_shuffle_with_duplicates():
    q = PlayQueue(random.Random(3))
    q.set(["a", "b", "a", "c"], 2)  # the second "a"
    q.shuffle = True
    q.shuffle = False
    assert q.index == 2


def test_shuffle_empty():
    q = PlayQueue()
    q.shuffle = True
    q.shuffle = False
    assert q.current is None and q.items == []


def test_set_from_any_item():
    q = PlayQueue(random.Random(4))
    assert q.set(["a", "b", "c"], None) == "a"
    q.shuffle = True
    q.set([str(i) for i in range(20)], None)
    assert q.index == 0 and q.current != "0"  # a random one, seed 4
