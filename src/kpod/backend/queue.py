"""Play queue: an ordered list of items, the current position, and shuffle."""

import random
from typing import Generic, TypeVar

T = TypeVar("T")


class PlayQueue(Generic[T]):
    """Items in play order. With shuffle, the items after the current one are shuffled;
    turning it off restores the original order, still on the current item."""

    def __init__(self, rng: random.Random | None = None):
        self._original: list[T] = []
        self._order: list[int] = []  # play order, as positions in _original
        self.index = -1
        self._shuffle = False
        self._rng = rng or random.Random()

    @property
    def items(self) -> list[T]:
        return [self._original[i] for i in self._order]

    def set(self, items: list[T], start: int | None = 0) -> T | None:
        """Replace the queue; play from `start` (with shuffle, it plays first, the rest shuffled).
        `start=None`: from any item (a random one with shuffle, else the first)."""
        self._original = list(items)
        self._order = list(range(len(self._original)))
        if start is None:
            start = self._rng.randrange(len(items)) if self._shuffle and items else 0
        self.index = start if 0 <= start < len(self._original) else (0 if self._original else -1)
        if self._shuffle and self.index >= 0:
            rest = [i for i in self._order if i != self.index]
            self._rng.shuffle(rest)
            self._order, self.index = [self.index, *rest], 0
        return self.current

    def clear(self) -> None:
        self._original, self._order, self.index = [], [], -1

    @property
    def shuffle(self) -> bool:
        return self._shuffle

    @shuffle.setter
    def shuffle(self, on: bool) -> None:
        if on == self._shuffle:
            return
        self._shuffle = on
        if on:
            rest = self._order[self.index + 1:]
            self._rng.shuffle(rest)
            self._order[self.index + 1:] = rest
        else:
            if self.index >= 0:
                self.index = self._order[self.index]
            self._order = list(range(len(self._original)))

    @property
    def current(self) -> T | None:
        return self._original[self._order[self.index]] if 0 <= self.index < len(self._order) else None

    @property
    def has_next(self) -> bool:
        return self.index + 1 < len(self._order)

    @property
    def has_previous(self) -> bool:
        return self.index > 0

    def jump(self, index: int) -> T | None:
        """Make the item at `index` (in play order) current."""
        if not 0 <= index < len(self._order):
            return None
        self.index = index
        return self.current

    def next(self) -> T | None:
        if not self.has_next:
            return None
        self.index += 1
        return self.current

    def previous(self) -> T | None:
        if not self.has_previous:
            return None
        self.index -= 1
        return self.current
