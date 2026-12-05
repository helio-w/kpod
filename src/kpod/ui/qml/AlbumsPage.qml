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

    delegate: Controls.ItemDelegate {
        required property string itemId
        required property string name
        required property string artist
        required property int year
        required property int song_count
        required property string cover_art

        width: ListView.view.width
        highlighted: page.selectedId === itemId
        contentItem: RowLayout {
            spacing: Kirigami.Units.largeSpacing
            Image {
                Layout.preferredWidth: Kirigami.Units.iconSizes.large
                Layout.preferredHeight: Kirigami.Units.iconSizes.large
                source: backend.coverUrl(cover_art)
                sourceSize: Qt.size(width, height)
                fillMode: Image.PreserveAspectCrop
                asynchronous: true
                cache: true
            }
            KD.TitleSubtitle {
                Layout.fillWidth: true
                title: name
                subtitle: [artist, year > 0 ? year : "", qsTr("%n song(s)", "", song_count)]
                          .filter(x => x).join(" · ")
            }
        }
        onClicked: {
            backend.loadAlbumSongs(itemId)
            page.selectedId = itemId
            applicationWindow().showDetail(page, songsComponent, { title: name })
        }
    }

    Component {
        id: songsComponent
        SongsPage { model: backend.detailSongs }
    }
}
