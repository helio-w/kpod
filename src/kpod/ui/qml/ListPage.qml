// Base page: a scrollable ListView with busy/empty placeholders.
import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.ScrollablePage {
    id: page

    property alias model: list.model
    property alias delegate: list.delegate
    property string emptyText: qsTr("Nothing here")
    // Text shown in the empty detail pane; empty if items open nothing.
    property string selectionHint
    property string selectionIcon
    // Id of the item opened in the detail pane, used for highlighting.
    property string selectedId

    actions: [
        Kirigami.Action {
            displayComponent: Controls.BusyIndicator { running: backend.busy; visible: running }
        }
    ]

    ListView {
        id: list
        reuseItems: true
        currentIndex: -1

        Kirigami.PlaceholderMessage {
            anchors.centerIn: parent
            width: parent.width - Kirigami.Units.gridUnit * 4
            visible: list.count === 0 && !backend.busy
            text: page.emptyText
        }
    }
}
