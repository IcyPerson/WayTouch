import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "."

Dialog {
    id: dialog
    property string titleText: ""
    property string message: ""
    property string confirmText: qsTr("Confirm")
    property string cancelText: qsTr("Cancel")
    property string tone: "danger"
    signal confirmed()

    function ask(title, body, actionLabel, toneName) {
        titleText = title
        message = body
        confirmText = actionLabel || qsTr("Confirm")
        tone = toneName || "danger"
        open()
    }

    modal: true
    anchors.centerIn: Overlay.overlay
    width: 480
    padding: 0
    closePolicy: Popup.CloseOnEscape

    background: Rectangle {
        color: Theme.panel
        radius: Theme.radius
        border.width: 1
        border.color: dialog.tone === "danger" ? Theme.alpha(Theme.danger, 0.7) : Theme.stroke
    }

    contentItem: Item {
        implicitWidth: 480
        implicitHeight: column.implicitHeight + 44
        ColumnLayout {
            id: column
            anchors.fill: parent
            anchors.margins: 22
            spacing: 12
            Text {
                text: dialog.titleText
                color: Theme.text
                font.pixelSize: Theme.fontTitle
                font.bold: true
                Layout.fillWidth: true
            }
            Text {
                text: dialog.message
                color: Theme.muted
                font.pixelSize: Theme.fontBody
                wrapMode: Text.WordWrap
                Layout.fillWidth: true
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 10
                Item { Layout.fillWidth: true }
                ActionButton {
                    text: dialog.cancelText
                    tone: "ghost"
                    onClicked: dialog.reject()
                }
                ActionButton {
                    text: dialog.confirmText
                    tone: dialog.tone
                    onClicked: {
                        dialog.confirmed()
                        dialog.accept()
                    }
                }
            }
        }
    }
}
