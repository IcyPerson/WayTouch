import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "."

RowLayout {
    id: row
    property string label: ""
    property string description: ""
    property var options: []
    property int currentIndex: 0
    signal selected(int index)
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
    ComboBox {
        Layout.preferredWidth: 240
        model: row.options
        currentIndex: row.currentIndex
        onActivated: function(index) { row.selected(index) }
    }
}
