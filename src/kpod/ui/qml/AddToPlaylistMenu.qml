// "Add to Playlist" submenu of a song, album, artist or playlist: the user's own
// playlists (others' can't be edited), then a new one.
import QtQuick
import QtQuick.Controls as Controls

Controls.Menu {
    id: menu

    property string kind
    property string itemId

    title: qsTr("Add to Playlist")
    icon.name: "list-add"

    Instantiator {
        model: backend.ownPlaylists
        delegate: Controls.MenuItem {
            required property string itemId
            required property string name
            text: name
            icon.name: "view-media-playlist"
            onTriggered: backend.addToPlaylist(itemId, menu.kind, menu.itemId)
        }
        onObjectAdded: (index, object) => menu.insertItem(index, object)
        onObjectRemoved: (index, object) => menu.removeItem(object)
    }

    Controls.MenuSeparator {
        visible: backend.ownPlaylists.count > 0
        height: visible ? implicitHeight : 0  // a hidden item still takes its height in a Menu
    }

    Controls.MenuItem {
        text: qsTr("New Playlist…")
        icon.name: "document-new"
        onTriggered: applicationWindow().newPlaylist(menu.kind, menu.itemId)
    }
}
