import QtQuick
import QtQuick.Layouts
import "."

ColumnLayout {
    property string title: ""
    property string subtitle: ""
    spacing: 4

    Text {
        text: title
        color: Theme.text
        font.pixelSize: Theme.fontHero
        font.bold: true
    }
    Text {
        visible: subtitle.length > 0
        text: subtitle
        color: Theme.muted
        font.pixelSize: Theme.fontBody
        wrapMode: Text.WordWrap
        Layout.fillWidth: true
    }
}
