import QtQuick
import QtQuick.Controls as Controls
import org.kde.kirigami as Kirigami

Kirigami.Page {
    title: qsTr("Connect to Navidrome")

    Kirigami.FormLayout {
        anchors.centerIn: parent

        Controls.TextField {
            id: url
            Kirigami.FormData.label: qsTr("Server URL:")
            placeholderText: "https://music.example.com"
            focus: true
        }
        Controls.TextField {
            id: username
            Kirigami.FormData.label: qsTr("Username:")
        }
        Kirigami.PasswordField {
            id: password
            Kirigami.FormData.label: qsTr("Password:")
            onAccepted: connectButton.clicked()
        }
        Controls.Button {
            id: connectButton
            text: qsTr("Connect")
            icon.name: "network-connect"
            enabled: !backend.busy && url.text && username.text && password.text
            onClicked: backend.login(url.text, username.text, password.text)
        }
        Controls.BusyIndicator {
            visible: backend.busy
            running: visible
        }
    }
}
