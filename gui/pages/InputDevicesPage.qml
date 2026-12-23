import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "inputDevicesPage"
    property string keyboardText: ""
    property string mouseText: ""
    property string suppressText: ""

    function syncFromProfile() {
        var devices = wayTouchApi.profile && wayTouchApi.profile.devices ? wayTouchApi.profile.devices : {}
        keyboardText = (devices.keyboard || []).join("\n")
        mouseText = (devices.mouse || []).join("\n")
        suppressText = (devices.suppress || []).join("\n")
    }

    Component.onCompleted: syncFromProfile()
    Connections {
        target: wayTouchApi
        function onProfileChanged() { page.syncFromProfile() }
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
                title: qsTr("Input Devices")
                subtitle: qsTr("Choose stable /dev/input links for the keyboard and mouse WayTouch captures through evdev. Discovery fills these roles automatically.")
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Device discovery")
                subtitle: qsTr("Discovery prefers /dev/input/by-id and /dev/input/by-path links so paths survive replugging.")

                Flow {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: qsTr("Scan input devices")
                        tone: "ghost"
                        onClicked: wayTouchApi.scanInputDevices()
                    }
                    ActionButton {
                        text: qsTr("Discover & configure")
                        tone: "primary"
                        onClicked: wayTouchApi.discoverAndApplyInputDevices()
                    }
                    ActionButton {
                        text: qsTr("Test virtual mouse")
                        tone: "ghost"
                        onClicked: wayTouchApi.testVirtualMouse()
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 170
                    radius: Theme.radiusSmall
                    color: Theme.bgAlt
                    border.width: 1
                    border.color: Theme.strokeSoft
                    TextArea {
                        anchors.fill: parent
                        anchors.margins: 8
                        readOnly: true
                        text: wayTouchApi.deviceSummary
                        color: Theme.muted
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        wrapMode: TextEdit.WrapAnywhere
                    }
                }
            }

            GridLayout {
                Layout.fillWidth: true
                columns: 3
                columnSpacing: Theme.gap
                rowSpacing: Theme.gap

                Card {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    heading: qsTr("Keyboard devices")

                    TextArea {
                        id: keyboardArea
                        Layout.fillWidth: true
                        implicitHeight: 150
                        text: page.keyboardText
                        onTextChanged: page.keyboardText = text
                        color: Theme.text
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        placeholderText: qsTr("/dev/input/by-path/…-event-kbd")
                        placeholderTextColor: Theme.faint
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: keyboardArea.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Apply keyboard list")
                        compact: true
                        tone: "ghost"
                        onClicked: wayTouchApi.setDeviceList("keyboard", page.keyboardText)
                    }
                }

                Card {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    heading: qsTr("Mouse devices")

                    TextArea {
                        id: mouseArea
                        Layout.fillWidth: true
                        implicitHeight: 150
                        text: page.mouseText
                        onTextChanged: page.mouseText = text
                        color: Theme.text
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        placeholderText: qsTr("/dev/input/by-id/…-event-mouse")
                        placeholderTextColor: Theme.faint
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: mouseArea.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Apply mouse list")
                        compact: true
                        tone: "ghost"
                        onClicked: wayTouchApi.setDeviceList("mouse", page.mouseText)
                    }
                }

                Card {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignTop
                    heading: qsTr("Suppress-only devices")

                    TextArea {
                        id: suppressArea
                        Layout.fillWidth: true
                        implicitHeight: 150
                        text: page.suppressText
                        onTextChanged: page.suppressText = text
                        color: Theme.text
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        placeholderText: qsTr("Optional extra devices to grab without mapping")
                        placeholderTextColor: Theme.faint
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: suppressArea.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Apply suppress list")
                        compact: true
                        tone: "ghost"
                        onClicked: wayTouchApi.setDeviceList("suppress", page.suppressText)
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Permissions")
                subtitle: qsTr("WayTouch reads /dev/input through evdev and creates a virtual mouse through /dev/uinput. One-time setup is required.")

                Text {
                    text: qsTr("Run the input permission setup once, then log out and back in:\n\nbash scripts/setup-input-permissions.sh\n\nCheck readiness with: bash scripts/doctor.sh --runtime")
                    color: Theme.muted
                    font.family: Theme.mono
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
