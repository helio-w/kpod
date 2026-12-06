"""What a sync will do: the songs the settings select, compared with the device's manifest.

Read-only: computing a plan never writes to the device (used for the confirmation).
"""

from dataclasses import dataclass, field

from ..devices import Device, DeviceSettings
from ..pins import Pin
from ..subsonic import NotFound, Song, SubsonicClient
from .formats import fingerprint
from .ipod import has_database, read_state
from .manifest import Manifest


@dataclass
class Plan:
    playlists: dict[str, list[str]]  # {unique name: [song ids]}
    add: list[Song]  # new songs, or songs whose format changed (converted again)
    remove: list[str]  # ids of songs in the manifest that are no longer selected
    stray: int = 0  # iPod tracks Kpod didn't put there (removed: Kpod owns the device)
    repair: bool = False  # the iPod's database is not signed and must be written again
    covers: list[Song] = field(default_factory=list)  # songs on the iPod still without a cover

    @property
    def empty(self) -> bool:
        return not (self.add or self.remove or self.stray or self.repair or self.covers)


def expand(items: list[Pin], client: SubsonicClient,
           library: str | None = None) -> tuple[list[Song], dict[str, list[str]]]:
    """Songs of the selection (deduplicated, in order), and {playlist name: [song ids]}.

    With a library ("" = all libraries), all its songs; picked playlists are still
    written as playlists, other picks are already included. A picked playlist deleted on the
    server is skipped: its songs are no longer selected.
    """
    songs: dict[str, Song] = {}
    playlists: dict[str, list[str]] = {}
    if library is not None:
        for page in client.songs(library or None):
            for song in page:
                songs.setdefault(song.id, song)
        items = [i for i in items if i.kind == "playlist"]
    for item in items:
        if item.kind == "playlist":
            try:
                found = client.playlist_songs(item.id)
            except NotFound:
                continue
            playlists[_unique(item.name, playlists)] = [s.id for s in found]
        elif item.kind == "album":
            found = client.album_songs(item.id)
        else:
            found = [s for album in client.artist_albums(item.id) for s in client.album_songs(album.id)]
        for song in found:
            songs.setdefault(song.id, song)
    return list(songs.values()), playlists


def _unique(name: str, taken: dict) -> str:
    """Two server playlists may share a name: "Mix", "Mix (2)"..."""
    candidate, n = name, 1
    while candidate in taken:
        n += 1
        candidate = f"{name} ({n})"
    return candidate


def make_plan(device: Device, client: SubsonicClient, settings: DeviceSettings) -> Plan:
    """What a sync would do (blocking: queries the server, reads the device)."""
    songs, playlists = expand(settings.items, client, settings.library)
    known = Manifest.load(device.mount).songs
    wanted = {s.id for s in songs}
    add = [s for s in songs
           if known.get(s.id, {}).get("format") != fingerprint(s, settings.format, device.kind)]
    plan = Plan(playlists, add, [song_id for song_id in known if song_id not in wanted])
    if device.kind == "ipod" and has_database(device):
        state = read_state(device)
        owned = {entry["path"] for entry in known.values()}
        adding = {s.id for s in add}
        plan.stray = len(state.paths - owned)
        plan.repair = state.needs_signature
        plan.covers = [s for s in songs
                       if s.cover_art and s.id in known and s.id not in adding
                       and not known[s.id].get("no_cover")
                       and known[s.id]["path"] in state.without_artwork]
    return plan
