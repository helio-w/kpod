import QtQuick
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

ListPage {
    id: page
    selectionHint: qsTr("Select a playlist")
    selectionIcon: "view-media-playlist"
    title: qsTr("Playlists")
    model: backend.playlists
    emptyText: qsTr("No playlists")

    delegate: KD.SubtitleDelegate {
        required property string itemId
        required property string name
        required property string owner
        required property int song_count
        required property int duration

        width: ListView.view.width
        highlighted: page.selectedId === itemId
        text: name
        subtitle: qsTr("%n song(s)", "", song_count) + " · "
                  + applicationWindow().formatDuration(duration) + " · " + owner
        icon.name: "view-media-playlist"
        onClicked: {
            backend.loadPlaylistSongs(itemId)
            page.selectedId = itemId
            applicationWindow().showDetail(page, songsComponent, { title: name })
        }
    }

    Component {
        id: songsComponent
        SongsPage { model: backend.detailSongs }
    }
}
