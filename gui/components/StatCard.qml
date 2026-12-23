import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: stat
    property string label: ""
    property string value: ""
    property string detail: ""
    property color tone: Theme.accent
    Layout.fillWidth: true
    implicitHeight: 86
    color: Theme.panel
    radius: Theme.radius
    border.width: 1
    border.color: Theme.stroke

    Rectangle {
        width: 4
        height: parent.height - 24
        radius: 2
        color: stat.tone
        anchors.left: parent.left
        anchors.leftMargin: 12
        anchors.verticalCenter: parent.verticalCenter
    }
    ColumnLayout {
        anchors.left: parent.left
        anchors.leftMargin: 28
        anchors.right: parent.right
        anchors.rightMargin: 12
        anchors.verticalCenter: parent.verticalCenter
        spacing: 2
        Text {
            text: stat.label
            color: Theme.muted
            font.pixelSize: Theme.fontSmall
        }
        Text {
            text: stat.value
            color: Theme.text
            font.pixelSize: Theme.fontTitle
            font.bold: true
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
        Text {
            visible: stat.detail.length > 0
            text: stat.detail
            color: Theme.faint
            font.pixelSize: Theme.fontSmall
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
    }
}
