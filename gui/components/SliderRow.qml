import QtQuick
import QtQuick.Layouts
import QtQuick.Controls
import "."

RowLayout {
    id: row
    property string label: ""
    property string description: ""
    property string unit: ""
    property real value: 0
    property real from: 0
    property real to: 1
    property real stepSize: 0.01
    property int decimals: 2
    signal edited(real value)
    spacing: 12
    Layout.fillWidth: true

    function format(v) {
        return decimals === 0 ? Math.round(v).toString() + unit : v.toFixed(decimals) + unit
    }

    onValueChanged: {
        if (!slider.pressed && Math.abs(slider.value - value) > 0.000001) {
            slider.value = value
        }
    }

    ColumnLayout {
        Layout.fillWidth: true
        Layout.preferredWidth: 240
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
    Slider {
        id: slider
        Layout.preferredWidth: 220
        Layout.minimumWidth: 120
        from: row.from
        to: row.to
        stepSize: row.stepSize
        value: row.value
        onPressedChanged: {
            if (!pressed) {
                row.edited(slider.value)
            }
        }
    }
    Text {
        Layout.preferredWidth: 78
        horizontalAlignment: Text.AlignRight
        color: Theme.accent
        font.pixelSize: Theme.fontBody
        font.family: Theme.mono
        text: row.format(slider.value)
    }
}
