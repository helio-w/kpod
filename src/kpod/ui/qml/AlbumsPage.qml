import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

ListPage {
    id: page
    selectionHint: qsTr("Select an album")
    selectionIcon: "view-media-album-cover"
    emptyText: qsTr("No albums")

    delegate: ListItem {
        id: albumDelegate
        required property string itemId
        required property string name
        required property string artist
        required property int year
        required property int song_count
        required property string cover_art

        highlighted: page.selectedId === itemId
        pinKind: "album"
        pinId: itemId
        pinName: name
        pinCover: cover_art
        liked: backend.likedKeys[`album:${itemId}`] ?? false
        contentItem: RowLayout {
            spacing: Kirigami.Units.largeSpacing
            Cover { coverId: cover_art }
            KD.TitleSubtitle {
                Layout.fillWidth: true
                selected: albumDelegate.selected
                title: name
                subtitle: [artist, year > 0 ? year : "", qsTr("%n song(s)", "", song_count)]
                          .filter(x => x).join(" · ")
            }
            LikedIcon {
                visible: albumDelegate.liked
                selected: albumDelegate.selected
            }
        }
        onClicked: {
            backend.loadAlbumSongs(itemId)
            page.selectedId = itemId
            applicationWindow().showDetail(page, songsComponent, { title: name, pinKind: "album", pinId: itemId, pinCover: cover_art })
        }
    }

    Component {
        id: songsComponent
        SongsPage { model: backend.detailSongs }
    }
}
