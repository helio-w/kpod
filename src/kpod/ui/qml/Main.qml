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

    // Columns take half the content area: at most two panes are visible while
    // drilling down; narrow windows fall back to a single column.
    pageStack.defaultColumnWidth: Math.max(Kirigami.Units.gridUnit * 16, Math.floor(pageStack.width / 2))

    // Pages are created here with a visual parent: Kirigami's push(Component)
    // parents them to a QtObject, which logs "Created graphical object was not
    // placed in the graphics scene". We own them, so destroy them on removal.
    function pushPage(component, properties) {
        return pageStack.push(component.createObject(pageStack, properties ?? {}))
    }

    // Show a section list, with an empty detail pane next to it if relevant.
    function showSection(component) {
        currentSection = component
        pageStack.clear()
        const page = pushPage(component)
        if (page.selectionHint) {
            pushPage(emptyPage, { text: page.selectionHint, iconName: page.selectionIcon })
            pageStack.currentIndex = 0
        }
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
            position: Controls.ToolBar.Footer

            contentItem: RowLayout {
                spacing: Kirigami.Units.smallSpacing

                Controls.ComboBox {
                    Layout.fillWidth: true
                    visible: backend.libraries.length > 1
                    flat: true
                    textRole: "name"
                    valueRole: "id"
                    model: [{ id: "", name: qsTr("All libraries") }].concat(backend.libraries)
                    currentIndex: Math.max(0, indexOfValue(backend.libraryId))
                    onActivated: backend.setLibrary(currentValue)
                    Controls.ToolTip.text: qsTr("Library")
                    Controls.ToolTip.visible: hovered
                    Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
                Item {
                    Layout.fillWidth: true
                    visible: backend.libraries.length <= 1
                }
                Controls.ToolButton {
                    icon.name: "view-refresh"
                    text: qsTr("Refresh")
                    display: Controls.AbstractButton.IconOnly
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
                    onClicked: backend.logout()
                    Controls.ToolTip.text: text
                    Controls.ToolTip.visible: hovered
                    Controls.ToolTip.delay: Kirigami.Units.toolTipDelay
                }
            }
        }

        actions: [
            Kirigami.Action {
                text: qsTr("Artists")
                icon.name: "view-media-artist"
                checkable: true
                checked: root.currentSection === artistsPage
                onTriggered: root.showSection(artistsPage)
            },
            Kirigami.Action {
                text: qsTr("Albums")
                icon.name: "view-media-album-cover"
                checkable: true
                checked: root.currentSection === albumsPage
                onTriggered: root.showSection(albumsPage)
            },
            Kirigami.Action {
                text: qsTr("Songs")
                icon.name: "view-media-track"
                checkable: true
                checked: root.currentSection === songsPage
                onTriggered: root.showSection(songsPage)
            },
            Kirigami.Action {
                text: qsTr("Playlists")
                icon.name: "view-media-playlist"
                checkable: true
                checked: root.currentSection === playlistsPage
                onTriggered: root.showSection(playlistsPage)
            }
        ]
    }

    Component { id: loginPage; LoginPage {} }
    Component { id: emptyPage; EmptyPage {} }
    Component { id: artistsPage; ArtistsPage {} }
    Component { id: albumsPage; AlbumsPage { title: qsTr("Albums"); model: backend.albums } }
    Component { id: songsPage; SongsPage { title: qsTr("Songs"); model: backend.songs } }
    Component { id: playlistsPage; PlaylistsPage {} }

    Connections {
        target: root.pageStack
        function onPageRemoved(page) { page.destroy() }
    }

    Connections {
        target: backend
        function onConfiguredChanged() { root.showSection(backend.configured ? artistsPage : loginPage) }
        function onErrorOccurred(message) { root.showPassiveNotification(message, "long") }
        function onLibraryIdChanged() { if (backend.configured) root.showSection(root.currentSection) }
    }

    Component.onCompleted: showSection(backend.configured ? artistsPage : loginPage)
}
