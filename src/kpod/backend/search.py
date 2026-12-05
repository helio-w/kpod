"""Local, accent- and case-insensitive text matching for loaded items."""

import unicodedata

from .subsonic import Album, Artist, Playlist, Song

SEARCH_FIELDS: dict[type, tuple[str, ...]] = {
    Artist: ("name",),
    Album: ("name", "artist"),
    Song: ("title", "artist", "album", "suffix"),
    Playlist: ("name", "owner"),
}


def normalize(text: str) -> str:
    """Casefold, strip diacritics and punctuation: "Beyoncé's B'Day" -> "beyonces bday"."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(
        c for c in decomposed
        if not unicodedata.combining(c) and not unicodedata.category(c).startswith("P")
    ).casefold()


def search_key(item) -> str:
    """Normalized text an item is matched against."""
    return normalize(" ".join(str(getattr(item, f)) for f in SEARCH_FIELDS.get(type(item), ())))


def query_terms(query: str) -> list[str]:
    return normalize(query).split()


def matches(key: str, terms: list[str]) -> bool:
    """True if every term appears in the key (empty query matches all)."""
    return all(term in key for term in terms)
