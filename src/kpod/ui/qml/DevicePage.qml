// A removable device: its target format, the items picked for it, and sync.
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page

    required property string deviceId
    property var info: backend.deviceInfo(deviceId)
    readonly property bool syncingHere: backend.syncing && backend.syncDeviceId === deviceId
    readonly property bool wholeLibrary: (info.content ?? "picked") !== "picked"

    title: info.name ?? ""

    Connections {
        target: backend
        function onDeviceSettingsChanged() { page.info = backend.deviceInfo(page.deviceId) }
        function onSyncPlanReady(deviceId, summary) {
            if (deviceId !== page.deviceId)
                return
            if (summary === "") {
                applicationWindow().showPassiveNotification(qsTr("%1 is up to date").arg(page.title))
            } else {
                confirmDialog.subtitle = summary
                confirmDialog.open()
            }
        }
    }

    actions: [
        Kirigami.Action {
            visible: !page.syncingHere
            enabled: !backend.syncing && !backend.busy
            text: qsTr("Sync")
            icon.name: "view-refresh"
            onTriggered: backend.planSync(page.deviceId)
        },
        Kirigami.Action {
            visible: page.syncingHere
            text: qsTr("Cancel")
            icon.name: "dialog-cancel"
            onTriggered: backend.cancelSync()
        }
    ]

    header: ColumnLayout {
        spacing: 0

        GridLayout {
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.largeSpacing
            columns: 2
            columnSpacing: Kirigami.Units.largeSpacing
            rowSpacing: Kirigami.Units.smallSpacing
            enabled: !page.syncingHere

            Controls.Label {
                text: qsTr("Content:")
            }
            Picker {
                options: page.info.contents ?? []
                current: page.info.content ?? ""
                onPicked: id => backend.setDeviceContent(page.deviceId, id)
            }

            Controls.Label {
                text: qsTr("Format:")
            }
            Picker {
                options: page.info.formats ?? []
                current: page.info.format ?? ""
                onPicked: id => backend.setDeviceFormat(page.deviceId, id)
            }

            Controls.Label {
                text: qsTr("Simultaneous downloads:")
            }
            Controls.SpinBox {
                from: 1
                to: page.info.maxParallel ?? 1
                value: page.info.parallel ?? 1
                onValueModified: backend.setDeviceParallel(page.deviceId, value)
            }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.leftMargin: Kirigami.Units.largeSpacing
            Layout.rightMargin: Kirigami.Units.largeSpacing
            Layout.bottomMargin: Kirigami.Units.largeSpacing
            visible: page.syncingHere
            spacing: Kirigami.Units.smallSpacing

            Controls.ProgressBar {
                Layout.fillWidth: true
                value: backend.syncProgress
            }
            Controls.Label {
                Layout.fillWidth: true
                text: backend.syncText
                elide: Text.ElideRight
                opacity: 0.7
            }
        }

        Kirigami.Separator {
            Layout.fillWidth: true
        }
    }

    ListView {
        id: list
        model: page.info.items ?? []
        currentIndex: -1

        delegate: ListItem {
            required property var modelData

            // With a whole library, picked artists and albums are already included.
            opacity: page.wholeLibrary && modelData.kind !== "playlist" ? 0.5 : 1
            text: modelData.name
            subtitle: ({ artist: qsTr("Artist"), album: qsTr("Album"), playlist: qsTr("Playlist") })[modelData.kind]
            icon.name: applicationWindow().pinIcon(modelData.kind)
            hoverEnabled: false
            down: false

            Controls.ToolButton {
                anchors.right: parent.right
                anchors.rightMargin: Kirigami.Units.largeSpacing
                anchors.verticalCenter: parent.verticalCenter
                enabled: !page.syncingHere
                icon.name: "list-remove"
                text: qsTr("Remove from device")
                display: Controls.AbstractButton.IconOnly
                onClicked: backend.toggleSyncItem(page.deviceId, modelData.kind, modelData.itemId,
                                                  modelData.name, modelData.cover)
                Controls.ToolTip.text: text
                Controls.ToolTip.visible: hovered
                Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
            }
        }

        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: list.count === 0
            icon.name: "drive-removable-media"
            text: page.wholeLibrary ? qsTr("Syncing the whole library") : qsTr("Nothing to sync")
            explanation: page.wholeLibrary
                         ? qsTr("Playlists picked with “Sync to %1” are also written as playlist files.").arg(page.title)
                         : qsTr("Right-click an artist, album or playlist and choose “Sync to %1”.").arg(page.title)
        }
    }

    // Tool button + menu, like the library picker (flat combo boxes get no hover).
    component Picker: Controls.ToolButton {
        id: picker
        property var options: []  // [{id, label}]
        property string current
        readonly property string currentLabel: options.find(o => o.id === current)?.label ?? ""
        signal picked(string id)

        Layout.fillWidth: true
        padding: Kirigami.Units.mediumSpacing  // as the sidebar's library picker
        down: menu.visible
        onClicked: menu.open()
        Accessible.name: currentLabel

        contentItem: RowLayout {
            spacing: Kirigami.Units.smallSpacing
            Controls.Label {
                Layout.fillWidth: true
                text: picker.currentLabel
                elide: Text.ElideRight
            }
            Kirigami.Icon {
                Layout.preferredWidth: Kirigami.Units.iconSizes.small
                Layout.preferredHeight: Kirigami.Units.iconSizes.small
                source: "arrow-down"
            }
        }

        Controls.Menu {
            id: menu
            y: picker.height

            Instantiator {
                model: picker.options
                delegate: Controls.MenuItem {
                    required property var modelData
                    text: modelData.label
                    checkable: true
                    autoExclusive: true
                    checked: picker.current === modelData.id
                    onTriggered: picker.picked(modelData.id)
                }
                onObjectAdded: (index, object) => menu.insertItem(index, object)
                onObjectRemoved: (index, object) => menu.removeItem(object)
            }
        }
    }

    Kirigami.PromptDialog {
        id: confirmDialog
        title: qsTr("Sync %1?").arg(page.title)
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: qsTr("Sync")
                icon.name: "view-refresh"
                onTriggered: {
                    backend.syncDevice(page.deviceId)
                    confirmDialog.close()
                }
            },
            Kirigami.Action {
                text: qsTr("Cancel")
                icon.name: "dialog-cancel"
                onTriggered: confirmDialog.close()
            }
        ]
    }
}
