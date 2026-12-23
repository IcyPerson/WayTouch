import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtQuick.Window
import "components"
import "pages"

ApplicationWindow {
    id: window
    objectName: "wayTouchWindow"
    width: 1380
    height: 880
    minimumWidth: 1120
    minimumHeight: 740
    visible: true
    title: "WayTouch"
    color: Theme.bg

    Material.theme: Material.Dark
    Material.accent: Theme.accent
    Material.primary: Theme.panelAlt
    Material.background: Theme.bg

    property int sectionIndex: 0
    property bool editorActive: false
    property string editorProfilePath: ""

    property var sectionItems: [
        { id: "dashboard", label: qsTr("Dashboard"), icon: "◉" },
        { id: "controls", label: qsTr("Game Controls"), icon: "✦" },
        { id: "profiles", label: qsTr("Control Profiles"), icon: "▤" },
        { id: "devices", label: qsTr("Input Devices"), icon: "⌨" },
        { id: "mouse", label: qsTr("Mouse Settings"), icon: "◎" },
        { id: "connection", label: qsTr("Android / Waydroid"), icon: "⇄" },
        { id: "diagnostics", label: qsTr("Diagnostics"), icon: "◈" },
        { id: "settings", label: qsTr("General Settings"), icon: "≡" }
    ]

    function heroTitle() {
        const state = wayTouchApi.controllerState
        if (state === "Capturing") return qsTr("Input capture active")
        if (state === "Checking") return qsTr("Checking Android connection…")
        if (state === "Starting") return qsTr("Starting controller…")
        if (state === "Stopping") return qsTr("Cancelling / releasing…")
        return qsTr("Ready when you are")
    }

    // Controller/server states are internal English identifiers compared in
    // Python; they are translated for display only, here.
    function controllerStateLabel() {
        const state = wayTouchApi.controllerState
        if (state === "Stopped") return qsTr("Stopped")
        if (state === "Starting") return qsTr("Starting")
        if (state === "Capturing") return qsTr("Capturing")
        if (state === "Checking") return qsTr("Checking")
        if (state === "Connected") return qsTr("Connected")
        if (state === "Reconnecting") return qsTr("Reconnecting")
        if (state === "Stopping") return qsTr("Stopping")
        return state
    }

    function serverStateLabel() {
        const state = wayTouchApi.serverState
        if (state === "Checking") return qsTr("Checking")
        if (state === "ANDROID READY") return qsTr("ANDROID READY")
        if (state === "ADB OFFLINE") return qsTr("ADB OFFLINE")
        if (state === "ANDROID SERVER NOT READY") return qsTr("ANDROID SERVER NOT READY")
        if (state === "MOUSE CHANNEL OFFLINE") return qsTr("MOUSE CHANNEL OFFLINE")
        if (state === "TCP CHANNEL OFFLINE") return qsTr("TCP CHANNEL OFFLINE")
        if (state === "LAYOUT CHANNEL OFFLINE") return qsTr("LAYOUT CHANNEL OFFLINE")
        if (state === "ADB CONNECT FAILED") return qsTr("ADB CONNECT FAILED")
        if (state === "SERVER START FAILED") return qsTr("SERVER START FAILED")
        return state
    }

    function openControlsEditor() {
        editorProfilePath = wayTouchApi.profilePath
        editorActive = true
    }

    function closeControlsEditor() {
        editorActive = false
    }

    onEditorActiveChanged: wayTouchApi.setEditorOpen(editorActive)

    function selectSection(id) {
        for (let i = 0; i < sectionItems.length; ++i) {
            if (sectionItems[i].id === id) {
                sectionIndex = i
                return
            }
        }
    }

    onClosing: function(close) {
        if (wayTouchApi.controllerRunning) {
            close.accepted = false
            wayTouchApi.stopForQuit()
        }
    }

    // ------------------------------------------------------------------
    // Sidebar
    // ------------------------------------------------------------------
    Rectangle {
        id: sidebar
        objectName: "sidebar"
        width: 236
        anchors.left: parent.left
        anchors.top: parent.top
        anchors.bottom: parent.bottom
        color: Theme.bgAlt
        border.width: 0

        Rectangle {
            anchors.right: parent.right
            width: 1
            height: parent.height
            color: Theme.strokeSoft
        }

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: 16
            spacing: 6

            RowLayout {
                Layout.fillWidth: true
                Layout.topMargin: 6
                Layout.bottomMargin: 14
                spacing: 10
                Rectangle {
                    width: 38
                    height: 38
                    radius: 10
                    color: Theme.accentSoft
                    border.width: 1
                    border.color: Theme.accent
                    Text {
                        anchors.centerIn: parent
                        text: "W"
                        color: Theme.accent
                        font.pixelSize: 20
                        font.bold: true
                    }
                }
                ColumnLayout {
                    spacing: 0
                    Text {
                        text: "WayTouch"
                        color: Theme.text
                        font.pixelSize: 18
                        font.bold: true
                    }
                    Text {
                        text: qsTr("Game Controls")
                        color: Theme.muted
                        font.pixelSize: Theme.fontSmall
                    }
                }
            }

            Repeater {
                model: window.sectionItems
                delegate: Rectangle {
                    required property var modelData
                    required property int index
                    objectName: "navItem-" + modelData.id
                    Layout.fillWidth: true
                    height: 42
                    radius: 8
                    color: window.sectionIndex === index ? Theme.panelAlt : (navMouse.containsMouse ? Theme.alpha(Theme.panelHover, 0.55) : "transparent")
                    border.width: window.sectionIndex === index ? 1 : 0
                    border.color: Theme.stroke

                    Rectangle {
                        visible: window.sectionIndex === index
                        width: 3
                        height: 20
                        radius: 2
                        color: Theme.accent
                        anchors.left: parent.left
                        anchors.leftMargin: 3
                        anchors.verticalCenter: parent.verticalCenter
                    }
                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 14
                        anchors.rightMargin: 10
                        spacing: 12
                        Text {
                            text: modelData.icon
                            color: window.sectionIndex === index ? Theme.accent : Theme.muted
                            font.pixelSize: 16
                        }
                        Text {
                            text: modelData.label
                            color: window.sectionIndex === index ? Theme.text : Theme.muted
                            font.pixelSize: Theme.fontBody
                            font.bold: window.sectionIndex === index
                            Layout.fillWidth: true
                            elide: Text.ElideRight
                        }
                    }
                    MouseArea {
                        id: navMouse
                        anchors.fill: parent
                        hoverEnabled: true
                        cursorShape: Qt.PointingHandCursor
                        onClicked: window.sectionIndex = index
                    }
                }
            }

            Item { Layout.fillHeight: true }

            Rectangle {
                Layout.fillWidth: true
                height: 1
                color: Theme.strokeSoft
            }
            RowLayout {
                Layout.fillWidth: true
                spacing: 8
                Rectangle {
                    width: 8
                    height: 8
                    radius: 4
                    color: wayTouchApi.serverReady ? Theme.good : (wayTouchApi.serverState === "Checking" ? Theme.amber : Theme.danger)
                }
                Text {
                    text: window.serverStateLabel()
                    color: Theme.muted
                    font.pixelSize: Theme.fontSmall
                    elide: Text.ElideRight
                    Layout.fillWidth: true
                }
            }
            Text {
                text: qsTr("v2.4 · schema %1").arg(wayTouchApi.profile && wayTouchApi.profile.schema_version ? wayTouchApi.profile.schema_version : 2)
                color: Theme.faint
                font.pixelSize: Theme.fontTiny
            }
        }
    }

    // ------------------------------------------------------------------
    // Top toolbar
    // ------------------------------------------------------------------
    Rectangle {
        id: topbar
        anchors.left: sidebar.right
        anchors.right: parent.right
        anchors.top: parent.top
        height: 68
        color: Theme.bgAlt
        border.width: 0

        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.strokeSoft
        }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 24
            anchors.rightMargin: 24
            spacing: 14

            ColumnLayout {
                spacing: 1
                Text {
                    objectName: "heroTitleLabel"
                    text: window.heroTitle()
                    color: Theme.text
                    font.pixelSize: 19
                    font.bold: true
                }
                Text {
                    text: wayTouchApi.profileName + (wayTouchApi.dirty ? qsTr(" · unsaved changes") : "")
                    color: wayTouchApi.dirty ? Theme.amber : Theme.muted
                    font.pixelSize: Theme.fontSmall
                }
            }

            Item { Layout.fillWidth: true }

            Rectangle {
                objectName: "cameraLockedBanner"
                visible: wayTouchApi.cameraLocked
                height: 30
                width: aimRow.implicitWidth + 22
                radius: 15
                color: Theme.alpha(Theme.amber, 0.16)
                border.width: 1
                border.color: Theme.amber
                RowLayout {
                    id: aimRow
                    anchors.centerIn: parent
                    spacing: 6
                    Text {
                        text: "◎"
                        color: Theme.amber
                        font.pixelSize: 14
                    }
                    Text {
                        text: qsTr("Aim locked · press F2 again to unlock")
                        color: Theme.amber
                        font.pixelSize: Theme.fontSmall
                        font.bold: true
                    }
                }
            }

            Rectangle {
                height: 30
                width: serverRow.implicitWidth + 22
                radius: 15
                color: wayTouchApi.serverReady ? Theme.alpha(Theme.good, 0.12) : Theme.alpha(Theme.amber, 0.12)
                border.width: 1
                border.color: wayTouchApi.serverReady ? Theme.alpha(Theme.good, 0.55) : Theme.alpha(Theme.amber, 0.55)
                RowLayout {
                    id: serverRow
                    anchors.centerIn: parent
                    spacing: 6
                    Rectangle {
                        width: 7
                        height: 7
                        radius: 4
                        color: wayTouchApi.serverReady ? Theme.good : Theme.amber
                    }
                    Text {
                        text: window.serverStateLabel()
                        color: wayTouchApi.serverReady ? Theme.good : Theme.amber
                        font.pixelSize: Theme.fontSmall
                        font.bold: true
                    }
                }
            }

            Rectangle {
                height: 30
                width: ctrlRow.implicitWidth + 22
                radius: 15
                color: Theme.panelAlt
                border.width: 1
                border.color: Theme.stroke
                RowLayout {
                    id: ctrlRow
                    anchors.centerIn: parent
                    spacing: 6
                    Rectangle {
                        width: 7
                        height: 7
                        radius: 4
                        color: wayTouchApi.controllerState === "Capturing" ? Theme.accent
                             : (wayTouchApi.controllerRunning ? Theme.amber : Theme.faint)
                    }
                    Text {
                        text: window.controllerStateLabel()
                        color: Theme.text
                        font.pixelSize: Theme.fontSmall
                    }
                }
            }

            ActionButton {
                objectName: "editorButton"
                text: qsTr("Controls Editor")
                tone: "ghost"
                tooltip: qsTr("Open the full-screen Controls Editor")
                onClicked: window.openControlsEditor()
            }
            ActionButton {
                objectName: "startStopButton"
                text: wayTouchApi.controllerRunning ? qsTr("Stop") : qsTr("Start")
                tone: wayTouchApi.controllerRunning ? "danger" : "primary"
                tooltip: qsTr("Start or stop the Rust input controller")
                onClicked: {
                    if (wayTouchApi.controllerRunning) wayTouchApi.stopControl(false)
                    else wayTouchApi.startControl()
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Active page
    // ------------------------------------------------------------------
    StackLayout {
        id: pageStack
        objectName: "pageStack"
        anchors.left: sidebar.right
        anchors.right: parent.right
        anchors.top: topbar.bottom
        anchors.bottom: statusbar.top
        currentIndex: window.sectionIndex

        DashboardPage { }
        GameControlsPage { }
        ProfilesPage { }
        InputDevicesPage { }
        MouseSettingsPage { }
        ConnectionPage { }
        DiagnosticsPage { }
        GeneralSettingsPage { }
    }

    // ------------------------------------------------------------------
    // Status bar
    // ------------------------------------------------------------------
    Rectangle {
        id: statusbar
        anchors.left: sidebar.right
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 30
        color: Theme.bgAlt
        Rectangle {
            anchors.top: parent.top
            width: parent.width
            height: 1
            color: Theme.strokeSoft
        }
        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 20
            anchors.rightMargin: 20
            spacing: 16
            Text {
                objectName: "statusMessageLabel"
                text: wayTouchApi.statusMessage
                color: Theme.muted
                font.pixelSize: Theme.fontSmall
                elide: Text.ElideRight
                Layout.fillWidth: true
            }
            Text {
                text: wayTouchApi.latencySummary
                color: Theme.faint
                font.pixelSize: Theme.fontSmall
                elide: Text.ElideMiddle
                Layout.maximumWidth: 460
            }
        }
    }

    // Global toast notifications for backend status changes.
    Toast {
        id: toast
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottom: parent.bottom
        anchors.bottomMargin: 46
    }
    property string lastToastMessage: ""
    Connections {
        target: wayTouchApi
        function onStatusMessageChanged() {
            var message = wayTouchApi.statusMessage
            if (message.length === 0 || message === window.lastToastMessage)
                return
            window.lastToastMessage = message
            var tone = "info"
            if (/fail|error|invalid|blocked|offline|conflict/i.test(message))
                tone = "danger"
            else if (/saved|created|deleted|duplicated|exported|imported|restored|reset|captured|passed|selected|applied|enabled|stopped/i.test(message))
                tone = "success"
            toast.show(message, tone)
        }
    }

    // ------------------------------------------------------------------
    // Full-screen Controls Editor (lazy: unloaded while closed)
    // ------------------------------------------------------------------
    Loader {
        id: editorLoader
        objectName: "editorLoader"
        anchors.fill: parent
        active: window.editorActive
        visible: window.editorActive
        z: 100
        source: "pages/ControlsEditor.qml"
        onLoaded: {
            item.profilePath = Qt.binding(function() { return window.editorProfilePath })
            item.requestClose.connect(function() { window.closeControlsEditor() })
        }
    }
}
