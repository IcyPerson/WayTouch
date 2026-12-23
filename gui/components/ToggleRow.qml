import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "."

RowLayout {
    id: row
    property string label: ""
    property string description: ""
    property alias checked: control.checked
    property string objectNameValue: ""
    signal toggled(bool value)
    spacing: 12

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
    Switch {
        id: control
        objectName: row.objectNameValue
        onToggled: row.toggled(checked)
    }
}
