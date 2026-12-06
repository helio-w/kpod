import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

ListPage {
    id: page
    selectionHint: qsTr("Select an artist")
    selectionIcon: "view-media-artist"
    title: qsTr("Artists (%1)").arg(backend.artists.count)
    model: backend.artists
    emptyText: qsTr("No artists")

    delegate: ListItem {
        required property string itemId
        required property string name
        required property int album_count

        highlighted: page.selectedId === itemId
        pinKind: "artist"
        pinId: itemId
        pinName: name
        liked: backend.likedKeys[`artist:${itemId}`] ?? false
        text: name
        subtitle: qsTr("%n album(s)", "", album_count)
        icon.name: "view-media-artist"
        onClicked: {
            backend.loadArtistAlbums(itemId)
            page.selectedId = itemId
            applicationWindow().showDetail(page, albumsComponent, { title: name, pinKind: "artist", pinId: itemId })
        }
    }

    Component {
        id: albumsComponent
        AlbumsPage { model: backend.detailAlbums }
    }
}
