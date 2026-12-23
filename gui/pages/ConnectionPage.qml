import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "connectionPage"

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
                title: qsTr("Android / Waydroid Connection")
                subtitle: qsTr("WayTouch reaches Android through ADB port forwards and authenticated loopback channels.")
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme.gap
                StatCard {
                    label: qsTr("Bridge state")
                    value: window.serverStateLabel()
                    detail: wayTouchApi.serverReady ? qsTr("All IPC channels answered the authenticated probe.") : qsTr("The bridge is not ready yet.")
                    tone: wayTouchApi.serverReady ? Theme.good : Theme.amber
                }
                StatCard {
                    label: qsTr("Android mouse")
                    value: wayTouchApi.profile && wayTouchApi.profile.mouse && wayTouchApi.profile.mouse.enabled ? qsTr("Enabled") : qsTr("Disabled")
                    detail: qsTr("Relative pointer, buttons and scroll (WTM3).")
                    tone: Theme.info
                }
                StatCard {
                    label: qsTr("Mouse capture")
                    value: wayTouchApi.cameraLocked ? qsTr("Aim locked") : (wayTouchApi.controllerState === "Capturing" ? qsTr("Captured") : qsTr("Released"))
                    detail: qsTr("F1 toggles capture, F2 toggles Aim.")
                    tone: wayTouchApi.controllerState === "Capturing" ? Theme.accent : Theme.muted
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Connection steps")

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8
                    Repeater {
                        model: [
                            { step: "1", text: qsTr("Start Waydroid and connect ADB:\nwaydroid status · waydroid adb connect · adb devices -l") },
                            { step: "2", text: qsTr("Install the Android editor APK with ./scripts/install-android-editor.sh (included in the AppImage workflow).") },
                            { step: "3", text: qsTr("Start or restart the Android service with the button below; it forwards ports 27183–27186 and stores a per-session IPC token.") },
                            { step: "4", text: qsTr("Open the game in Waydroid, start the controller here, then press F1 to capture the mouse.") }
                        ]
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            spacing: 12
                            Rectangle {
                                width: 26
                                height: 26
                                radius: 13
                                color: Theme.accentSoft
                                border.width: 1
                                border.color: Theme.accent
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.step
                                    color: Theme.accent
                                    font.pixelSize: Theme.fontSmall
                                    font.bold: true
                                }
                            }
                            Text {
                                text: modelData.text
                                color: Theme.text
                                font.pixelSize: Theme.fontBody
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                            }
                        }
                    }
                    RowLayout {
                        spacing: 10
                        ActionButton {
                            text: qsTr("Start / restart Android service")
                            tone: "primary"
                            onClicked: wayTouchApi.startAndroidServer()
                        }
                        ActionButton {
                            text: qsTr("Refresh status")
                            tone: "ghost"
                            onClicked: wayTouchApi.refreshServerStatus()
                        }
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("IPC channels")
                subtitle: qsTr("Each channel is loopback-only, ADB-forwarded and authenticated with the per-session token.")

                GridLayout {
                    Layout.fillWidth: true
                    columns: 3
                    columnSpacing: 18
                    rowSpacing: 8
                    Repeater {
                        model: [
                            { port: "27183", name: qsTr("Touch stream (WTCH v2)"), detail: qsTr("Multi-touch frames, sequence-checked ACK frames.") },
                            { port: "27184", name: qsTr("Layout sync"), detail: qsTr("Revision-guarded layout snapshots shared with the Android editor.") },
                            { port: "27185", name: qsTr("Cursor overlay"), detail: qsTr("Custom Android cursor position and visibility.") },
                            { port: "27186", name: qsTr("Android mouse (WTM3)"), detail: qsTr("Relative motion, buttons and scroll forwarded by the Rust host.") }
                        ]
                        delegate: RowLayout {
                            required property var modelData
                            Layout.fillWidth: true
                            Layout.minimumWidth: 300
                            spacing: 12
                            Rectangle {
                                width: 58
                                height: 28
                                radius: 6
                                color: Theme.bgAlt
                                border.width: 1
                                border.color: Theme.stroke
                                Text {
                                    anchors.centerIn: parent
                                    text: modelData.port
                                    color: Theme.accent
                                    font.family: Theme.mono
                                    font.pixelSize: Theme.fontSmall
                                }
                            }
                            ColumnLayout {
                                Layout.fillWidth: true
                                spacing: 0
                                Text { text: modelData.name; color: Theme.text; font.pixelSize: Theme.fontBody }
                                Text { text: modelData.detail; color: Theme.muted; font.pixelSize: Theme.fontSmall; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                            }
                        }
                    }
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
