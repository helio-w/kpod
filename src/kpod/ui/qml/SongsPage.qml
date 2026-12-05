import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami
import org.kde.kirigami.delegates as KD

ListPage {
    emptyText: qsTr("No songs")

    delegate: ListItem {
        id: songDelegate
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

        contentItem: RowLayout {
            spacing: Kirigami.Units.largeSpacing
            Cover { coverId: songDelegate.cover_art }
            KD.TitleSubtitle {
                Layout.fillWidth: true
                selected: songDelegate.selected
                title: songDelegate.title
                subtitle: [`${songDelegate.artist} — ${songDelegate.album}`,
                           applicationWindow().formatAudio(songDelegate.suffix, songDelegate.bit_rate,
                                                           songDelegate.sampling_rate, songDelegate.bit_depth)]
                          .filter(x => x).join(" · ")
            }
            Controls.Label {
                text: applicationWindow().formatDuration(duration)
                opacity: 0.7
            }
        }
    }
}
