import QtQuick
import QtQuick.Controls
import "."

Button {
    id: button
    property string tone: "default"
    property bool compact: false
    property string tooltip: ""
    implicitHeight: compact ? 32 : 38
    implicitWidth: Math.max(compact ? 76 : 110, Math.round(text.length * font.pixelSize * 0.62) + 34)
    font.pixelSize: Theme.fontBody
    font.bold: tone === "primary" || tone === "danger"
    focusPolicy: Qt.StrongFocus
    hoverEnabled: true
    opacity: enabled ? 1.0 : 0.55
    leftPadding: 14
    rightPadding: 14
    topPadding: compact ? 4 : 8
    bottomPadding: compact ? 4 : 8
    palette.buttonText: tone === "danger" ? "#ffffff" : (tone === "primary" ? "#05201d" : Theme.text)

    ToolTip.visible: hovered && tooltip.length > 0
    ToolTip.text: tooltip
    ToolTip.delay: 550

    background: Rectangle {
        radius: Theme.radiusSmall
        color: {
            if (!button.enabled) return Theme.alpha(Theme.panelAlt, 0.6)
            if (button.tone === "primary") return button.down ? Qt.lighter(Theme.accent, 0.95) : Theme.accent
            if (button.tone === "danger") return button.down ? Qt.lighter(Theme.danger, 1.1) : Theme.danger
            if (button.tone === "ghost") return button.hovered ? Theme.alpha(Theme.panelHover, 0.8) : "transparent"
            return button.down ? Theme.panelAlt : (button.hovered ? Theme.panelHover : Theme.panelAlt)
        }
        border.width: button.activeFocus ? 2 : (button.tone === "ghost" ? 0 : 1)
        border.color: button.activeFocus ? Theme.accent : (button.tone === "primary" ? "transparent" : Theme.stroke)
    }
}
