// Shared row style for the sidebar and every list: roomy padding and a
// highlight inset from the pane edges. Shows icon + title + optional subtitle
// by default; override contentItem for custom rows (use `selected` for colors).
import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

Controls.ItemDelegate {
    id: item

    property string subtitle
    readonly property bool selected: highlighted || down
    // Shows a star after the title (liked artists, albums).
    property bool liked: false

    // Set pinKind ("artist", "album", "playlist") to offer pinning on
    // right-click / long-press.
    property string pinKind
    property string pinId
    property string pinName: text
    property string pinCover

    // Explicit position: the cursor position is unreliable on Wayland.
    function openPinMenu(x, y) {
        if (pinKind)
            applicationWindow().openPinMenu(pinKind, pinId, pinName, pinCover, item, x, y)
    }
    onPressAndHold: openPinMenu(width / 2, height / 2)

    TapHandler {
        acceptedButtons: Qt.RightButton
        enabled: item.pinKind !== ""
        onTapped: eventPoint => item.openPinMenu(eventPoint.position.x, eventPoint.position.y)
    }

    // The desktop style stretches the highlight over the horizontal insets, so
    // the gap to the pane edges comes from narrowing the item itself.
    readonly property real sideMargin: Kirigami.Units.smallSpacing
    x: ListView.view ? sideMargin : 0
    width: ListView.view ? ListView.view.width - 2 * sideMargin : implicitWidth
    Layout.leftMargin: sideMargin
    Layout.rightMargin: sideMargin

    // The style otherwise derives large top/bottom insets from the padding,
    // which would shrink the highlight well inside the row.
    topInset: Kirigami.Units.smallSpacing / 2
    bottomInset: Kirigami.Units.smallSpacing / 2
    leftPadding: Kirigami.Units.largeSpacing
    rightPadding: Kirigami.Units.largeSpacing
    topPadding: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing
    bottomPadding: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing

    contentItem: RowLayout {
        spacing: Kirigami.Units.largeSpacing
        KD.IconTitleSubtitle {
            Layout.fillWidth: true
            title: item.text
            subtitle: item.subtitle
            icon: icon.fromControlsIcon(item.icon)
            selected: item.selected
        }
        LikedIcon {
            visible: item.liked
            selected: item.selected
        }
    }
}
