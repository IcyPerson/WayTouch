import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: toast
    property string message: ""
    property string tone: "info"
    property bool shown: false
    visible: opacity > 0.01
    opacity: 0
    height: 44
    width: Math.min(parent ? parent.width - 80 : 620, toastText.implicitWidth + 64)
    radius: 22
    color: Theme.panelAlt
    border.width: 1
    border.color: toast.tone === "danger" ? Theme.danger : (toast.tone === "success" ? Theme.good : Theme.accent)
    z: 700

    Behavior on opacity { NumberAnimation { duration: 160 } }

    function show(text, toneName) {
        if (!text)
            return
        message = text
        tone = toneName || "info"
        opacity = 1
        shown = true
        hideTimer.restart()
    }

    function dismiss() {
        opacity = 0
        shown = false
    }

    Timer {
        id: hideTimer
        interval: 3200
        onTriggered: toast.dismiss()
    }

    RowLayout {
        anchors.fill: parent
        anchors.leftMargin: 18
        anchors.rightMargin: 18
        spacing: 10
        Rectangle {
            width: 8
            height: 8
            radius: 4
            color: toast.tone === "danger" ? Theme.danger : (toast.tone === "success" ? Theme.good : Theme.accent)
        }
        Text {
            id: toastText
            text: toast.message
            color: Theme.text
            font.pixelSize: Theme.fontBody
            elide: Text.ElideRight
            maximumLineCount: 1
            Layout.fillWidth: true
        }
    }
    MouseArea {
        anchors.fill: parent
        onClicked: toast.dismiss()
    }
}
