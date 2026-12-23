import QtQuick
import QtQuick.Layouts
import "."

Rectangle {
    id: card
    property string heading: ""
    property string subtitle: ""
    property color accentColor: Theme.accent
    property alias spacing: body.spacing
    color: Theme.panel
    radius: Theme.radius
    border.width: 1
    border.color: Theme.stroke
    implicitHeight: body.implicitHeight
                    + (header.visible ? header.implicitHeight + 24 : 12)
                    + (header.visible ? 20 : 28)

    default property alias content: body.data

    ColumnLayout {
        id: header
        visible: card.heading.length > 0
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        anchors.topMargin: 14
        spacing: 3

        RowLayout {
            spacing: 10
            Rectangle {
                width: 3
                height: 16
                radius: 2
                color: card.accentColor
            }
            Text {
                text: card.heading
                color: Theme.text
                font.pixelSize: Theme.fontTitle
                font.bold: true
                Layout.fillWidth: true
            }
        }
        Text {
            visible: card.subtitle.length > 0
            text: card.subtitle
            color: Theme.muted
            font.pixelSize: Theme.fontSmall
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
            Layout.leftMargin: 13
        }
    }

    ColumnLayout {
        id: body
        spacing: 10
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: header.visible ? header.bottom : parent.top
        anchors.leftMargin: 16
        anchors.rightMargin: 16
        anchors.topMargin: header.visible ? 10 : 14
    }
}
