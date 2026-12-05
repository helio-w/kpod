// Cover art thumbnail with a fallback icon while loading or when missing.
import QtQuick
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Item {
    id: cover

    property string coverId
    property string fallbackIcon: "media-album-cover"

    Layout.preferredWidth: Kirigami.Units.iconSizes.large
    Layout.preferredHeight: Kirigami.Units.iconSizes.large

    Image {
        id: image
        anchors.fill: parent
        source: cover.coverId ? backend.coverUrl(cover.coverId) : ""
        sourceSize: Qt.size(width, height)
        fillMode: Image.PreserveAspectCrop
        asynchronous: true
        cache: true
    }

    Kirigami.Icon {
        anchors.fill: parent
        visible: image.status !== Image.Ready
        source: cover.fallbackIcon
        opacity: 0.5
    }
}
