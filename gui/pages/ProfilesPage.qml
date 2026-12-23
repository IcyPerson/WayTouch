import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "../components"

Item {
    id: page
    objectName: "profilesPage"
    property string selectedPath: ""
    property string newProfileName: ""
    property string filePath: ""
    property int restoreIndex: 0
    property var backupList: wayTouchApi.backups()

    function selectedEntry() {
        for (var i = 0; i < wayTouchApi.profiles.length; ++i)
            if (wayTouchApi.profiles[i].path === selectedPath) return wayTouchApi.profiles[i]
        return null
    }

    function ensureSelection() {
        var found = false
        for (var i = 0; i < wayTouchApi.profiles.length; ++i) {
            if (wayTouchApi.profiles[i].path === selectedPath) found = true
            if (wayTouchApi.profiles[i].active && selectedPath.length === 0) selectedPath = wayTouchApi.profiles[i].path
        }
        if (!found && wayTouchApi.profiles.length > 0) {
            var active = wayTouchApi.profiles.filter(function(item) { return item.active })
            selectedPath = active.length > 0 ? active[0].path : wayTouchApi.profiles[0].path
        }
    }

    Component.onCompleted: ensureSelection()
    Connections {
        target: wayTouchApi
        function onProfilesChanged() { page.ensureSelection() }
    }

    ConfirmDialog {
        id: deleteConfirm
        titleText: qsTr("Delete profile?")
        message: page.selectedEntry()
                 ? qsTr("Delete \"%1\"? The profile file is removed from the profiles folder.").arg(page.selectedEntry().name)
                 : ""
        confirmText: qsTr("Delete")
        onConfirmed: wayTouchApi.deleteProfile(page.selectedPath)
    }

    ConfirmDialog {
        id: resetConfirm
        titleText: qsTr("Reset active profile?")
        message: qsTr("The control layout is replaced by the shipped default template. Discovered input devices are kept. Unsaved edits are discarded.")
        confirmText: qsTr("Reset controls")
        tone: "danger"
        onConfirmed: wayTouchApi.resetProfile("")
    }

    FileDialog {
        id: importDialog
        title: qsTr("Import control profile")
        nameFilters: ["WayTouch profiles (*.json)", "All files (*)"]
        fileMode: FileDialog.OpenFile
        onAccepted: {
            page.filePath = String(selectedFile).replace(/^file:\/\//, "")
            wayTouchApi.importProfile(page.filePath)
        }
    }

    FileDialog {
        id: exportDialog
        title: qsTr("Export control profile")
        nameFilters: ["WayTouch profiles (*.json)"]
        fileMode: FileDialog.SaveFile
        onAccepted: {
            page.filePath = String(selectedFile).replace(/^file:\/\//, "")
            wayTouchApi.exportProfile(page.selectedPath.length > 0 ? page.selectedPath : wayTouchApi.profilePath, page.filePath)
        }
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
                title: qsTr("Control Profiles")
                subtitle: qsTr("Create, duplicate, import, export, back up and restore complete game control profiles.")
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Saved profiles")
                subtitle: qsTr("Select a profile to switch, duplicate, rename, export or delete it.")

                ColumnLayout {
                    Layout.fillWidth: true
                    spacing: 8

                    Repeater {
                        model: wayTouchApi.profiles
                        delegate: Rectangle {
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 58
                            radius: Theme.radiusSmall
                            color: page.selectedPath === modelData.path ? Theme.panelAlt : Theme.bgAlt
                            border.width: 1
                            border.color: page.selectedPath === modelData.path ? Theme.accent : Theme.strokeSoft

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 14
                                anchors.rightMargin: 12
                                spacing: 12
                                ColumnLayout {
                                    spacing: 1
                                    Layout.fillWidth: true
                                    RowLayout {
                                        spacing: 8
                                        Text {
                                            text: modelData.name
                                            color: Theme.text
                                            font.pixelSize: Theme.fontBody
                                            font.bold: true
                                        }
                                        Rectangle {
                                            visible: modelData.active
                                            height: 18
                                            width: activeText.implicitWidth + 14
                                            radius: 9
                                            color: Theme.alpha(Theme.accent, 0.16)
                                            border.width: 1
                                            border.color: Theme.accent
                                            Text {
                                                id: activeText
                                                anchors.centerIn: parent
                                                text: qsTr("ACTIVE")
                                                color: Theme.accent
                                                font.pixelSize: Theme.fontTiny
                                                font.bold: true
                                            }
                                        }
                                    }
                                    Text {
                                        text: qsTr("%1 · %2 · %3 controls · %4").arg(modelData.game.length > 0 ? modelData.game : qsTr("Generic"), modelData.scheme.length > 0 ? modelData.scheme : qsTr("Default"), modelData.controls, modelData.file)
                                        color: Theme.muted
                                        font.pixelSize: Theme.fontSmall
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                }
                                ActionButton {
                                    compact: true
                                    text: qsTr("Use")
                                    enabled: !modelData.active
                                    tone: "ghost"
                                    onClicked: wayTouchApi.loadProfile(modelData.path)
                                }
                            }
                            MouseArea {
                                anchors.fill: parent
                                z: -1
                                onClicked: page.selectedPath = modelData.path
                            }
                        }
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Manage selected profile")
                subtitle: page.selectedEntry() ? qsTr("Selected: %1").arg(page.selectedEntry().file) : qsTr("Select a profile above.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    TextField {
                        id: renameField
                        Layout.fillWidth: true
                        placeholderText: qsTr("New name for the selected profile")
                        color: Theme.text
                        placeholderTextColor: Theme.faint
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: renameField.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Rename")
                        enabled: page.selectedPath.length > 0 && renameField.text.trim().length > 0
                        onClicked: {
                            if (wayTouchApi.renameProfile(page.selectedPath, renameField.text)) {
                                renameField.text = ""
                            }
                        }
                    }
                    ActionButton {
                        text: qsTr("Duplicate")
                        enabled: page.selectedPath.length > 0 && renameField.text.trim().length > 0
                        onClicked: {
                            if (wayTouchApi.duplicateProfile(page.selectedPath, renameField.text)) {
                                renameField.text = ""
                            }
                        }
                    }
                    ActionButton {
                        text: qsTr("Delete")
                        tone: "danger"
                        enabled: page.selectedPath.length > 0 && !(page.selectedEntry() && page.selectedEntry().active) && page.selectedEntry() && page.selectedEntry().file !== "default.json"
                        onClicked: deleteConfirm.open()
                    }
                }
                Text {
                    text: qsTr("Deleting moves the profile out of the list immediately. The portable default.json template and the active profile are protected.")
                    color: Theme.faint
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Create a new profile")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    TextField {
                        id: newNameField
                        Layout.fillWidth: true
                        placeholderText: qsTr("Profile name (for example Free Fire)")
                        color: Theme.text
                        placeholderTextColor: Theme.faint
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: newNameField.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ComboBox {
                        id: templatePicker
                        Layout.preferredWidth: 230
                        model: [qsTr("Blank layout"), qsTr("Default template"), qsTr("Free Fire preset")]
                        currentIndex: 0
                    }
                    ActionButton {
                        text: qsTr("Create")
                        tone: "primary"
                        enabled: newNameField.text.trim().length > 0
                        onClicked: {
                            var templates = ["blank", "default", "free_fire"]
                            if (wayTouchApi.createProfile(newNameField.text, templates[templatePicker.currentIndex])) {
                                newNameField.text = ""
                            }
                        }
                    }
                }
                Text {
                    text: qsTr("The Free Fire preset maps WASD movement, Space jump, R reload, C crouch, Shift sprint, F interact, 1/2 weapons, left mouse fire and right mouse camera aim.")
                    color: Theme.muted
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Game detection")
                subtitle: qsTr("Associate the active profile with a real Android package (not a window title). Detection uses dumpsys activity on the connected Waydroid device.")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Auto-select profile by game package")
                    description: qsTr("Switches profiles when another mapped game is in the foreground; a running controller is stopped and its input released before the switch.")
                    checked: wayTouchApi.autoProfileDetection
                    onToggled: function(value) { wayTouchApi.setAutoProfileDetection(value) }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    TextField {
                        id: packageField
                        Layout.fillWidth: true
                        text: wayTouchApi.profileGamePackage
                        placeholderText: qsTr("com.example.game")
                        color: Theme.text
                        placeholderTextColor: Theme.faint
                        font.family: Theme.mono
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: packageField.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Apply package")
                        onClicked: wayTouchApi.setProfilePackage(packageField.text)
                    }
                    ActionButton {
                        text: qsTr("Detect now")
                        tone: "ghost"
                        onClicked: wayTouchApi.detectForegroundPackage()
                    }
                }
                Text {
                    text: qsTr("Free Fire package: com.dts.freefireth (Free Fire MAX: com.dts.freefiremax).")
                    color: Theme.faint
                    font.pixelSize: Theme.fontSmall
                    wrapMode: Text.WordWrap
                    Layout.fillWidth: true
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Import, export and backup")
                subtitle: qsTr("Profiles are portable JSON files. Backups stay inside the profile directory and never leave your computer.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    TextField {
                        id: pathField
                        Layout.fillWidth: true
                        text: page.filePath
                        placeholderText: qsTr("/path/to/profile.json")
                        color: Theme.text
                        placeholderTextColor: Theme.faint
                        onTextEdited: page.filePath = text
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: pathField.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Browse…")
                        tone: "ghost"
                        onClicked: importDialog.open()
                    }
                    ActionButton {
                        text: qsTr("Import")
                        enabled: page.filePath.length > 0
                        onClicked: wayTouchApi.importProfile(page.filePath)
                    }
                    ActionButton {
                        text: qsTr("Export selected")
                        tone: "ghost"
                        onClicked: exportDialog.open()
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: qsTr("Back up all profiles")
                        onClicked: {
                            var result = wayTouchApi.backupProfiles()
                            if (result.length > 0) {
                                page.filePath = result
                                page.backupList = wayTouchApi.backups()
                            }
                        }
                    }
                    ComboBox {
                        id: backupPicker
                        Layout.preferredWidth: 280
                        model: page.backupList.map(function(item) { return item.name + " (" + item.count + ")" })
                        currentIndex: page.restoreIndex
                        onActivated: function(index) { page.restoreIndex = index }
                    }
                    ActionButton {
                        text: qsTr("Restore backup")
                        tone: "ghost"
                        enabled: page.backupList.length > 0
                        onClicked: {
                            if (page.backupList[page.restoreIndex])
                                wayTouchApi.restoreBackup(page.backupList[page.restoreIndex].path)
                        }
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Reset active profile")
                subtitle: qsTr("Restores the shipped default control layout while keeping the discovered input devices.")

                ActionButton {
                    text: qsTr("Reset controls to default")
                    tone: "ghost"
                    onClicked: resetConfirm.open()
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
