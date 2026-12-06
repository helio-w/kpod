import QtQuick
import QtQuick.Controls as Controls
import QtQuick.Layouts
import org.kde.kirigami as Kirigami

Kirigami.ApplicationWindow {
    id: root

    title: "Kpod"
    width: 1000
    height: 700

    property Component currentSection
    property string currentPin  // "kind:id" of the open pinned item, if any
    property string currentDevice  // id of the open device page, if any

    // Columns take half the content area: at most two panes are visible while
    // drilling down; narrow windows fall back to a single column.
    pageStack.defaultColumnWidth: Math.max(Kirigami.Units.gridUnit * 16, Math.floor(pageStack.width / 2))

    // Pages are created here with a visual parent: Kirigami's push(Component)
    // parents them to a QtObject, which logs "Created graphical object was not
    // placed in the graphics scene". We own them, so destroy them on removal.
    function pushPage(component, properties) {
        return pageStack.push(component.createObject(pageStack, properties ?? {}))
    }

    // Replace the stack with `component`, plus an empty detail pane if relevant.
    function showRoot(component, properties) {
        pageStack.clear()
        const page = pushPage(component, properties)
        if (page.selectionHint) {
            pushPage(emptyPage, { text: page.selectionHint, iconName: page.selectionIcon })
            pageStack.currentIndex = 0
        }
    }

    function showSection(component) {
        currentSection = component
        currentPin = ""
        currentDevice = ""
        showRoot(component)
    }

    function openDevice(id) {
        currentSection = null
        currentPin = ""
        currentDevice = id
        showRoot(devicePage, { deviceId: id })
    }

    function openPin(kind, id, name, cover) {
        currentSection = null
        currentDevice = ""
        currentPin = `${kind}:${id}`
        const pin = { title: name, pinKind: kind, pinId: id, pinCover: cover }
        if (kind === "artist") {
            backend.loadArtistAlbums(id)
            showRoot(detailAlbumsPage, pin)
        } else if (kind === "album") {
            backend.loadAlbumSongs(id)
            showRoot(detailSongsPage, pin)
        } else if (kind === "playlist") {
            backend.loadPlaylistSongs(id)
            showRoot(detailSongsPage, pin)
        }
    }

    function pinIcon(kind) {
        return { artist: "view-media-artist", album: "view-media-album-cover",
                 playlist: "view-media-playlist" }[kind] ?? "window-pin"
    }

    // `playlistId`: the playlist the songs are listed from, if any (offers to remove them).
    function openSongMenu(model, row, parentItem, x, y, playlistId) {
        songMenu.model = model
        songMenu.row = row
        songMenu.songId = model.itemId(row)
        songMenu.playlistId = backend.ownPlaylistIds.includes(playlistId) ? playlistId : ""
        songMenu.popup(parentItem, x, y)
    }

    // Asks for a name, then creates a playlist holding a song, album, artist or playlist.
    function newPlaylist(kind, id) {
        newPlaylistDialog.kind = kind
        newPlaylistDialog.itemId = id
        newPlaylistDialog.open()
    }

    // Asks for confirmation, then deletes a playlist on the server.
    function deletePlaylist(id, name) {
        deletePlaylistDialog.playlistId = id
        deletePlaylistDialog.title = qsTr("Delete %1?").arg(name)
        deletePlaylistDialog.open()
    }

    function openPinMenu(kind, id, name, cover, parentItem, x, y) {
        pinMenu.kind = kind
        pinMenu.itemId = id
        pinMenu.name = name
        pinMenu.cover = cover
        pinMenu.popup(parentItem, x, y)
    }

    // Open `component` to the right of `page`, replacing deeper panes.
    function showDetail(page, component, properties) {
        pageStack.pop(page)
        pushPage(component, properties)
    }

    function formatDuration(seconds) {
        const h = Math.floor(seconds / 3600)
        const m = Math.floor((seconds % 3600) / 60)
        const s = String(seconds % 60).padStart(2, "0")
        return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`
    }

    // e.g. "FLAC 24-bit/96 kHz · 2304 kbps", "MP3 · 320 kbps"
    function formatAudio(suffix, bitRate, samplingRate, bitDepth) {
        let format = suffix.toUpperCase()
        if (samplingRate > 0) {
            const khz = `${samplingRate / 1000} kHz`
            format += bitDepth > 0 ? ` ${bitDepth}-bit/${khz}` : ` ${khz}`
        }
        return [format.trim(), bitRate > 0 ? `${bitRate} kbps` : ""].filter(x => x).join(" · ")
    }

    // Height shared by the sidebar's bottom bar and the player bar, so they
    // line up as one bar along the bottom of the window.
    readonly property real bottomBarHeight: Kirigami.Units.gridUnit * 3

    // The player bar sits under the pages, right of the sidebar.
    pageStack.anchors.bottomMargin: playerBar.visible ? playerBar.height : 0

    PlayerBar {
        id: playerBar
        visible: backend.configured
        anchors {
            left: parent.left
            right: parent.right
            bottom: parent.bottom
        }
        height: root.bottomBarHeight
    }

    globalDrawer: Kirigami.GlobalDrawer {
        // Persistent sidebar on wide windows, slide-in drawer on narrow ones.
        isMenu: false
        modal: !backend.configured || !root.wideScreen
        drawerOpen: backend.configured && !modal
        handleVisible: backend.configured && modal
        enabled: backend.configured

        // Same header type as the page toolbar so the top bar looks continuous.
        header: Kirigami.AbstractApplicationHeader {
            visible: backend.configured
            Kirigami.Heading {
                anchors.fill: parent
                anchors.leftMargin: Kirigami.Units.largeSpacing
                level: 1
                text: "Kpod"
                verticalAlignment: Text.AlignVCenter
            }
        }

        footer: Controls.ToolBar {
            visible: backend.configured
            implicitHeight: root.bottomBarHeight
            position: Controls.ToolBar.Footer
            padding: Kirigami.Units.smallSpacing
            leftPadding: Kirigami.Units.largeSpacing
            rightPadding: Kirigami.Units.largeSpacing

            contentItem: RowLayout {
                spacing: Kirigami.Units.mediumSpacing

                // A tool button + menu rather than a ComboBox: flat combo boxes get
                // no hover highlight with the desktop style, tool buttons do.
                Controls.ToolButton {
                    id: libraryButton
                    Layout.fillWidth: true
                    visible: backend.libraries.length > 1
                    padding: Kirigami.Units.mediumSpacing
                    // Not `text`: the desktop style would paint it under contentItem.
                    readonly property string libraryName:
                        backend.libraries.find(l => l.id === backend.libraryId)?.name ?? qsTr("All libraries")
                    Accessible.name: qsTr("Library: %1").arg(libraryName)
                    down: libraryMenu.visible
                    onClicked: libraryMenu.visible ? libraryMenu.close() : libraryMenu.open()
                    Controls.ToolTip.text: qsTr("Library")
                    Controls.ToolTip.visible: hovered && !libraryMenu.visible
                    Controls.ToolTip.delay: Kirigami.Units.toolTipDelay

                    contentItem: RowLayout {
                        spacing: Kirigami.Units.smallSpacing
                        Kirigami.Icon {
                            Layout.preferredWidth: Kirigami.Units.iconSizes.smallMedium
                            Layout.preferredHeight: Kirigami.Units.iconSizes.smallMedium
                            source: "folder-music"
                        }
                        Controls.Label {
                            Layout.fillWidth: true
                            text: libraryButton.libraryName
                            elide: Text.ElideRight
                        }
                        Kirigami.Icon {
                            Layout.preferredWidth: Kirigami.Units.iconSizes.small
                            Layout.preferredHeight: Kirigami.Units.iconSizes.small
                            source: "arrow-up"
                        }
                    }

                    Controls.Menu {
                        id: libraryMenu
                        y: -height  // open upwards, above the footer

                        Instantiator {
                            model: [{ id: "", name: qsTr("All libraries") }].concat(backend.libraries)
                            delegate: Controls.MenuItem {
                                required property var modelData
                                text: modelData.name
                                checkable: true
                                autoExclusive: true
                                checked: backend.libraryId === modelData.id
                                onTriggered: backend.setLibrary(modelData.id)
                            }
                            onObjectAdded: (index, object) => libraryMenu.insertItem(index, object)
                            onObjectRemoved: (index, object) => libraryMenu.removeItem(object)
                        }
                    }
                }
                Item {
                    Layout.fillWidth: true
                    visible: backend.libraries.length <= 1
                }
                Controls.ToolButton {
                    icon.name: "view-refresh"
                    text: qsTr("Refresh")
                    display: Controls.AbstractButton.IconOnly
                    padding: Kirigami.Units.mediumSpacing
                    enabled: !backend.busy
                    onClicked: backend.refresh()
                    Controls.ToolTip.text: text
                    Controls.ToolTip.visible: hovered
                    Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
                Controls.ToolButton {
                    icon.name: "system-log-out"
                    text: qsTr("Log out")
                    display: Controls.AbstractButton.IconOnly
                    padding: Kirigami.Units.mediumSpacing
                    onClicked: backend.logout()
                    Controls.ToolTip.text: text
                    Controls.ToolTip.visible: hovered
                    Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
            }
        }

        // Own delegates instead of `actions`: the drawer's built-in action
        // items have fixed, tight padding.
        ColumnLayout {
            spacing: 0
            Layout.fillWidth: true

            Component {
                id: sectionItem
                ListItem {
                    required property var modelData

                    Layout.fillWidth: true
                    text: modelData.text
                    icon.name: modelData.icon
                    highlighted: root.currentSection === modelData.page
                    onClicked: {
                        root.showSection(modelData.page)
                        if (root.globalDrawer.modal)
                            root.globalDrawer.close()
                    }
                }
            }

            Repeater {
                model: [
                    { text: qsTr("Artists"), icon: "view-media-artist", page: artistsPage },
                    { text: qsTr("Albums"), icon: "view-media-album-cover", page: albumsPage },
                    { text: qsTr("Songs"), icon: "view-media-track", page: songsPage },
                    { text: qsTr("Playlists"), icon: "view-media-playlist", page: playlistsPage },
                ]
                delegate: sectionItem
            }

            Kirigami.Heading {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.largeSpacing
                Layout.leftMargin: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing
                Layout.bottomMargin: Kirigami.Units.smallSpacing
                level: 5
                text: qsTr("Liked")
                opacity: 0.7
            }

            Repeater {
                model: [
                    { text: qsTr("Songs"), icon: "view-media-track", page: likedSongsPage },
                    { text: qsTr("Albums"), icon: "view-media-album-cover", page: likedAlbumsPage },
                    { text: qsTr("Artists"), icon: "view-media-artist", page: likedArtistsPage },
                ]
                delegate: sectionItem
            }

            Kirigami.Heading {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.largeSpacing
                Layout.leftMargin: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing
                Layout.bottomMargin: Kirigami.Units.smallSpacing
                visible: backend.devices.count > 0
                level: 5
                text: qsTr("Devices")
                opacity: 0.7
            }

            Repeater {
                model: backend.devices

                delegate: ListItem {
                    required property string itemId
                    required property string name
                    required property string kind

                    Layout.fillWidth: true
                    text: name
                    subtitle: backend.syncing && backend.syncDeviceId === itemId
                              ? qsTr("Syncing… %1%").arg(Math.round(backend.syncProgress * 100)) : ""
                    icon.name: kind === "ipod" ? "multimedia-player-apple-ipod" : "drive-removable-media-usb"
                    highlighted: root.currentDevice === itemId
                    onClicked: {
                        root.openDevice(itemId)
                        if (root.globalDrawer.modal)
                            root.globalDrawer.close()
                    }
                }
            }

            Kirigami.Heading {
                Layout.fillWidth: true
                Layout.topMargin: Kirigami.Units.largeSpacing
                Layout.leftMargin: Kirigami.Units.largeSpacing + Kirigami.Units.smallSpacing
                Layout.bottomMargin: Kirigami.Units.smallSpacing
                visible: backend.pins.count > 0
                level: 5
                text: qsTr("Pinned")
                opacity: 0.7
            }

            Controls.ScrollView {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ListView {
                    model: backend.pins
                    clip: true
                    delegate: ListItem {
                        required property string kind
                        required property string itemId
                        required property string name
                        required property string cover_art

                        text: name
                        icon.name: root.pinIcon(kind)
                        highlighted: root.currentPin === `${kind}:${itemId}`
                        pinKind: kind
                        pinId: itemId
                        pinCover: cover_art
                        onClicked: {
                            root.openPin(kind, itemId, name, cover_art)
                            if (root.globalDrawer.modal)
                                root.globalDrawer.close()
                        }
                    }
                }
            }
        }
    }

    Component { id: loginPage; LoginPage {} }
    Component { id: emptyPage; EmptyPage {} }
    Component { id: artistsPage; ArtistsPage {} }
    Component { id: albumsPage; AlbumsPage { title: qsTr("Albums"); model: backend.albums } }
    Component { id: songsPage; SongsPage { title: qsTr("Songs"); model: backend.songs } }
    Component { id: playlistsPage; PlaylistsPage {} }
    Component {
        id: likedSongsPage
        SongsPage { title: qsTr("Liked Songs"); model: backend.likedSongs; emptyText: qsTr("No liked songs") }
    }
    Component {
        id: likedAlbumsPage
        AlbumsPage { title: qsTr("Liked Albums"); model: backend.likedAlbums; emptyText: qsTr("No liked albums") }
    }
    Component {
        id: likedArtistsPage
        ArtistsPage { title: qsTr("Liked Artists"); model: backend.likedArtists; emptyText: qsTr("No liked artists") }
    }
    Component { id: detailAlbumsPage; AlbumsPage { model: backend.detailAlbums } }
    Component { id: detailSongsPage; SongsPage { model: backend.detailSongs } }
    Component { id: devicePage; DevicePage {} }

    // Context menu of songs (see SongsPage).
    Controls.Menu {
        id: songMenu
        property QtObject model  // a FilterModel
        property int row
        property string songId
        property string playlistId  // the (editable) playlist the song is listed from, if any
        readonly property bool liked: backend.likedKeys[`song:${songId}`] ?? false

        Controls.MenuItem {
            text: qsTr("Play")
            icon.name: "media-playback-start"
            onTriggered: backend.player.playOne(songMenu.model, songMenu.row)
        }

        Controls.MenuItem {
            text: songMenu.liked ? qsTr("Unlike") : qsTr("Like")
            icon.name: songMenu.liked ? "rating" : "rating-unrated"
            onTriggered: backend.toggleLike("song", songMenu.songId)
        }

        AddToPlaylistMenu {
            kind: "song"
            itemId: songMenu.songId
        }

        Controls.MenuItem {
            visible: songMenu.playlistId !== ""
            height: visible ? implicitHeight : 0  // a hidden item still takes its height in a Menu
            text: qsTr("Remove from Playlist")
            icon.name: "list-remove"
            // The source row is the song's position in the playlist (the list may be filtered).
            onTriggered: backend.removeFromPlaylist(songMenu.playlistId, songMenu.model.sourceRow(songMenu.row),
                                                    songMenu.songId)
        }
    }

    Kirigami.PromptDialog {
        id: newPlaylistDialog
        property string kind
        property string itemId

        title: qsTr("New Playlist")
        preferredWidth: Kirigami.Units.gridUnit * 20
        standardButtons: Kirigami.Dialog.NoButton
        onOpened: {
            playlistName.text = ""
            playlistName.forceActiveFocus()
        }
        function create() {
            if (playlistName.text.trim() === "")
                return
            backend.addToNewPlaylist(playlistName.text, kind, itemId)
            close()
        }
        customFooterActions: [
            Kirigami.Action {
                text: qsTr("Create")
                icon.name: "document-new"
                enabled: playlistName.text.trim() !== ""
                onTriggered: newPlaylistDialog.create()
            },
            Kirigami.Action {
                text: qsTr("Cancel")
                icon.name: "dialog-cancel"
                onTriggered: newPlaylistDialog.close()
            }
        ]

        Controls.TextField {
            id: playlistName
            placeholderText: qsTr("Playlist name")
            onAccepted: newPlaylistDialog.create()
        }
    }

    Kirigami.PromptDialog {
        id: deletePlaylistDialog
        property string playlistId

        subtitle: qsTr("The playlist is deleted on the server, for every app. Devices that sync it "
                       + "drop it on their next sync.")
        standardButtons: Kirigami.Dialog.NoButton
        customFooterActions: [
            Kirigami.Action {
                text: qsTr("Delete")
                icon.name: "edit-delete"
                onTriggered: {
                    backend.deletePlaylist(deletePlaylistDialog.playlistId)
                    deletePlaylistDialog.close()
                }
            },
            Kirigami.Action {
                text: qsTr("Cancel")
                icon.name: "dialog-cancel"
                onTriggered: deletePlaylistDialog.close()
            }
        ]
    }

    // Shared context menu of artists, albums and playlists (see ListItem.openPinMenu):
    // play, like (not playlists), add to a playlist, pin to the sidebar, pick for a plugged device,
    // delete (own playlists).
    Controls.Menu {
        id: pinMenu
        property string kind
        property string itemId
        property string name
        property string cover
        readonly property string key: `${kind}:${itemId}`
        readonly property bool pinned: backend.pinnedKeys.includes(key)
        readonly property bool liked: backend.likedKeys[key] ?? false

        Controls.MenuItem {
            text: qsTr("Play")
            icon.name: "media-playback-start"
            onTriggered: backend.playItem(pinMenu.kind, pinMenu.itemId)
        }

        Controls.MenuItem {
            visible: pinMenu.kind !== "playlist"  // the Subsonic API can't star playlists
            height: visible ? implicitHeight : 0  // a hidden item still takes its height in a Menu
            text: pinMenu.liked ? qsTr("Unlike") : qsTr("Like")
            icon.name: pinMenu.liked ? "rating" : "rating-unrated"
            onTriggered: backend.toggleLike(pinMenu.kind, pinMenu.itemId)
        }

        AddToPlaylistMenu {
            kind: pinMenu.kind
            itemId: pinMenu.itemId
        }

        Controls.MenuItem {
            text: pinMenu.pinned ? qsTr("Unpin from Sidebar") : qsTr("Pin to Sidebar")
            icon.name: pinMenu.pinned ? "window-unpin" : "window-pin"
            onTriggered: backend.togglePin(pinMenu.kind, pinMenu.itemId, pinMenu.name, pinMenu.cover)
        }

        Instantiator {
            model: backend.devices
            delegate: Controls.MenuItem {
                required property string itemId
                required property string name
                text: qsTr("Sync to %1").arg(name)
                checkable: true
                checked: (backend.syncKeys[itemId] ?? []).includes(pinMenu.key)
                onTriggered: backend.toggleSyncItem(itemId, pinMenu.kind, pinMenu.itemId, pinMenu.name,
                                                    pinMenu.cover)
            }
            onObjectAdded: (index, object) => pinMenu.insertItem(index + 4, object)  // after Play, Like, Add, Pin
            onObjectRemoved: (index, object) => pinMenu.removeItem(object)
        }

        Controls.MenuItem {
            visible: pinMenu.kind === "playlist" && backend.ownPlaylistIds.includes(pinMenu.itemId)
            height: visible ? implicitHeight : 0  // a hidden item still takes its height in a Menu
            text: qsTr("Delete Playlist…")
            icon.name: "edit-delete"
            onTriggered: root.deletePlaylist(pinMenu.itemId, pinMenu.name)
        }
    }

    Connections {
        target: root.pageStack
        function onPageRemoved(page) { page.destroy() }
    }

    Connections {
        target: backend
        function onConfiguredChanged() { root.showSection(backend.configured ? artistsPage : loginPage) }
        function onErrorOccurred(message) { root.showPassiveNotification(message, "long") }
        function onNotification(message) { root.showPassiveNotification(message) }
        function onPlaylistDeleted(id) {
            // Close its songs (detail pane, or the page of its pin).
            if (root.pageStack.items.some(page => page.pinKind === "playlist" && page.pinId === id))
                root.showSection(root.currentSection ?? playlistsPage)
        }
        function onSyncFinished(message) { root.showPassiveNotification(message, "long") }
        function onLibraryIdChanged() {
            // A pinned item is library-independent: keep it open.
            if (backend.configured && root.currentSection)
                root.showSection(root.currentSection)
        }
    }

    Connections {
        target: backend.devices
        function onCountChanged() {
            // The open device was unplugged.
            if (root.currentDevice && !backend.deviceInfo(root.currentDevice).name)
                root.showSection(artistsPage)
        }
    }

    Component.onCompleted: showSection(backend.configured ? artistsPage : loginPage)
}
