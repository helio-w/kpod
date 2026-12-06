import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

ListPage {
    id: page
    playable: true
    emptyText: qsTr("No songs")

    delegate: ListItem {
        id: songDelegate
        required property int index
        required property string itemId
        required property string title
        required property string artist
        required property string album
        required property int track
        required property int duration
        required property string cover_art
        required property string suffix
        required property int bit_rate
        required property int sampling_rate
        required property int bit_depth
        readonly property bool current: backend.player.currentId === itemId
        readonly property bool liked: backend.likedKeys[`song:${itemId}`] ?? false

        // Explicit position: the cursor position is unreliable on Wayland.
        function openMenu(x, y) {
            applicationWindow().openSongMenu(page.filterModel, index, songDelegate, x, y,
                                             page.pinKind === "playlist" ? page.pinId : "")
        }

        onClicked: backend.player.playList(page.filterModel, index)
        onPressAndHold: openMenu(width / 2, height / 2)
        TapHandler {
            acceptedButtons: Qt.RightButton
            onTapped: eventPoint => songDelegate.openMenu(eventPoint.position.x, eventPoint.position.y)
        }

        contentItem: RowLayout {
            spacing: Kirigami.Units.largeSpacing
            Cover { coverId: songDelegate.cover_art }
            KD.TitleSubtitle {
                Layout.fillWidth: true
                selected: songDelegate.selected
                title: songDelegate.title
                font.bold: songDelegate.current
                subtitle: [`${songDelegate.artist} — ${songDelegate.album}`,
                           applicationWindow().formatAudio(songDelegate.suffix, songDelegate.bit_rate,
                                                           songDelegate.sampling_rate, songDelegate.bit_depth)]
                          .filter(x => x).join(" · ")
            }
            LikedIcon {
                visible: songDelegate.liked
                selected: songDelegate.selected
            }
            Kirigami.Icon {
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
                visible: songDelegate.current
                source: backend.player.playing ? "media-playback-playing" : "media-playback-paused"
                selected: songDelegate.selected
            }
            Controls.Label {
                text: applicationWindow().formatDuration(duration)
                opacity: 0.7
            }
        }
    }
}
