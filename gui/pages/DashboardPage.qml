import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "dashboardPage"

    function controllerDetail() {
        if (wayTouchApi.controllerState === "Capturing") return qsTr("Mouse is owned by Android. Press F1 to release it.")
        if (wayTouchApi.controllerRunning) return qsTr("Controller process is running.")
        return qsTr("Start the controller, then press F1 in the game to capture the mouse.")
    }

    function tapCount() {
        var count = 0
        var controls = wayTouchApi.profile && wayTouchApi.profile.controls ? wayTouchApi.profile.controls : []
        for (var i = 0; i < controls.length; ++i)
            if (controls[i].type === "tap") count += 1
        return count
    }

    function activeSchemeName() {
        var active = wayTouchApi.activeScheme
        for (var i = 0; i < wayTouchApi.schemes.length; ++i)
            if (wayTouchApi.schemes[i].id === active) return wayTouchApi.schemes[i].name
        return active
    }

    function deviceCount(role) {
        var profile = wayTouchApi.profile
        if (profile && profile.devices && profile.devices[role]) return profile.devices[role].length
        return 0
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
                title: qsTr("Dashboard")
                subtitle: qsTr("Session overview for the active control profile and the Android input bridge.")
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.gap
                StatCard {
                    label: qsTr("Controller")
                    value: window.controllerStateLabel()
                    detail: page.controllerDetail()
                    tone: wayTouchApi.controllerState === "Capturing" ? Theme.accent
                        : (wayTouchApi.controllerRunning ? Theme.amber : Theme.muted)
                }
                StatCard {
                    label: qsTr("Android bridge")
                    value: window.serverStateLabel()
                    detail: wayTouchApi.statusMessage
                    tone: wayTouchApi.serverReady ? Theme.good : Theme.amber
                }
                StatCard {
                    label: qsTr("Active profile")
                    value: wayTouchApi.profileName
                    detail: wayTouchApi.activeScheme.length > 0
                        ? qsTr("Scheme: %1").arg(page.activeSchemeName()) : qsTr("No control scheme")
                    tone: Theme.accent
                }
                StatCard {
                    label: qsTr("Controls")
                    value: (wayTouchApi.profile && wayTouchApi.profile.controls ? wayTouchApi.profile.controls.length : 0).toString()
                    detail: qsTr("%1 tap spots · %2 scheme(s)").arg(page.tapCount(), wayTouchApi.schemes.length)
                    tone: Theme.info
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Quick actions")
                subtitle: qsTr("Every action here drives the real controller, profile or Android service.")
                Flow {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: wayTouchApi.controllerRunning ? qsTr("Stop controller") : qsTr("Start controller")
                        tone: wayTouchApi.controllerRunning ? "danger" : "primary"
                        onClicked: {
                            if (wayTouchApi.controllerRunning) wayTouchApi.stopControl(false)
                            else wayTouchApi.startControl()
                        }
                    }
                    ActionButton {
                        text: qsTr("Open Controls Editor")
                        onClicked: window.openControlsEditor()
                    }
                    ActionButton {
                        text: qsTr("Save profile")
                        enabled: wayTouchApi.dirty
                        onClicked: wayTouchApi.saveProfile()
                    }
                    ActionButton {
                        text: qsTr("Validate profile")
                        onClicked: wayTouchApi.validateProfile()
                    }
                    ActionButton {
                        text: qsTr("Restart Android service")
                        onClicked: wayTouchApi.startAndroidServer()
                    }
                    ActionButton {
                        text: qsTr("Discover input devices")
                        tone: "ghost"
                        onClicked: wayTouchApi.discoverAndApplyInputDevices()
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Input guide")
                subtitle: qsTr("Default global shortcuts. F1/F2 and Ctrl+Alt+Esc are reserved and cannot be bound to controls.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.gap
                    Repeater {
                        model: [
                            { key: "F1", title: qsTr("Mouse capture"), detail: qsTr("Transfers the physical mouse between GNOME and Android. Releases all touches when turned off.") },
                            { key: "F2", title: qsTr("Aim lock"), detail: qsTr("Locks or unlocks camera Aim while the mouse is captured. Works in gamepad and touch-drag modes.") },
                            { key: "Ctrl + Alt + Esc", title: qsTr("Emergency stop"), detail: qsTr("Stops the controller and releases every grabbed keyboard, mouse and touch pointer.") }
                        ]
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 104
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: Theme.strokeSoft
                            ColumnLayout {
                                anchors.fill: parent
                                anchors.margins: 14
                                spacing: 4
                                Rectangle {
                                    height: 24
                                    width: keyLabel.implicitWidth + 18
                                    radius: 6
                                    color: Theme.panelAlt
                                    border.width: 1
                                    border.color: Theme.stroke
                                    Text {
                                        id: keyLabel
                                        anchors.centerIn: parent
                                        text: modelData.key
                                        color: Theme.accent
                                        font.family: Theme.mono
                                        font.pixelSize: Theme.fontSmall
                                        font.bold: true
                                    }
                                }
                                Text {
                                    text: modelData.title
                                    color: Theme.text
                                    font.pixelSize: Theme.fontBody
                                    font.bold: true
                                }
                                Text {
                                    text: modelData.detail
                                    color: Theme.muted
                                    font.pixelSize: Theme.fontSmall
                                    wrapMode: Text.WordWrap
                                    Layout.fillWidth: true
                                }
                            }
                        }
                    }
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.gap

                Card {
                    Layout.fillWidth: true
                    Layout.preferredWidth: 460
                    heading: qsTr("Current profile")

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        GridLayout {
                            Layout.fillWidth: true
                            columns: 2
                            columnSpacing: 16
                            rowSpacing: 6
                            Text { text: qsTr("File"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Text { text: wayTouchApi.profileName; color: Theme.text; font.pixelSize: Theme.fontSmall; elide: Text.ElideRight; Layout.fillWidth: true }
                            Text { text: qsTr("Game"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Text { text: wayTouchApi.profile.game ? wayTouchApi.profile.game : qsTr("Generic"); color: Theme.text; font.pixelSize: Theme.fontSmall }
                            Text { text: qsTr("Display"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Text {
                                text: wayTouchApi.profile.display
                                    ? qsTr("%1 × %2 · rotation %3").arg(wayTouchApi.profile.display.width, wayTouchApi.profile.display.height, wayTouchApi.profile.display.rotation || 0)
                                    : qsTr("Unknown")
                                color: Theme.text; font.pixelSize: Theme.fontSmall
                            }
                            Text { text: qsTr("Game controls"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Text {
                                text: wayTouchApi.gameControls.enabled ? qsTr("Enabled") : qsTr("Disabled")
                                color: wayTouchApi.gameControls.enabled ? Theme.good : Theme.amber
                                font.pixelSize: Theme.fontSmall
                            }
                            Text { text: qsTr("Input devices"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Text {
                                text: qsTr("%1 keyboard · %2 mouse").arg(page.deviceCount("keyboard"), page.deviceCount("mouse"))
                                color: Theme.text; font.pixelSize: Theme.fontSmall
                            }
                        }
                    }
                }

                Card {
                    Layout.fillWidth: true
                    heading: qsTr("Performance")

                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        Text {
                            text: qsTr("Input latency")
                            color: Theme.muted
                            font.pixelSize: Theme.fontSmall
                        }
                        Text {
                            text: wayTouchApi.latencySummary
                            color: Theme.text
                            font.family: Theme.mono
                            font.pixelSize: Theme.fontSmall
                            wrapMode: Text.WrapAnywhere
                            Layout.fillWidth: true
                        }
                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.strokeSoft }
                        Text {
                            text: qsTr("Idle wake-up runs at 60 Hz only while timed controls are active; the editor is unloaded while closed and status polling pauses while editing.")
                            color: Theme.muted
                            font.pixelSize: Theme.fontSmall
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Recent activity")
                subtitle: qsTr("Tail of the controller and Android bridge log.")

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 190
                    color: Theme.bgAlt
                    radius: Theme.radiusSmall
                    border.width: 1
                    border.color: Theme.strokeSoft
                    TextArea {
                        anchors.fill: parent
                        anchors.margins: 8
                        readOnly: true
                        color: Theme.muted
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        wrapMode: TextEdit.WrapAnywhere
                        text: {
                            var lines = wayTouchApi.logText.trim().split("\n")
                            return lines.slice(-10).join("\n")
                        }
                    }
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
