pragma Singleton
import QtQuick

QtObject {
    readonly property color bg: "#0b1220"
    readonly property color bgAlt: "#0e1828"
    readonly property color panel: "#111a28"
    readonly property color panelAlt: "#172335"
    readonly property color panelHover: "#1d2c40"
    readonly property color stroke: "#29394e"
    readonly property color strokeSoft: "#1f2e42"
    readonly property color text: "#f0f5fb"
    readonly property color muted: "#9baec2"
    readonly property color faint: "#6d8097"
    readonly property color accent: "#43d6c2"
    readonly property color accentDark: "#177f78"
    readonly property color accentSoft: "#133c3b"
    readonly property color amber: "#e8b34b"
    readonly property color danger: "#e25c5c"
    readonly property color dangerSoft: "#3a1d22"
    readonly property color good: "#52d6a2"
    readonly property color info: "#62a8ff"
    readonly property int radius: 10
    readonly property int radiusSmall: 6
    readonly property int gap: 12
    readonly property int gapLarge: 20
    readonly property int pad: 16
    readonly property int fontTiny: 10
    readonly property int fontSmall: 11
    readonly property int fontBody: 13
    readonly property int fontTitle: 16
    readonly property int fontHero: 24
    readonly property string mono: "monospace"

    // Independent WayTouch icon glyph set (no third-party artwork).
    readonly property var icons: ({
        "dashboard": "◉", "controls": "✦", "profiles": "▤", "devices": "⌨",
        "mouse": "◎", "connection": "⇄", "diagnostics": "◈", "settings": "≡",
        "tap": "●", "repeat_tap": "⟳", "dpad": "✥", "aim": "◎", "swipe": "↗",
        "zoom": "⇱", "macro": "▶", "save": "▣", "undo": "↶", "redo": "↷",
        "reset": "↺", "delete": "✕", "duplicate": "⧉", "grid": "▦",
        "snap": "⌗", "hints": "◌", "capture": "▣", "preview": "▷",
        "live": "◉", "zoomIn": "＋", "zoomOut": "－", "fit": "⤢",
        "warning": "!", "success": "✓", "info": "i"
    })

    function icon(name) {
        return icons[name] !== undefined ? icons[name] : "•"
    }

    function alpha(color, value) {
        return Qt.rgba(color.r, color.g, color.b, value)
    }
}
