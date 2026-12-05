// Bottom player bar: current track, transport controls, seek and volume.
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Controls.ToolBar {
    id: bar

    readonly property QtObject player: backend.player
    readonly property alias queuePopup: queuePopup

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

        Kirigami.Icon {
            Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium
            Layout.preferredHeight: Kirigami.Units.iconSizes.smallMedium
            source: bar.player.volume === 0 ? "audio-volume-muted"
                  : bar.player.volume < 0.34 ? "audio-volume-low"
                  : bar.player.volume < 0.67 ? "audio-volume-medium" : "audio-volume-high"
        }
        Controls.Slider {
            Layout.preferredWidth: Kirigami.Units.gridUnit * 5
            from: 0
            to: 1
            value: bar.player.volume
            onMoved: bar.player.volume = value
        }
    }
}
