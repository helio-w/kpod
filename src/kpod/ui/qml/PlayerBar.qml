// Bottom player bar: current track, transport controls, seek and volume.
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Controls.ToolBar {
    id: bar

    readonly property QtObject player: backend.player
    readonly property alias queuePopup: queuePopup
    readonly property alias outputMenu: outputMenu

    position: Controls.ToolBar.Footer
    padding: Kirigami.Units.smallSpacing
    leftPadding: Kirigami.Units.largeSpacing
    rightPadding: Kirigami.Units.largeSpacing

    contentItem: RowLayout {
        spacing: Kirigami.Units.largeSpacing

        Cover {
            Layout.preferredWidth: bar.availableHeight
            Layout.preferredHeight: bar.availableHeight
            coverId: bar.player.coverArt
            fallbackIcon: "media-optical-audio"
        }

        ColumnLayout {
            Layout.preferredWidth: Kirigami.Units.gridUnit * 12
            Layout.maximumWidth: Kirigami.Units.gridUnit * 12
            spacing: 0
            Controls.Label {
                Layout.fillWidth: true
                text: bar.player.hasTrack ? bar.player.title : qsTr("Not playing")
                font.bold: bar.player.hasTrack
                opacity: bar.player.hasTrack ? 1 : 0.7
                elide: Text.ElideRight
            }
            Controls.Label {
                Layout.fillWidth: true
                text: [bar.player.artist, bar.player.album].filter(x => x).join(" — ")
                visible: text !== ""
                opacity: 0.7
                elide: Text.ElideRight
            }
        }

        Controls.ToolButton {
            readonly property bool liked: backend.likedKeys[`song:${bar.player.currentId}`] ?? false
            icon.name: liked ? "rating" : "rating-unrated"
            text: liked ? qsTr("Unlike") : qsTr("Like")
            enabled: bar.player.hasTrack
            display: Controls.AbstractButton.IconOnly
            onClicked: backend.toggleLike("song", bar.player.currentId)
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }

        Controls.ToolButton {
            icon.name: "media-skip-backward"
            text: qsTr("Previous")
            enabled: bar.player.hasTrack
            display: Controls.AbstractButton.IconOnly
            onClicked: bar.player.previous()
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }
        Controls.ToolButton {
            icon.name: bar.player.playing ? "media-playback-pause" : "media-playback-start"
            icon.width: Kirigami.Units.iconSizes.medium
            icon.height: Kirigami.Units.iconSizes.medium
            text: bar.player.playing ? qsTr("Pause") : qsTr("Play")
            enabled: bar.player.hasTrack
            display: Controls.AbstractButton.IconOnly
            onClicked: bar.player.togglePlay()
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }
        Controls.ToolButton {
            icon.name: "media-skip-forward"
            text: qsTr("Next")
            display: Controls.AbstractButton.IconOnly
            enabled: bar.player.hasNext
            onClicked: bar.player.next()
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }

        Controls.ToolButton {
            icon.name: "media-playlist-shuffle"
            text: qsTr("Shuffle")
            checkable: true
            checked: bar.player.shuffle
            onToggled: bar.player.shuffle = checked
            display: Controls.AbstractButton.IconOnly
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }
        Controls.ToolButton {
            id: queueButton
            icon.name: "view-media-playlist"
            text: qsTr("Queue")
            checkable: true
            // A click toggles `checked` itself; this puts it back in line with the popup.
            Binding on checked { value: queuePopup.visible }
            onClicked: queuePopup.visible ? queuePopup.close() : queuePopup.open()
            display: Controls.AbstractButton.IconOnly
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay

            QueuePopup {
                id: queuePopup
                // Presses on the button toggle it (see onClicked), not close-then-reopen.
                closePolicy: Controls.Popup.CloseOnEscape | Controls.Popup.CloseOnPressOutsideParent
                x: 0
                y: -height - Kirigami.Units.smallSpacing
            }
        }

        Controls.Label {
            text: applicationWindow().formatDuration(Math.floor((seekSlider.pressed ? seekSlider.value : bar.player.position) / 1000))
            font.features: { "tnum": 1 }
            opacity: 0.7
        }
        Controls.Slider {
            id: seekSlider
            Layout.fillWidth: true
            enabled: bar.player.hasTrack
            from: 0
            to: Math.max(1, bar.player.duration)
            // Follow playback, except while the user drags.
            Binding on value {
                value: bar.player.position
                when: !seekSlider.pressed
            }
            onMoved: if (!pressed) bar.player.seek(value)
            onPressedChanged: if (!pressed) bar.player.seek(value)
        }
        Controls.Label {
            text: applicationWindow().formatDuration(Math.floor(bar.player.duration / 1000))
            font.features: { "tnum": 1 }
            opacity: 0.7
        }

        Controls.ToolButton {
            id: outputButton
            visible: bar.player.castAvailable
            icon.name: "audio-speakers-symbolic"
            text: bar.player.output ? qsTr("Playing on %1").arg(bar.player.outputName)
                                    : qsTr("Play on…")
            checkable: true
            // Checked while playing on a Cast device; a click toggles `checked` itself.
            Binding on checked { value: bar.player.output !== "" }
            onClicked: outputMenu.popup(outputButton, 0, -outputMenu.height)  // explicit position: Wayland
            display: Controls.AbstractButton.IconOnly
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay

            Controls.Menu {
                id: outputMenu

                Controls.MenuItem {
                    text: qsTr("This Computer")
                    icon.name: "computer"
                    checkable: true
                    checked: bar.player.output === ""
                    onTriggered: bar.player.setOutput("")
                }
                Controls.MenuSeparator {}
                Controls.MenuItem {
                    text: qsTr("No Cast device found")
                    enabled: false
                    visible: bar.player.outputs.count === 0
                    height: visible ? implicitHeight : 0
                }
                Instantiator {
                    model: bar.player.outputs
                    delegate: Controls.MenuItem {
                        required property string itemId
                        required property string name
                        text: name
                        icon.name: "audio-speakers-symbolic"
                        checkable: true
                        checked: bar.player.output === itemId
                        onTriggered: bar.player.setOutput(itemId)
                    }
                    onObjectAdded: (index, object) => outputMenu.insertItem(index + 3, object)
                    onObjectRemoved: (index, object) => outputMenu.removeItem(object)
                }
            }
        }

        // Volume of a Cast device only (on this computer, the system volume applies), in fine
        // steps: a slider is too coarse where a few percent is already loud. Hold to repeat.
        Controls.ToolButton {
            visible: bar.player.volumeAdjustable
            icon.name: "audio-volume-low"
            text: qsTr("Volume Down")
            enabled: bar.player.volume > 0
            autoRepeat: true
            onClicked: bar.player.volumeDown()
            display: Controls.AbstractButton.IconOnly
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }
        Controls.Label {
            visible: bar.player.volumeAdjustable
            Layout.minimumWidth: volumeMetrics.width
            horizontalAlignment: Text.AlignHCenter
            text: qsTr("%1%").arg(Math.round(bar.player.volume * 100))
            font.features: { "tnum": 1 }
            TextMetrics { id: volumeMetrics; text: "100%" }
        }
        Controls.ToolButton {
            visible: bar.player.volumeAdjustable
            icon.name: "audio-volume-high"
            text: qsTr("Volume Up")
            enabled: bar.player.volume < 1
            autoRepeat: true
            onClicked: bar.player.volumeUp()
            display: Controls.AbstractButton.IconOnly
            Controls.ToolTip.text: text
            Controls.ToolTip.visible: hovered
            Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
        }
    }
}
