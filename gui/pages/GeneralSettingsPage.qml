import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "generalSettingsPage"

    function setting(key, fallback) {
        var value = wayTouchApi.uiSetting(key, fallback)
        return value === undefined || value === null ? fallback : value
    }

    ScrollView {
        id: scroll
        anchors.fill: parent
        anchors.leftMargin: 24
        anchors.rightMargin: 8
        anchors.topMargin: 20
        contentWidth: availableWidth
        clip: true

        ColumnLayout {
            width: scroll.availableWidth - 12
            spacing: Theme.gap

            SectionHeader {
                title: qsTr("General Settings")
                subtitle: qsTr("Language, storage locations, editor preferences and maintenance actions.")
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Language and appearance")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Right-to-left interface")
                    description: qsTr("Active when the system language is Persian (fa). Override one session with WAYTOUCH_UI_LANG.")
                    checked: wayTouchApi.uiRightToLeft
                    enabled: false
                }
                Text {
                    text: qsTr("WayTouch ships in English and Persian and follows the system locale automatically. The desktop interface uses one dark theme with a persistent sidebar and toolbar.")
                    color: Theme.muted
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Storage locations")
                subtitle: qsTr("Profiles stay editable outside the read-only AppImage.")

                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 16
                    rowSpacing: 8
                    Text { text: qsTr("Active profile"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: wayTouchApi.profilePath; color: Theme.text; font.family: Theme.mono; font.pixelSize: Theme.fontSmall; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                    Text { text: qsTr("Profiles folder"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: wayTouchApi.profilePath.replace(/[\\/][^\\/]*$/, ""); color: Theme.text; font.family: Theme.mono; font.pixelSize: Theme.fontSmall; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                    Text { text: qsTr("UI settings"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: "~/.config/waytouch/ui.json"; color: Theme.text; font.family: Theme.mono; font.pixelSize: Theme.fontSmall; Layout.fillWidth: true }
                    Text { text: qsTr("Runtime state"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: "~/.local/state/waytouch/"; color: Theme.text; font.family: Theme.mono; font.pixelSize: Theme.fontSmall; Layout.fillWidth: true }
                }
                ActionButton {
                    text: qsTr("Open project folder")
                    tone: "ghost"
                    onClicked: wayTouchApi.openProjectFolder()
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Controls Editor preferences")
                subtitle: qsTr("Stored in the UI settings file and applied the next time the editor opens.")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Show grid")
                    checked: page.setting("editor_show_grid", true)
                    onToggled: function(value) { wayTouchApi.setUiSetting("editor_show_grid", value) }
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Snap to grid")
                    checked: page.setting("editor_snap", true)
                    onToggled: function(value) { wayTouchApi.setUiSetting("editor_snap", value) }
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Show control hints")
                    description: qsTr("Draw tooltips, gesture paths and key labels on the editor canvas.")
                    checked: page.setting("editor_hints", true)
                    onToggled: function(value) { wayTouchApi.setUiSetting("editor_hints", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Grid step")
                    description: qsTr("Normalized snap spacing (0.025 is 48 px on a 1920 px display).")
                    from: 0.01
                    to: 0.1
                    stepSize: 0.005
                    decimals: 3
                    value: page.setting("editor_grid", 0.025)
                    onEdited: function(value) { wayTouchApi.setUiSetting("editor_grid", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Default control opacity")
                    from: 0.1
                    to: 1.0
                    stepSize: 0.05
                    value: page.setting("editor_default_opacity", 0.6)
                    onEdited: function(value) { wayTouchApi.setUiSetting("editor_default_opacity", value) }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Application updates")
                subtitle: qsTr("Runtime components are downloaded from official GitHub Releases into a versioned user directory; the AppImage mount is never modified.")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Check for updates automatically")
                    description: qsTr("Runs at startup in the background. Previously verified releases remain available offline.")
                    checked: wayTouchApi.autoUpdateCheck
                    onToggled: function(value) { wayTouchApi.setAutoUpdateCheck(value) }
                }
                GridLayout {
                    Layout.fillWidth: true
                    columns: 2
                    columnSpacing: 16
                    rowSpacing: 8
                    Text { text: qsTr("Runtime version"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: (wayTouchApi.runtimeVersion || qsTr("none")) + " (" + (wayTouchApi.runtimeSource || "none") + ")"; color: Theme.text; font.family: Theme.mono; font.pixelSize: Theme.fontSmall; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                    Text { text: qsTr("Active host"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: wayTouchApi.runtimeHostPath; color: Theme.text; font.family: Theme.mono; font.pixelSize: Theme.fontSmall; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true }
                    Text { text: qsTr("Update status"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text { text: wayTouchApi.runtimeMessage; color: Theme.text; font.pixelSize: Theme.fontSmall; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                }
                ActionButton {
                    text: wayTouchApi.updateInProgress ? qsTr("Checking for updates…") : qsTr("Check for updates now")
                    enabled: !wayTouchApi.updateInProgress
                    tone: "primary"
                    onClicked: wayTouchApi.checkForUpdates()
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Maintenance")

                Flow {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: qsTr("Build / verify project")
                        tone: "ghost"
                        onClicked: wayTouchApi.buildProject()
                    }
                    ActionButton {
                        text: qsTr("Validate active profile")
                        tone: "ghost"
                        onClicked: wayTouchApi.validateProfile()
                    }
                    ActionButton {
                        text: qsTr("Save profile")
                        enabled: wayTouchApi.dirty
                        tone: "primary"
                        onClicked: wayTouchApi.saveProfile()
                    }
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
