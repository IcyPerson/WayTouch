import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "."

RowLayout {
    id: row
    property string label: ""
    property string description: ""
    property string placeholder: ""
    property alias text: field.text
    property bool monospace: false
    signal accepted()
    spacing: 12
    Layout.fillWidth: true

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 2
        Text {
            text: row.label
            color: Theme.text
            font.pixelSize: Theme.fontBody
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }
        Text {
            visible: row.description.length > 0
            text: row.description
            color: Theme.muted
            font.pixelSize: Theme.fontSmall
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
        }
    }
    TextField {
        id: field
        Layout.preferredWidth: 260
        placeholderText: row.placeholder
        font.family: row.monospace ? Theme.mono : field.font.family
        font.pixelSize: Theme.fontBody
        color: Theme.text
        selectByMouse: true
        onAccepted: row.accepted()
        background: Rectangle {
            radius: Theme.radiusSmall
            color: Theme.bgAlt
            border.width: 1
            border.color: field.activeFocus ? Theme.accent : Theme.stroke
        }
    }
}
