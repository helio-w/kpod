// The play queue, in a popup above the player bar: click a song to jump to it.
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

Controls.Popup {
    id: popup

    readonly property QtObject player: backend.player

    width: Kirigami.Units.gridUnit * 24
    height: Math.min(Kirigami.Units.gridUnit * 26, applicationWindow().height * 0.7)
    padding: 0
    margins: Kirigami.Units.smallSpacing  // stay inside the window

    onOpened: list.positionViewAtIndex(Math.max(0, player.queueIndex), ListView.Center)

    contentItem: ColumnLayout {
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            Kirigami.Heading {
                Layout.fillWidth: true
                level: 4
                text: list.count ? qsTr("Queue · %n song(s)", "", list.count) : qsTr("Queue")
                elide: Text.ElideRight
            }
            Controls.ToolButton {
                icon.name: "media-playlist-shuffle"
                text: qsTr("Shuffle")
                checkable: true
                checked: popup.player.shuffle
                onToggled: popup.player.shuffle = checked
            }
        }

        Kirigami.Separator { Layout.fillWidth: true }

        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            Controls.ScrollView {
                anchors.fill: parent

                ListView {
                    id: list
                    model: popup.player.queue
                    clip: true
                    reuseItems: true

                    delegate: ListItem {
                        id: row
                        required property int index
                        required property string title
                        required property string artist
                        required property int duration
                        readonly property bool current: index === popup.player.queueIndex

                        onClicked: popup.player.playIndex(index)

                        contentItem: RowLayout {
                            spacing: Kirigami.Units.largeSpacing
                            KD.TitleSubtitle {
                                Layout.fillWidth: true
                                selected: row.selected
                                title: row.title
                                font.bold: row.current
                                subtitle: row.artist
                            }
                            Kirigami.Icon {
                                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                                Layout.preferredHeight: Kirigami.Units.iconSizes.small
                                visible: row.current
                                source: popup.player.playing ? "media-playback-playing"
                                                             : "media-playback-paused"
                                selected: row.selected
                            }
                            Controls.Label {
                                text: applicationWindow().formatDuration(row.duration)
                                opacity: 0.7
                            }
                        }
                    }
                }
            }

            // Not inside the ListView: there it would be part of the scrolling content.
            Kirigami.PlaceholderMessage {
                anchors.centerIn: parent
                width: parent.width - Kirigami.Units.gridUnit * 4
                visible: list.count === 0
                text: qsTr("Queue is empty")
                icon.name: "view-media-playlist"
            }
        }
    }
}
