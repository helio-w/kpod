// Placeholder shown in the detail pane until something is selected.
import QtQuick
import org.kde.kirigami as Kirigami

Kirigami.Page {
    property alias text: message.text
    property alias iconName: message.icon.name

    Kirigami.PlaceholderMessage {
        id: message
        anchors.centerIn: parent
        width: parent.width - Kirigami.Units.gridUnit * 4
    }
}
