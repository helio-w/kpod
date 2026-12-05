import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

ListPage {
    emptyText: qsTr("No songs")

    delegate: Controls.ItemDelegate {
        id: songDelegate
        required property string title
        required property string artist
        required property string album
        required property int track
        required property int duration

        width: ListView.view.width
        contentItem: RowLayout {
            spacing: Kirigami.Units.largeSpacing
            KD.TitleSubtitle {
                Layout.fillWidth: true
                title: songDelegate.title
                subtitle: `${songDelegate.artist} — ${songDelegate.album}`
            }
            Controls.Label {
                text: applicationWindow().formatDuration(duration)
                opacity: 0.7
            }
        }
    }
}
