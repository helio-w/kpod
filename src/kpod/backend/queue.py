"""Play queue: an ordered list of items and the current position."""

from typing import Generic, TypeVar

T = TypeVar("T")


class PlayQueue(Generic[T]):
    def __init__(self):
        self.items: list[T] = []
        self.index = -1

    def set(self, items: list[T], start: int = 0) -> T | None:
        self.items = list(items)
        self.index = start if 0 <= start < len(self.items) else (0 if self.items else -1)
        return self.current

    def clear(self) -> None:
        self.items, self.index = [], -1

    @property
    def current(self) -> T | None:
        return self.items[self.index] if 0 <= self.index < len(self.items) else None

    @property
    def has_next(self) -> bool:
        return self.index + 1 < len(self.items)

    @property
    def has_previous(self) -> bool:
        return self.index > 0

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
