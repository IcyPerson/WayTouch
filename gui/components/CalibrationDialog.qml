import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Dialog {
    id: dialog
    property string gameName: qsTr("Free Fire")
    signal requestLiveScreen(bool enabled)

    modal: true
    anchors.centerIn: Overlay.overlay
    width: 620
    padding: 0
    closePolicy: Popup.CloseOnEscape
    title: qsTr("Calibration workflow — %1").arg(gameName)

    background: Rectangle {
        color: Theme.panel
        radius: Theme.radius
        border.width: 1
        border.color: Theme.stroke
    }

    contentItem: Item {
        implicitWidth: 620
        implicitHeight: column.implicitHeight + 48
        ColumnLayout {
            id: column
            anchors.fill: parent
            anchors.margins: 24
            spacing: 12

            Text {
                Layout.fillWidth: true
                color: Theme.text
                font.pixelSize: Theme.fontTitle
                font.bold: true
                text: qsTr("Calibration workflow — %1").arg(dialog.gameName)
            }
            Text {
                Layout.fillWidth: true
                color: Theme.muted
                font.pixelSize: Theme.fontBody
                wrapMode: Text.WordWrap
                text: qsTr("1. Start Waydroid, open the game and run scripts/start-server.sh.\n2. Sync the display size and rotation from Android so the canvas matches the real game.\n3. Show the game screen (one-shot capture or live screen) and keep it visible while dragging.\n4. Move and resize each control onto the real in-game button; the touch anchor is the control centre.\n5. Bind keys, save, close the editor and test in the game with F1 (mouse capture) and F2 (Aim lock).\nReserved keys: F1, F2, Ctrl, Alt and Esc.")
            }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.strokeSoft
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 2
                columnSpacing: 16
                rowSpacing: 6
                Text { text: qsTr("Profile display"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                Text {
                    color: Theme.text
                    font.family: Theme.mono
                    font.pixelSize: Theme.fontSmall
                    text: wayTouchApi.profile && wayTouchApi.profile.display
                          ? wayTouchApi.profile.display.width + " × " + wayTouchApi.profile.display.height
                            + " · " + qsTr("rotation") + " " + (wayTouchApi.profile.display.rotation || 0)
                          : qsTr("Unknown")
                }
                Text { text: qsTr("Screen source"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                Text {
                    color: wayTouchApi.screenPreviewEnabled ? Theme.accent : (wayTouchApi.screenCapturePath.length > 0 ? Theme.good : Theme.faint)
                    font.pixelSize: Theme.fontSmall
                    text: wayTouchApi.screenPreviewEnabled
                          ? qsTr("Live screen preview active")
                          : (wayTouchApi.screenCapturePath.length > 0 ? qsTr("Last captured snapshot") : qsTr("No game screen captured yet"))
                }
            }

            Flow {
                Layout.fillWidth: true
                spacing: 10
                ActionButton {
                    text: qsTr("Sync display from Android")
                    tone: "primary"
                    tooltip: qsTr("Read the live display size and rotation from the Android service")
                    onClicked: wayTouchApi.syncDisplayFromAndroid()
                }
                ActionButton {
                    text: qsTr("Capture screen")
                    tone: "ghost"
                    onClicked: wayTouchApi.captureAndroidScreen()
                }
                ActionButton {
                    text: wayTouchApi.screenPreviewEnabled ? qsTr("Stop live screen") : qsTr("Start live screen")
                    tone: wayTouchApi.screenPreviewEnabled ? "danger" : "ghost"
                    onClicked: dialog.requestLiveScreen(!wayTouchApi.screenPreviewEnabled)
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: qsTr("Close")
                    tone: "ghost"
                    onClicked: dialog.close()
                }
            }
        }
    }
}
