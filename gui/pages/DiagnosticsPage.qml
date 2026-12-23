import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "diagnosticsPage"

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
                title: qsTr("Diagnostics")
                subtitle: qsTr("Live log, latency statistics and profile validation. Diagnostics never include the IPC token.")
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Checks")

                Flow {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: qsTr("Validate profile")
                        tone: "primary"
                        onClicked: wayTouchApi.validateProfile()
                    }
                    ActionButton {
                        text: qsTr("Build / verify project")
                        tone: "ghost"
                        onClicked: wayTouchApi.buildProject()
                    }
                    ActionButton {
                        text: qsTr("Test virtual mouse")
                        tone: "ghost"
                        onClicked: wayTouchApi.testVirtualMouse()
                    }
                    ActionButton {
                        text: qsTr("Open project folder")
                        tone: "ghost"
                        onClicked: wayTouchApi.openProjectFolder()
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Diagnostic summary")

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 190
                    radius: Theme.radiusSmall
                    color: Theme.bgAlt
                    border.width: 1
                    border.color: Theme.strokeSoft
                    TextArea {
                        anchors.fill: parent
                        anchors.margins: 8
                        readOnly: true
                        text: wayTouchApi.diagnosticsSummary
                        color: Theme.text
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        wrapMode: TextEdit.WrapAnywhere
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Controller and bridge log")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Latency: %1").arg(wayTouchApi.latencySummary)
                        color: Theme.accent
                        font.family: Theme.mono
                        font.pixelSize: Theme.fontSmall
                        elide: Text.ElideMiddle
                    }
                    ActionButton {
                        text: qsTr("Clear log")
                        compact: true
                        tone: "ghost"
                        onClicked: wayTouchApi.clearLog()
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    implicitHeight: 320
                    radius: Theme.radiusSmall
                    color: Theme.bgAlt
                    border.width: 1
                    border.color: Theme.strokeSoft
                    ScrollView {
                        anchors.fill: parent
                        anchors.margins: 6
                        clip: true
                        TextArea {
                            id: logArea
                            readOnly: true
                            text: wayTouchApi.logText
                            color: Theme.muted
                            font.family: Theme.mono
                            font.pixelSize: Theme.fontSmall
                            wrapMode: TextEdit.WrapAnywhere
                            onTextChanged: {
                                cursorPosition = length
                            }
                        }
                    }
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
