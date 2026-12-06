// Base page: a filterable, scrollable ListView with busy/empty placeholders.
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kpod

Kirigami.ScrollablePage {
    id: page

    // Source model (a backend list model); the view shows it filtered.
    property QtObject model
    property alias delegate: list.delegate
    property string emptyText: qsTr("Nothing here")
    property string filterPlaceholder: qsTr("Filter…")
    // Text shown in the empty detail pane; empty if items open nothing.
    property string selectionHint
    property string selectionIcon
    // Id of the item opened in the detail pane, used for highlighting.
    property string selectedId
    // Set on detail pages (an artist, album or playlist) to show a pin button.
    property string pinKind
    property string pinId
    property string pinCover
    // Lists of songs get a "Play" action (plays the filtered list).
    property bool playable: false
    readonly property bool pinned: pinKind !== "" && backend.pinnedKeys.includes(`${pinKind}:${pinId}`)
    readonly property bool likeable: pinKind === "artist" || pinKind === "album"
    readonly property bool liked: likeable && (backend.likedKeys[`${pinKind}:${pinId}`] ?? false)

    readonly property FilterModel filterModel: FilterModel {
        sourceModel: page.model
    }

    actions: [
        Kirigami.Action {
            displayComponent: Controls.BusyIndicator { running: backend.busy; visible: running }
        },
        Kirigami.Action {
            visible: page.playable
            enabled: list.count > 0
            text: qsTr("Play")
            icon.name: "media-playback-start"
            onTriggered: backend.player.playList(page.filterModel, 0)
        },
        Kirigami.Action {
            visible: page.likeable
            text: page.liked ? qsTr("Unlike") : qsTr("Like")
            icon.name: page.liked ? "rating" : "rating-unrated"
            displayHint: Kirigami.DisplayHint.IconOnly
            onTriggered: backend.toggleLike(page.pinKind, page.pinId)
        },
        Kirigami.Action {
            visible: page.pinKind === "playlist" && backend.ownPlaylistIds.includes(page.pinId)
            text: qsTr("Delete Playlist…")
            icon.name: "edit-delete"
            displayHint: Kirigami.DisplayHint.AlwaysHide  // in the overflow menu: destructive
            onTriggered: applicationWindow().deletePlaylist(page.pinId, page.title)
        },
        Kirigami.Action {
            visible: page.pinKind !== ""
            text: page.pinned ? qsTr("Unpin") : qsTr("Pin")
            tooltip: page.pinned ? qsTr("Unpin from sidebar") : qsTr("Pin to sidebar")
            icon.name: page.pinned ? "window-unpin" : "window-pin"
            displayHint: Kirigami.DisplayHint.IconOnly
            onTriggered: backend.togglePin(page.pinKind, page.pinId, page.title, page.pinCover)
        }
    ]

    header: ColumnLayout {
        spacing: 0

        Kirigami.SearchField {
            id: searchField
            Layout.fillWidth: true
            Layout.margins: Kirigami.Units.smallSpacing
            Layout.topMargin: Kirigami.Units.largeSpacing
            Layout.bottomMargin: Kirigami.Units.largeSpacing
            placeholderText: page.filterPlaceholder
            onAccepted: page.filterModel.filterText = text
        }

        Kirigami.Separator {
            Layout.fillWidth: true
        }
    }

    ListView {
        id: list
        model: page.filterModel
        reuseItems: true
        currentIndex: -1

        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: list.count === 0 && !backend.busy
            text: page.filterModel.filterText ? qsTr("No matches") : page.emptyText
            icon.name: page.filterModel.filterText ? "edit-none" : ""
        }
    }
}
