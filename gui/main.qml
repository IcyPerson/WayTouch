import QtQuick
import QtQuick.Controls
import QtQuick.Controls.Material
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Effects

ApplicationWindow {
    id: window
    width: 1440
    height: 920
    minimumWidth: 1120
    minimumHeight: 760
    visible: true
    title: "WayTouch"
    color: "#0a111b"

    Material.theme: Material.Dark
    Material.accent: Material.Cyan
    Material.primary: Material.Cyan
    Material.background: "#111b28"

    // One unified page. The section strip scrolls this single column;
    // controller, Android and profile controls always live in the
    // persistent command bar above, never on a separate page.
    property int sectionIndex: 0

    function syncProfilePicker() {
        let selected = -1
        for (let i = 0; i < wayTouchApi.profileFiles.length; ++i) {
            if (wayTouchApi.profileFiles[i].path === wayTouchApi.profilePath)
                selected = i
        }
        if (selected >= 0 && profilePicker.currentIndex !== selected)
            profilePicker.currentIndex = selected
    }

    property var sectionItems: [
        { title: qsTr("Status"), icon: "◈" },
        { title: qsTr("Mouse & camera"), icon: "⌖" },
        { title: qsTr("Touch layout"), icon: "▦" },
        { title: qsTr("Input devices"), icon: "⌨" },
        { title: qsTr("Diagnostics"), icon: "⌁" }
    ]

    function sectionItem(i) {
        switch (i) {
            case 0: return sectionStatus
            case 1: return sectionMouse
            case 2: return sectionLayout
            case 3: return sectionDevices
            case 4: return sectionDiag
        }
        return sectionStatus
    }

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

    component GlassPanel: Rectangle {
        objectName: "glassPanel"
        radius: 20
        color: "#d9162433"
        border.width: 1
        border.color: "#35485d"
        antialiasing: true
        // Rectangle does not inherit its children's implicit size. Without
        // this, ColumnLayout treats most cards as zero-height and they overlap.
        implicitWidth: 280
        implicitHeight: children.length > 0
                       ? Math.max(80, children[0].implicitHeight + 36)
                       : 80
    }

    component Eyebrow: Label {
        color: "#8fa7be"
        font.pixelSize: 11
        font.weight: Font.DemiBold
        font.letterSpacing: 1.5
    }

    component SectionHeading: ColumnLayout {
        property string heading: ""
        property string detail: ""
        spacing: 4
        Label {
            text: parent.heading
            color: "#f1f6fb"
            font.pixelSize: 20
            font.weight: Font.DemiBold
            Layout.fillWidth: true
        }
        Label {
            text: parent.detail
            color: "#8298ad"
            font.pixelSize: 11
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Rectangle {
            Layout.fillWidth: true
            Layout.topMargin: 6
            height: 1
            color: "#283c50"
        }
    }

    component UnifiedSection: ColumnLayout {
        objectName: "unifiedSection"
        spacing: 12
    }

    component StatusDot: Rectangle {
        property color dotColor: "#52d6a2"
        width: 9
        height: 9
        radius: 5
        color: dotColor
        antialiasing: true
    }

    component DevicePathEditor: ColumnLayout {
        property string heading
        property string role
        property string paths
        Layout.fillWidth: true
        spacing: 7
        Label { text: parent.heading; color: "#dfeaf2"; font.pixelSize: 13; font.weight: Font.DemiBold }
        TextArea {
            id: editor
            Layout.fillWidth: true
            implicitHeight: 82
            wrapMode: TextEdit.NoWrap
            selectByMouse: true
            text: parent.paths
            placeholderText: "/dev/input/by-id/…"
            background: Rectangle {
                radius: 10
                color: "#aa0c1722"
                border.color: "#3b5267"
            }
        }
        Button {
            text: qsTr("Apply %1").arg(parent.heading)
            flat: true
            onClicked: wayTouchApi.setDeviceList(parent.role, editor.text)
        }
    }

    background: Item {
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#09111d" }
                GradientStop { position: 0.52; color: "#101a29" }
                GradientStop { position: 1.0; color: "#0a111b" }
            }
        }

        Rectangle {
            id: glowA
            x: -160
            y: -210
            width: 600
            height: 600
            radius: 300
            opacity: 0.30
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#195f83" }
                GradientStop { position: 0.58; color: "#15334f" }
                GradientStop { position: 1.0; color: "#00121e00" }
            }
            layer.enabled: true
            layer.effect: MultiEffect {
                blurEnabled: true
                blur: 0.92
                blurMax: 96
                autoPaddingEnabled: false
            }
        }
        Rectangle {
            id: glowB
            anchors.right: parent.right
            anchors.bottom: parent.bottom
            anchors.rightMargin: -180
            anchors.bottomMargin: -230
            width: 640
            height: 640
            radius: 320
            opacity: 0.22
            gradient: Gradient {
                GradientStop { position: 0.0; color: "#176e69" }
                GradientStop { position: 0.62; color: "#153a4a" }
                GradientStop { position: 1.0; color: "#00121e00" }
            }
            layer.enabled: true
            layer.effect: MultiEffect {
                blurEnabled: true
                blur: 0.95
                blurMax: 110
                autoPaddingEnabled: false
            }
        }
    }

    ColumnLayout {
        anchors.fill: parent
        anchors.margins: 18
        spacing: 14
        // Right-to-left locales (for example Persian) mirror the whole
        // workspace layout; text direction itself is handled per string.
        LayoutMirroring.enabled: wayTouchApi.uiRightToLeft
        LayoutMirroring.childrenInherit: true

        // Unified command bar: controller, Android bridge and profile
        // controls in one persistent place.
        GlassPanel {
            id: commandBar
            Layout.fillWidth: true
            color: "#d9101926"

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 16
                spacing: 10

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 12

                    Rectangle {
                        width: 40
                        height: 40
                        radius: 13
                        color: "#1c3849"
                        border.color: "#47758a"
                        Text {
                            anchors.centerIn: parent
                            text: "W"
                            color: "#9ee5d7"
                            font.pixelSize: 23
                            font.weight: Font.Bold
                        }
                    }
                    ColumnLayout {
                        spacing: 1
                        Label {
                            text: "WAYTOUCH"
                            color: "#edf5fb"
                            font.pixelSize: 14
                            font.weight: Font.Bold
                            font.letterSpacing: 1.6
                        }
                        Label {
                            objectName: "heroTitleLabel"
                            text: window.heroTitle()
                            color: "#8298ad"
                            font.pixelSize: 11
                        }
                    }

                    Item { Layout.fillWidth: true }

                    ComboBox {
                        id: profilePicker
                        Layout.preferredWidth: 190
                        textRole: "name"
                        model: wayTouchApi.profileFiles
                        currentIndex: {
                            let idx = -1
                            for (let i = 0; i < wayTouchApi.profileFiles.length; ++i) {
                                if (wayTouchApi.profileFiles[i].path === wayTouchApi.profilePath) idx = i
                            }
                            return idx
                        }
                        onActivated: function(index) {
                            if (index >= 0 && index < wayTouchApi.profileFiles.length) {
                                const loaded = wayTouchApi.loadProfile(wayTouchApi.profileFiles[index].path)
                                if (!loaded)
                                    Qt.callLater(window.syncProfilePicker)
                            }
                        }
                    }
                    Label {
                        text: wayTouchApi.profileName
                        color: "#8198ad"
                        font.pixelSize: 10
                    }
                    Button {
                        text: qsTr("Open")
                        flat: true
                        onClicked: openDialog.open()
                    }
                    Button {
                        text: qsTr("Save")
                        highlighted: wayTouchApi.dirty
                        onClicked: wayTouchApi.saveProfile()
                    }
                    Button {
                        text: qsTr("Save as")
                        flat: true
                        onClicked: saveDialog.open()
                    }
                }

                Rectangle {
                    Layout.fillWidth: true
                    height: 1
                    color: "#2b4052"
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10

                    Button {
                        text: wayTouchApi.controllerRunning ? qsTr("Stop controller") : qsTr("Start controller")
                        icon.name: wayTouchApi.controllerRunning ? "media-playback-stop" : "media-playback-start"
                        highlighted: !wayTouchApi.controllerRunning
                        enabled: wayTouchApi.controllerRunning || wayTouchApi.serverReady
                        onClicked: wayTouchApi.controllerRunning
                                  ? wayTouchApi.stopControl(false)
                                  : wayTouchApi.startControl()
                    }
                    RowLayout {
                        spacing: 7
                        StatusDot { dotColor: wayTouchApi.controllerRunning ? "#5bd6a3" : "#7f91a4" }
                        Label {
                            text: window.controllerStateLabel().toUpperCase()
                            color: wayTouchApi.controllerRunning ? "#89dfba" : "#9aabba"
                            font.pixelSize: 10
                            font.weight: Font.Bold
                            font.letterSpacing: 1.1
                        }
                    }

                    Rectangle {
                        Layout.preferredWidth: 1
                        Layout.preferredHeight: 22
                        Layout.alignment: Qt.AlignVCenter
                        color: "#3b5668"
                    }

                    RowLayout {
                        spacing: 7
                        StatusDot { dotColor: wayTouchApi.serverReady ? "#5bd6a3" : "#d99c55" }
                        Label {
                            text: wayTouchApi.serverReady ? qsTr("ANDROID READY") : qsTr("ANDROID OFFLINE")
                            color: wayTouchApi.serverReady ? "#8ce4be" : "#e8bd78"
                            font.pixelSize: 10
                            font.weight: Font.Bold
                            font.letterSpacing: 1.1
                        }
                    }
                    Label {
                        text: window.serverStateLabel()
                        color: "#a9bccd"
                        font.pixelSize: 10
                        elide: Text.ElideRight
                        Layout.preferredWidth: 280
                    }
                    Button {
                        text: qsTr("Refresh")
                        flat: true
                        onClicked: wayTouchApi.refreshServerStatus()
                    }
                    Button {
                        text: qsTr("Start / restart Android")
                        flat: true
                        enabled: !wayTouchApi.controllerRunning
                        onClicked: wayTouchApi.startAndroidServer()
                    }
                    Button {
                        text: qsTr("Build / verify")
                        flat: true
                        enabled: !wayTouchApi.controllerRunning
                        onClicked: wayTouchApi.buildProject()
                    }

                    Item { Layout.fillWidth: true }
                }

                Rectangle {
                    id: cameraLockedBanner
                    objectName: "cameraLockedBanner"
                    visible: wayTouchApi.cameraLocked
                    Layout.fillWidth: true
                    Layout.preferredHeight: visible ? 46 : 0
                    radius: 11
                    color: "#332c1b"
                    border.width: visible ? 1 : 0
                    border.color: "#9b713b"

                    RowLayout {
                        anchors.fill: parent
                        anchors.leftMargin: 13
                        anchors.rightMargin: 13
                        spacing: 10

                        StatusDot { dotColor: "#e9ae58" }
                        Label {
                            text: qsTr("AIM LOCKED")
                            color: "#f0c27e"
                            font.pixelSize: 10
                            font.weight: Font.Bold
                            font.letterSpacing: 1.0
                        }
                        Label {
                            text: qsTr("Camera Aim is locked. Press F2 again to unlock. F1 releases mouse capture.")
                            color: "#e1cba9"
                            font.pixelSize: 11
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }
                }
            }
        }

        // Section strip: jumps within the single unified page.
        GlassPanel {
            Layout.fillWidth: true
            color: "#c80e1723"

            RowLayout {
                anchors.fill: parent
                anchors.margins: 10
                spacing: 8

                Repeater {
                    model: window.sectionItems
                    delegate: Button {
                        required property var modelData
                        required property int index
                        checkable: true
                        checked: window.sectionIndex === index
                        flat: true
                        onClicked: {
                            window.sectionIndex = index
                            contentScroll.scrollToSection(index)
                        }
                        background: Rectangle {
                            radius: 11
                            color: checked ? "#263c4a" : (parent.hovered ? "#1b2b3a" : "transparent")
                            border.width: checked ? 1 : 0
                            border.color: "#466579"
                        }
                        contentItem: Label {
                            text: modelData.icon + "  " + modelData.title
                            color: checked ? "#f1f8fc" : "#9caec0"
                            font.pixelSize: 12
                            font.weight: checked ? Font.DemiBold : Font.Normal
                            horizontalAlignment: Text.AlignHCenter
                            verticalAlignment: Text.AlignVCenter
                        }
                    }
                }

                Item { Layout.fillWidth: true }
                Label {
                    text: qsTr("One page · Emergency stop: Ctrl + Alt + Esc")
                    color: "#637b91"
                    font.pixelSize: 10
                }
            }
        }

        // Unified workspace: every section lives in this one scrollable column.
        GlassPanel {
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#c80e1723"

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 23
                spacing: 14

                Flickable {
                    id: contentScroll
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true
                    contentWidth: width
                    contentHeight: contentColumn.implicitHeight + 10
                    ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

                    function scrollToSection(i) {
                        const target = window.sectionItem(i)
                        if (!target)
                            return
                        const maxY = Math.max(0, contentHeight - height)
                        contentY = Math.max(0, Math.min(target.y - 12, maxY))
                    }

                    ColumnLayout {
                        id: contentColumn
                        width: parent.width
                        spacing: 24

                        // ===== SECTION: STATUS =====
                        UnifiedSection {
                            id: sectionStatus
                            Layout.fillWidth: true

                            SectionHeading {
                                heading: qsTr("Status")
                                detail: qsTr("Controller, Android bridge and profile health. Start and stop the controller from the command bar above at any time.")
                            }

                            GridLayout {
                                Layout.fillWidth: true
                                columns: width > 850 ? 3 : 1
                                columnSpacing: 12
                                rowSpacing: 12

                                GlassPanel {
                                    Layout.fillWidth: true
                                    implicitHeight: 110
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 15
                                        spacing: 7
                                        Eyebrow { text: qsTr("ANDROID BRIDGE") }
                                        Label {
                                            text: window.serverStateLabel()
                                            color: wayTouchApi.serverReady ? "#84e0b9" : "#e6b66d"
                                            font.pixelSize: 16
                                            font.weight: Font.DemiBold
                                            wrapMode: Text.WordWrap
                                        }
                                        Label { text: "ADB · WTCH v2 · TCP 27183"; color: "#8299ad"; font.pixelSize: 10 }
                                    }
                                }
                                GlassPanel {
                                    Layout.fillWidth: true
                                    implicitHeight: 110
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 15
                                        spacing: 7
                                        Eyebrow { text: qsTr("TOUCH ENGINE") }
                                        Label { text: qsTr("10 pointers"); color: "#eaf3f8"; font.pixelSize: 17; font.weight: Font.DemiBold }
                                        Label { text: qsTr("Multi-touch · WASD · action bindings"); color: "#8299ad"; font.pixelSize: 10 }
                                    }
                                }
                                GlassPanel {
                                    Layout.fillWidth: true
                                    implicitHeight: 110
                                    ColumnLayout {
                                        anchors.fill: parent
                                        anchors.margins: 15
                                        spacing: 7
                                        Eyebrow { text: qsTr("MOUSE ENGINE") }
                                        Label {
                                            text: !wayTouchApi.profile.mouse.enabled ? qsTr("Forwarding disabled") :
                                                  wayTouchApi.profile.mouse.look.mode === "touch_drag" ? qsTr("Touch Drag camera") : qsTr("Native relative mouse")
                                            color: "#eaf3f8"; font.pixelSize: 17; font.weight: Font.DemiBold
                                        }
                                        Label {
                                            text: qsTr("Camera lock: F2 · Mouse-button mapping: always enabled")
                                            color: "#8299ad"; font.pixelSize: 10
                                        }
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                implicitHeight: 120
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 17
                                    spacing: 8
                                    Eyebrow { text: qsTr("SAFETY") }
                                    Label {
                                        text: qsTr("Exclusive input capture is active only while the controller runs.")
                                        color: "#e1edf5"
                                        font.pixelSize: 13
                                        font.weight: Font.Medium
                                    }
                                    Label {
                                        text: qsTr("GNOME will not receive captured keyboard, mouse or selected touchpad events. Emergency stop: Ctrl + Alt + Esc. Closing this app also terminates the controller.")
                                        color: "#91a6ba"
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }

                            Label {
                                text: wayTouchApi.statusMessage
                                color: "#8fa9bd"
                                wrapMode: Text.WordWrap
                                Layout.fillWidth: true
                                font.pixelSize: 11
                            }
                        }

                        // ===== SECTION: MOUSE & CAMERA =====
                        UnifiedSection {
                            id: sectionMouse
                            Layout.fillWidth: true

                            SectionHeading {
                                heading: qsTr("Mouse & camera")
                                detail: qsTr("Choose how the camera receives motion, then configure Aim and pointer visibility.")
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                color: "#d11b303e"
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 17
                                    spacing: 11
                                    Eyebrow { text: qsTr("START HERE · RECOMMENDED PRESETS") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: 10
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 3
                                            Label { text: qsTr("Mobile shooter"); color: "#f2f7fb"; font.pixelSize: 14; font.weight: Font.DemiBold }
                                            Label {
                                                text: qsTr("Press F2 while mouse capture is active to lock/unlock camera Aim. Mouse-button-to-touch mapping stays enabled.")
                                                color: "#9bb0c3"; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                            }
                                        }
                                        Button {
                                            text: qsTr("Use recommended")
                                            highlighted: wayTouchApi.profile.mouse.look.mode !== "touch_drag"
                                            enabled: !wayTouchApi.controllerRunning
                                            onClicked: wayTouchApi.setMousePreset("mobile_shooter")
                                        }
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#354b60" }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 3
                                            Label { text: qsTr("Native relative mouse"); color: "#e8f0f6"; font.pixelSize: 13; font.weight: Font.Medium }
                                            Label {
                                                text: qsTr("For games that explicitly capture raw relative mouse input. This is not a touch-camera fallback.")
                                                color: "#8da3b8"; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                            }
                                        }
                                        Button {
                                            text: qsTr("Use native")
                                            flat: true
                                            enabled: !wayTouchApi.controllerRunning
                                            onClicked: wayTouchApi.setMousePreset("native_relative")
                                        }
                                    }
                                    Label {
                                        text: wayTouchApi.controllerRunning
                                              ? qsTr("Stop the controller before changing mouse presets.")
                                              : qsTr("Preset changes are saved with the selected profile. Fine-tune sensitivity below.")
                                        color: "#80d8bd"; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                    }
                                    Label {
                                        text: qsTr("Start with the host mouse free. F1 captures/releases mouse input; F2 locks/unlocks camera Aim while captured. Mouse-button mappings stay enabled. F3 has no WayTouch hotkey action.")
                                        color: "#8fa5ba"; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 13
                                    RowLayout {
                                        Layout.fillWidth: true
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Label { text: qsTr("Native mouse forwarding"); color: "#edf4f9"; font.pixelSize: 14; font.weight: Font.Medium }
                                            Label { text: qsTr("Create the virtual evdev mouse and forward relative movement."); color: "#8da3b8"; font.pixelSize: 11; wrapMode: Text.WordWrap }
                                        }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.enabled
                                            onToggled: wayTouchApi.setValue("mouse.enabled", checked)
                                        }
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Label { text: qsTr("Native mouse buttons"); color: "#edf4f9"; font.pixelSize: 14 }
                                            Label { text: qsTr("Forward left, right, middle, side and extra button transitions."); color: "#8da3b8"; font.pixelSize: 11; wrapMode: Text.WordWrap }
                                        }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.native_buttons
                                            onToggled: wayTouchApi.setValue("mouse.native_buttons", checked)
                                        }
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Label { text: qsTr("Mouse Look"); color: "#edf4f9"; font.pixelSize: 14 }
                                            Label {
                                                text: wayTouchApi.profile.mouse.look.mode === "touch_drag"
                                                      ? qsTr("Mouse motion becomes a virtual Android finger; this works with touch-based mobile game cameras.")
                                                      : qsTr("Mouse motion is injected through Android InputManager as SOURCE_MOUSE. The game must support native Android mouse input.")
                                                color: "#8da3b8"; font.pixelSize: 11; wrapMode: Text.WordWrap
                                            }
                                        }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.look.enabled
                                            onToggled: wayTouchApi.setValue("mouse.look.enabled", checked)
                                        }
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Camera control mode"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        ComboBox {
                                            model: [qsTr("Relative mouse"), qsTr("Touch drag")]
                                            currentIndex: wayTouchApi.profile.mouse.look.mode === "touch_drag" ? 1 : 0
                                            onActivated: function(i) {
                                                wayTouchApi.setValue("mouse.look.mode", i === 1 ? "touch_drag" : "relative_mouse")
                                            }
                                            Layout.preferredWidth: 170
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: 2
                                            Label { text: qsTr("Aim toggle"); color: "#edf4f9"; font.pixelSize: 13 }
                                            Label { text: qsTr("While the mouse is captured, press F2 to toggle camera Aim. Mouse buttons never toggle the camera lock."); color: "#8da3b8"; font.pixelSize: 11; wrapMode: Text.WordWrap }
                                        }
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 14
                                    Eyebrow { text: qsTr("POINTER RESPONSE") }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Cursor speed"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.cursor_speed).toFixed(2) + "×"; color: "#82dfc7"; font.pixelSize: 12; font.weight: Font.DemiBold }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.1; to: 5.0
                                        value: wayTouchApi.profile.mouse.cursor_speed
                                        onMoved: wayTouchApi.setValue("mouse.cursor_speed", Number(value.toFixed(2)))
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Genre tuning"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Button { text: "FPS"; onClicked: wayTouchApi.setLookPreset("fps") }
                                        Button { text: "RPG"; onClicked: wayTouchApi.setLookPreset("rpg") }
                                        Button { text: "MOBA"; onClicked: wayTouchApi.setLookPreset("moba") }
                                    }
                                    Eyebrow { text: qsTr("CAMERA SENSITIVITY") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Horizontal · X"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.sensitivity_x).toFixed(2); color: "#82dfc7"; font.pixelSize: 12; font.weight: Font.DemiBold }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.01; to: 10.0
                                        value: wayTouchApi.profile.mouse.look.sensitivity_x
                                        onMoved: wayTouchApi.setValue("mouse.look.sensitivity_x", Number(value.toFixed(2)))
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Vertical · Y"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.sensitivity_y).toFixed(2); color: "#82dfc7"; font.pixelSize: 12; font.weight: Font.DemiBold }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.01; to: 10.0
                                        value: wayTouchApi.profile.mouse.look.sensitivity_y
                                        onMoved: wayTouchApi.setValue("mouse.look.sensitivity_y", Number(value.toFixed(2)))
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("EMA alpha · new-sample weight"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(1.0 - wayTouchApi.profile.mouse.look.smoothing).toFixed(2); color: "#82dfc7"; font.pixelSize: 12 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.0; to: 0.95
                                        value: 1.0 - wayTouchApi.profile.mouse.look.smoothing
                                        onMoved: wayTouchApi.setValue("mouse.look.smoothing", Number((1.0 - value).toFixed(2)))
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Raw-count deadzone"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.deadzone).toFixed(1); color: "#82dfc7"; font.pixelSize: 12 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.0; to: 8.0
                                        value: wayTouchApi.profile.mouse.look.deadzone
                                        onMoved: wayTouchApi.setValue("mouse.look.deadzone", Number(value.toFixed(1)))
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("TouchDrag rate cap"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: String(wayTouchApi.profile.mouse.look.rate_cap_hz) + " Hz"; color: "#82dfc7"; font.pixelSize: 12 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 30; to: 500; stepSize: 10
                                        value: wayTouchApi.profile.mouse.look.rate_cap_hz
                                        onMoved: wayTouchApi.setValue("mouse.look.rate_cap_hz", Math.round(value))
                                        enabled: wayTouchApi.profile.mouse.look.mode === "touch_drag"
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }

                                    Label {
                                        text: qsTr("F2 is the camera lock shortcut while F1 capture is active. Mouse-button mappings remain enabled. F3 is not a WayTouch hotkey.")
                                        color: "#8fa5ba"; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Invert vertical axis"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.look.invert_y
                                            onToggled: wayTouchApi.setValue("mouse.look.invert_y", checked)
                                        }
                                    }
                                    ColumnLayout {
                                        Layout.fillWidth: true
                                        visible: wayTouchApi.profile.mouse.look.mode === "touch_drag"
                                        spacing: 9
                                        Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                        Eyebrow { text: qsTr("TOUCH DRAG CAMERA REGION") }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Camera finger anchor · X"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                            Label { text: Number(wayTouchApi.profile.mouse.look.touch_anchor[0]).toFixed(2); color: "#82dfc7"; font.pixelSize: 11 }
                                        }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: wayTouchApi.profile.mouse.look.touch_bounds[0]
                                            to: wayTouchApi.profile.mouse.look.touch_bounds[2]
                                            value: wayTouchApi.profile.mouse.look.touch_anchor[0]
                                            onMoved: wayTouchApi.setValue("mouse.look.touch_anchor.0", Number(value.toFixed(3)))
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Camera finger anchor · Y"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                            Label { text: Number(wayTouchApi.profile.mouse.look.touch_anchor[1]).toFixed(2); color: "#82dfc7"; font.pixelSize: 11 }
                                        }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: wayTouchApi.profile.mouse.look.touch_bounds[1]
                                            to: wayTouchApi.profile.mouse.look.touch_bounds[3]
                                            value: wayTouchApi.profile.mouse.look.touch_anchor[1]
                                            onMoved: wayTouchApi.setValue("mouse.look.touch_anchor.1", Number(value.toFixed(3)))
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Left boundary"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                            Label { text: Number(wayTouchApi.profile.mouse.look.touch_bounds[0]).toFixed(2); color: "#82dfc7"; font.pixelSize: 11 }
                                        }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: 0.0; to: Math.min(0.85, wayTouchApi.profile.mouse.look.touch_bounds[2] - 0.001, wayTouchApi.profile.mouse.look.touch_anchor[0])
                                            value: wayTouchApi.profile.mouse.look.touch_bounds[0]
                                            onMoved: wayTouchApi.setValue("mouse.look.touch_bounds.0", Number(value.toFixed(3)))
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Right boundary"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                            Label { text: Number(wayTouchApi.profile.mouse.look.touch_bounds[2]).toFixed(2); color: "#82dfc7"; font.pixelSize: 11 }
                                        }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: Math.max(0.15, wayTouchApi.profile.mouse.look.touch_bounds[0] + 0.001, wayTouchApi.profile.mouse.look.touch_anchor[0])
                                            to: 1.0
                                            value: wayTouchApi.profile.mouse.look.touch_bounds[2]
                                            onMoved: wayTouchApi.setValue("mouse.look.touch_bounds.2", Number(value.toFixed(3)))
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Top / bottom limits"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                            Label { text: Number(wayTouchApi.profile.mouse.look.touch_bounds[1]).toFixed(2) + " / " + Number(wayTouchApi.profile.mouse.look.touch_bounds[3]).toFixed(2); color: "#82dfc7"; font.pixelSize: 11 }
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Top"); color: "#8da3b8"; font.pixelSize: 10 }
                                            Slider {
                                                Layout.fillWidth: true
                                                from: 0.0; to: Math.min(0.5, wayTouchApi.profile.mouse.look.touch_bounds[3] - 0.001, wayTouchApi.profile.mouse.look.touch_anchor[1])
                                                value: wayTouchApi.profile.mouse.look.touch_bounds[1]
                                                onMoved: wayTouchApi.setValue("mouse.look.touch_bounds.1", Number(value.toFixed(3)))
                                            }
                                            Label { text: qsTr("Bottom"); color: "#8da3b8"; font.pixelSize: 10 }
                                            Slider {
                                                Layout.fillWidth: true
                                                from: Math.max(0.5, wayTouchApi.profile.mouse.look.touch_bounds[1] + 0.001, wayTouchApi.profile.mouse.look.touch_anchor[1])
                                                to: 1.0
                                                value: wayTouchApi.profile.mouse.look.touch_bounds[3]
                                                onMoved: wayTouchApi.setValue("mouse.look.touch_bounds.3", Number(value.toFixed(3)))
                                            }
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Touch movement scale"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                            Label { text: Number(wayTouchApi.profile.mouse.look.touch_scale).toFixed(2) + "×"; color: "#82dfc7"; font.pixelSize: 11 }
                                        }
                                        RowLayout {
                                            Layout.fillWidth: true
                                            Label { text: qsTr("Recenter when camera finger reaches an edge"); color: "#e6eff6"; font.pixelSize: 11; wrapMode: Text.WordWrap; Layout.fillWidth: true }
                                            Switch {
                                                checked: wayTouchApi.profile.mouse.look.edge_recenter
                                                onToggled: wayTouchApi.setValue("mouse.look.edge_recenter", checked)
                                            }
                                        }
                                        Slider {
                                            Layout.fillWidth: true; from: 0.1; to: 20.0
                                            value: wayTouchApi.profile.mouse.look.touch_scale
                                            onMoved: wayTouchApi.setValue("mouse.look.touch_scale", Number(value.toFixed(2)))
                                        }
                                        Label {
                                            text: qsTr("You can configure as many action buttons as needed. Android supports up to ten simultaneous pointers, including movement and the optional camera finger.")
                                            color: "#8fa5ba"; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                        }
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 12
                                    Eyebrow { text: qsTr("ANDROID CUSTOM CURSOR") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Show WayTouch cursor over Waydroid"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.cursor.enabled
                                            onToggled: wayTouchApi.setValue("mouse.cursor.enabled", checked)
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Cursor style"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        ComboBox {
                                            model: [qsTr("Crosshair"), qsTr("Pointer"), qsTr("Dot")]
                                            currentIndex: ["crosshair", "pointer", "dot"].indexOf(wayTouchApi.profile.mouse.cursor.style)
                                            onActivated: function(i) { wayTouchApi.setValue("mouse.cursor.style", ["crosshair", "pointer", "dot"][i]) }
                                            Layout.preferredWidth: 150
                                            enabled: wayTouchApi.profile.mouse.cursor.enabled
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Cursor size"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.cursor.size).toFixed(0) + " dp"; color: "#82dfc7"; font.pixelSize: 11 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true; from: 12; to: 64
                                        value: wayTouchApi.profile.mouse.cursor.size
                                        onMoved: wayTouchApi.setValue("mouse.cursor.size", Number(value.toFixed(0)))
                                        enabled: wayTouchApi.profile.mouse.cursor.enabled
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Cursor color · #RRGGBB"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        TextField {
                                            text: wayTouchApi.profile.mouse.cursor.color
                                            placeholderText: "#ff3158"
                                            maximumLength: 7
                                            validator: RegularExpressionValidator { regularExpression: /^#[0-9A-Fa-f]{6}$/ }
                                            onEditingFinished: wayTouchApi.setValue("mouse.cursor.color", text)
                                            Layout.preferredWidth: 130
                                            enabled: wayTouchApi.profile.mouse.cursor.enabled
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Hide custom cursor while aiming"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.cursor.hide_while_aiming
                                            onToggled: wayTouchApi.setValue("mouse.cursor.hide_while_aiming", checked)
                                            enabled: wayTouchApi.profile.mouse.cursor.enabled
                                        }
                                    }
                                    Label {
                                        text: qsTr("No desktop-shell extension is required. F1 captures the selected host input device and shows the Android cursor; host-pointer visibility remains controlled by the operating system.")
                                        color: "#8fa5ba"; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                    }
                                    Label {
                                        text: qsTr("Android receives native SOURCE_MOUSE MotionEvents over TCP 27186. F2 diverts camera motion to a virtual touch finger; F1 controls host/Android mouse ownership.")
                                        color: "#8fa5ba"; font.pixelSize: 10; wrapMode: Text.WordWrap; Layout.fillWidth: true
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 12
                                    Eyebrow { text: qsTr("FILTERING · OPTIONAL") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Smoothing"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.smoothing).toFixed(2); color: "#82dfc7"; font.pixelSize: 12 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.0; to: 0.95
                                        value: wayTouchApi.profile.mouse.look.smoothing
                                        onMoved: wayTouchApi.setValue("mouse.look.smoothing", Number(value.toFixed(2)))
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Deadzone"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.deadzone).toFixed(1) + " counts"; color: "#82dfc7"; font.pixelSize: 12 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true
                                        from: 0.0; to: 8.0
                                        value: wayTouchApi.profile.mouse.look.deadzone
                                        onMoved: wayTouchApi.setValue("mouse.look.deadzone", Number(value.toFixed(1)))
                                    }
                                    Label {
                                        text: qsTr("For the lowest latency and most faithful aim, start with smoothing = 0 and deadzone = 0. Tune X and Y separately after testing in your game.")
                                        color: "#8fa5ba"
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                    Eyebrow { text: qsTr("ACCELERATION CURVE") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Enable velocity acceleration"); color: "#e6eff6"; font.pixelSize: 12; Layout.fillWidth: true }
                                        Switch {
                                            checked: wayTouchApi.profile.mouse.look.acceleration.enabled
                                            onToggled: wayTouchApi.setValue("mouse.look.acceleration.enabled", checked)
                                        }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Velocity threshold"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.acceleration.threshold).toFixed(2) + " counts/ms"; color: "#82dfc7"; font.pixelSize: 11 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true; from: 0.05; to: 20.0
                                        value: wayTouchApi.profile.mouse.look.acceleration.threshold
                                        onMoved: wayTouchApi.setValue("mouse.look.acceleration.threshold", Number(value.toFixed(2)))
                                        enabled: wayTouchApi.profile.mouse.look.acceleration.enabled
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Maximum gain"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.acceleration.max_gain).toFixed(2) + "×"; color: "#82dfc7"; font.pixelSize: 11 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true; from: 1.0; to: 5.0
                                        value: wayTouchApi.profile.mouse.look.acceleration.max_gain
                                        onMoved: wayTouchApi.setValue("mouse.look.acceleration.max_gain", Number(value.toFixed(2)))
                                        enabled: wayTouchApi.profile.mouse.look.acceleration.enabled
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Curve exponent"); color: "#e6eff6"; font.pixelSize: 11; Layout.fillWidth: true }
                                        Label { text: Number(wayTouchApi.profile.mouse.look.acceleration.exponent).toFixed(2); color: "#82dfc7"; font.pixelSize: 11 }
                                    }
                                    Slider {
                                        Layout.fillWidth: true; from: 0.25; to: 3.0
                                        value: wayTouchApi.profile.mouse.look.acceleration.exponent
                                        onMoved: wayTouchApi.setValue("mouse.look.acceleration.exponent", Number(value.toFixed(2)))
                                        enabled: wayTouchApi.profile.mouse.look.acceleration.enabled
                                    }
                                }
                            }
                        }

                        // ===== SECTION: TOUCH LAYOUT =====
                        UnifiedSection {
                            id: sectionLayout
                            Layout.fillWidth: true

                            SectionHeading {
                                heading: qsTr("Touch layout")
                                detail: qsTr("WASD virtual joystick and multi-touch action buttons. All coordinates are normalized to the Android display.")
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 12
                                    Eyebrow { text: qsTr("ANDROID DISPLAY") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Width"); color: "#dce8f0"; font.pixelSize: 12 }
                                        TextField {
                                            text: String(wayTouchApi.profile.display.width)
                                            validator: IntValidator { bottom: 2; top: 8192 }
                                            onEditingFinished: wayTouchApi.setValue("display.width", Number(text))
                                            Layout.preferredWidth: 110
                                        }
                                        Label { text: qsTr("Height"); color: "#dce8f0"; font.pixelSize: 12 }
                                        TextField {
                                            text: String(wayTouchApi.profile.display.height)
                                            validator: IntValidator { bottom: 2; top: 8192 }
                                            onEditingFinished: wayTouchApi.setValue("display.height", Number(text))
                                            Layout.preferredWidth: 110
                                        }
                                        Item { Layout.fillWidth: true }
                                    }
                                    Rectangle {
                                        Layout.fillWidth: true
                                        height: 270
                                        radius: 16
                                        color: "#101923"
                                        border.color: "#354c61"
                                        Canvas {
                                            id: touchCanvas
                                            anchors.fill: parent
                                            anchors.margins: 14
                                            onPaint: {
                                                const ctx = getContext("2d")
                                                ctx.clearRect(0, 0, width, height)
                                                if (width <= 1 || height <= 1)
                                                    return
                                                const w = width
                                                const h = height
                                                const displayWidth = Number(wayTouchApi.profile.display.width)
                                                const displayHeight = Number(wayTouchApi.profile.display.height)
                                                const aspect = displayWidth / displayHeight
                                                if (!Number.isFinite(aspect) || aspect <= 0)
                                                    return
                                                let rw = w, rh = w / aspect
                                                if (rh > h) { rh = h; rw = h * aspect }
                                                const ox = (w - rw) / 2
                                                const oy = (h - rh) / 2
                                                ctx.fillStyle = "#172a39"
                                                ctx.fillRect(ox, oy, rw, rh)
                                                ctx.strokeStyle = "#617b90"
                                                ctx.lineWidth = 1
                                                ctx.strokeRect(ox, oy, rw, rh)

                                                const c = wayTouchApi.profile.movement.center
                                                const rawRadius = Number(wayTouchApi.profile.movement.radius) * Math.min(rw, rh)
                                                const radius = Number.isFinite(rawRadius) ? Math.max(1, rawRadius) : 1
                                                const cx = ox + Number(c[0]) * rw
                                                const cy = oy + Number(c[1]) * rh
                                                ctx.beginPath()
                                                ctx.arc(cx, cy, radius, 0, Math.PI * 2)
                                                ctx.fillStyle = "rgba(74, 169, 222, .16)"
                                                ctx.fill()
                                                ctx.strokeStyle = "#6bbbe5"
                                                ctx.stroke()
                                                ctx.beginPath()
                                                ctx.arc(cx, cy, 4, 0, Math.PI * 2)
                                                ctx.fillStyle = "#87d4ed"
                                                ctx.fill()

                                                const actions = wayTouchApi.profile.buttons || []
                                                for (let i = 0; i < actions.length; ++i) {
                                                    const p = actions[i].position
                                                    const x = ox + Number(p[0]) * rw
                                                    const y = oy + Number(p[1]) * rh
                                                    ctx.beginPath()
                                                    ctx.arc(x, y, 6, 0, Math.PI * 2)
                                                    ctx.fillStyle = "#70d6b0"
                                                    ctx.fill()
                                                }
                                            }
                                        }
                                    }
                                    Eyebrow { text: qsTr("MOVEMENT JOYSTICK") }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Movement keys"); color: "#dce8f0"; font.pixelSize: 11 }
                                        ComboBox {
                                            model: [qsTr("WASD"), qsTr("Arrow keys"), qsTr("Numpad")]
                                            currentIndex: {
                                                const keys = wayTouchApi.profile.movement.keys
                                                if (Number(keys.up) === 17 && Number(keys.left) === 30) return 0
                                                if (Number(keys.up) === 103 && Number(keys.left) === 105) return 1
                                                if (Number(keys.up) === 72 && Number(keys.left) === 75) return 2
                                                return 0
                                            }
                                            onActivated: function(index) {
                                                if (!wayTouchApi.setMovementPreset(index)) {
                                                    const keys = wayTouchApi.profile.movement.keys
                                                    if (Number(keys.up) === 17 && Number(keys.left) === 30) currentIndex = 0
                                                    else if (Number(keys.up) === 103 && Number(keys.left) === 105) currentIndex = 1
                                                    else if (Number(keys.up) === 72 && Number(keys.left) === 75) currentIndex = 2
                                                    else currentIndex = -1
                                                }
                                            }
                                        }
                                        Label {
                                            text: qsTr("8 directions with diagonal normalization")
                                            color: "#8fa7bc"
                                            font.pixelSize: 10
                                        }
                                        Item { Layout.fillWidth: true }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Center X"); color: "#dce8f0"; font.pixelSize: 11 }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: 0; to: 1
                                            property real draftValue: wayTouchApi.profile.movement.center[0]
                                            property bool changedByUser: false
                                            value: draftValue
                                            onMoved: {
                                                draftValue = Number(value.toFixed(2))
                                                changedByUser = true
                                            }
                                            onPressedChanged: {
                                                if (!pressed && changedByUser) {
                                                    changedByUser = false
                                                    wayTouchApi.setValue("movement.center.0", draftValue)
                                                }
                                            }
                                        }
                                        Label { text: Number(wayTouchApi.profile.movement.center[0]).toFixed(2); color: "#8fe1cb"; font.pixelSize: 11 }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Center Y"); color: "#dce8f0"; font.pixelSize: 11 }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: 0; to: 1
                                            property real draftValue: wayTouchApi.profile.movement.center[1]
                                            property bool changedByUser: false
                                            value: draftValue
                                            onMoved: {
                                                draftValue = Number(value.toFixed(2))
                                                changedByUser = true
                                            }
                                            onPressedChanged: {
                                                if (!pressed && changedByUser) {
                                                    changedByUser = false
                                                    wayTouchApi.setValue("movement.center.1", draftValue)
                                                }
                                            }
                                        }
                                        Label { text: Number(wayTouchApi.profile.movement.center[1]).toFixed(2); color: "#8fe1cb"; font.pixelSize: 11 }
                                    }
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Label { text: qsTr("Radius"); color: "#dce8f0"; font.pixelSize: 11 }
                                        Slider {
                                            Layout.fillWidth: true
                                            from: 0.001; to: 0.5
                                            property real draftValue: wayTouchApi.profile.movement.radius
                                            property bool changedByUser: false
                                            value: draftValue
                                            onMoved: {
                                                draftValue = Number(value.toFixed(3))
                                                changedByUser = true
                                            }
                                            onPressedChanged: {
                                                if (!pressed && changedByUser) {
                                                    changedByUser = false
                                                    wayTouchApi.setValue("movement.radius", draftValue)
                                                }
                                            }
                                        }
                                        Label { text: Number(wayTouchApi.profile.movement.radius).toFixed(3); color: "#8fe1cb"; font.pixelSize: 11 }
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 12
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Eyebrow { text: qsTr("ACTION BUTTONS") }
                                        Item { Layout.fillWidth: true }
                                        Button {
                                            text: qsTr("+ Add binding")
                                            highlighted: true
                                            onClicked: wayTouchApi.addAction()
                                        }
                                    }
                                    Label {
                                        text: qsTr("Each action maps one key or mouse button to a fixed virtual touch position.")
                                        color: "#8fa5ba"
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    Repeater {
                                        model: wayTouchApi.profile.buttons
                                        delegate: Rectangle {
                                            required property int index
                                            required property var modelData
                                            Layout.fillWidth: true
                                            implicitHeight: 106
                                            radius: 13
                                            color: "#9a203143"
                                            border.color: "#304b5e"
                                            RowLayout {
                                                anchors.fill: parent
                                                anchors.margins: 12
                                                spacing: 9
                                                ColumnLayout {
                                                    Layout.fillWidth: true
                                                    spacing: 7
                                                    RowLayout {
                                                        Layout.fillWidth: true
                                                        TextField {
                                                            text: modelData.name
                                                            placeholderText: qsTr("Action name")
                                                            Layout.fillWidth: true
                                                            onEditingFinished: wayTouchApi.updateAction(index, "name", text.trim())
                                                        }
                                                        ComboBox {
                                                            model: [qsTr("Keyboard"), qsTr("Mouse")]
                                                            currentIndex: modelData.source === "mouse" ? 1 : 0
                                                            Layout.preferredWidth: 115
                                                            onActivated: function(i) { wayTouchApi.updateAction(index, "source", i === 1 ? "mouse" : "key") }
                                                        }
                                                        TextField {
                                                            text: String(modelData.code)
                                                            placeholderText: qsTr("Code")
                                                            validator: IntValidator {
                                                                bottom: modelData.source === "mouse" ? 272 : 0
                                                                top: modelData.source === "mouse" ? 287 : 767
                                                            }
                                                            Layout.preferredWidth: 70
                                                            onEditingFinished: {
                                                                wayTouchApi.updateAction(index, "code", Number(text))
                                                                text = String(modelData.code)
                                                            }
                                                        }
                                                    }
                                                    RowLayout {
                                                        Layout.fillWidth: true
                                                        Label { text: "X"; color: "#8fa7bc"; font.pixelSize: 10 }
                                                        Slider {
                                                            Layout.fillWidth: true
                                                            from: 0; to: 1
                                                            property real draftValue: modelData.position[0]
                                                            property bool changedByUser: false
                                                            value: draftValue
                                                            onMoved: {
                                                                draftValue = Number(value.toFixed(2))
                                                                changedByUser = true
                                                            }
                                                            onPressedChanged: {
                                                                if (!pressed && changedByUser) {
                                                                    changedByUser = false
                                                                    wayTouchApi.updateAction(index, "position", [draftValue, modelData.position[1]])
                                                                }
                                                            }
                                                        }
                                                        Label { text: "Y"; color: "#8fa7bc"; font.pixelSize: 10 }
                                                        Slider {
                                                            Layout.fillWidth: true
                                                            from: 0; to: 1
                                                            property real draftValue: modelData.position[1]
                                                            property bool changedByUser: false
                                                            value: draftValue
                                                            onMoved: {
                                                                draftValue = Number(value.toFixed(2))
                                                                changedByUser = true
                                                            }
                                                            onPressedChanged: {
                                                                if (!pressed && changedByUser) {
                                                                    changedByUser = false
                                                                    wayTouchApi.updateAction(index, "position", [modelData.position[0], draftValue])
                                                                }
                                                            }
                                                        }
                                                    }
                                                }
                                                Button {
                                                    text: "×"
                                                    flat: true
                                                    onClicked: wayTouchApi.removeAction(index)
                                                }
                                            }
                                        }
                                    }
                                }
                            }
                        }

                        // ===== SECTION: INPUT DEVICES =====
                        UnifiedSection {
                            id: sectionDevices
                            Layout.fillWidth: true

                            SectionHeading {
                                heading: qsTr("Input devices")
                                detail: qsTr("Stable udev links are preferred. Selected sources are grabbed exclusively while the controller is active.")
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 11
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Eyebrow { text: qsTr("DEVICE DISCOVERY") }
                                        Item { Layout.fillWidth: true }
                                        Button {
                                            text: qsTr("Scan devices")
                                            onClicked: wayTouchApi.scanInputDevices()
                                        }
                                        Button {
                                            text: qsTr("Discover & configure")
                                            highlighted: true
                                            onClicked: wayTouchApi.discoverAndApplyInputDevices()
                                        }
                                    }
                                    Label {
                                        text: wayTouchApi.deviceSummary
                                        color: "#c2d1de"
                                        font.pixelSize: 11
                                        font.family: "monospace"
                                        wrapMode: Text.WrapAnywhere
                                        Layout.fillWidth: true
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 18
                                    DevicePathEditor {
                                        heading: qsTr("Keyboard devices")
                                        role: "keyboard"
                                        paths: (wayTouchApi.profile.devices.keyboard || []).join("\n")
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                    DevicePathEditor {
                                        heading: qsTr("Mouse devices")
                                        role: "mouse"
                                        paths: (wayTouchApi.profile.devices.mouse || []).join("\n")
                                    }
                                    Rectangle { Layout.fillWidth: true; height: 1; color: "#2d4052" }
                                    DevicePathEditor {
                                        heading: qsTr("Suppress-only devices")
                                        role: "suppress"
                                        paths: (wayTouchApi.profile.devices.suppress || []).join("\n")
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 16
                                    spacing: 7
                                    Eyebrow { text: qsTr("IMPORTANT") }
                                    Label {
                                        text: qsTr("Every configured device must exist and be readable. The suppress-only list blocks devices without mapping them. Avoid eventN paths when a stable by-id or by-path link exists.")
                                        color: "#91a7ba"
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }
                        }

                        // ===== SECTION: DIAGNOSTICS =====
                        UnifiedSection {
                            id: sectionDiag
                            Layout.fillWidth: true

                            SectionHeading {
                                heading: qsTr("Diagnostics")
                                detail: qsTr("The GUI uses the same Rust profile validator and process runtime as the command-line controller.")
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 18
                                    spacing: 12
                                    RowLayout {
                                        Layout.fillWidth: true
                                        Button {
                                            text: qsTr("Validate profile")
                                            highlighted: true
                                            onClicked: wayTouchApi.validateProfile()
                                        }
                                        Button {
                                            text: qsTr("Check Android")
                                            flat: true
                                            onClicked: wayTouchApi.refreshServerStatus()
                                        }
                                        Button {
                                            text: qsTr("Test virtual mouse…")
                                            flat: true
                                            enabled: !wayTouchApi.controllerRunning
                                            onClicked: mouseTestDialog.open()
                                        }
                                        Item { Layout.fillWidth: true }
                                        Button {
                                            text: qsTr("Clear log")
                                            flat: true
                                            onClicked: wayTouchApi.clearLog()
                                        }
                                    }
                                    Label {
                                        text: wayTouchApi.statusMessage
                                        color: "#9db2c4"
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                    Label {
                                        text: wayTouchApi.latencySummary
                                        color: "#82dfc7"
                                        font.pixelSize: 11
                                        wrapMode: Text.WordWrap
                                        Layout.fillWidth: true
                                    }
                                }
                            }

                            GlassPanel {
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                implicitHeight: 430
                                ColumnLayout {
                                    anchors.fill: parent
                                    anchors.margins: 14
                                    spacing: 8
                                    Eyebrow { text: qsTr("LIVE ACTIVITY") }
                                    ScrollView {
                                        Layout.fillWidth: true
                                        Layout.fillHeight: true
                                        TextArea {
                                            readOnly: true
                                            selectByMouse: true
                                            wrapMode: TextEdit.Wrap
                                            text: wayTouchApi.logText
                                            color: "#bdd0de"
                                            font.family: "monospace"
                                            font.pixelSize: 10
                                            background: Rectangle { color: "transparent" }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: 8
                        StatusDot { dotColor: wayTouchApi.controllerRunning ? "#63d8a7" : "#627b91" }
                        Label {
                            text: window.controllerStateLabel()
                            color: "#92a9bd"
                            font.pixelSize: 10
                        }
                        Item { Layout.fillWidth: true }
                        Label {
                            text: wayTouchApi.dirty ? qsTr("UNSAVED CHANGES") : qsTr("PROFILE SAVED")
                            color: wayTouchApi.dirty ? "#e6b36d" : "#6f9b8d"
                            font.pixelSize: 9
                            font.weight: Font.Bold
                            font.letterSpacing: 1.1
                        }
                        Label { text: "·"; color: "#50677b" }
                        Label { text: "WTCH v2"; color: "#7891a7"; font.pixelSize: 10 }
                    }
                }
            }
        }
    }

    Dialog {
        id: mouseTestDialog
        title: qsTr("Test virtual mouse?")
        modal: true
        standardButtons: Dialog.Ok | Dialog.Cancel
        anchors.centerIn: parent
        width: 430
        Label {
            width: parent.width
            wrapMode: Text.WordWrap
            color: "#d9e6ef"
            text: qsTr("This sends a small pointer movement, right-button press/release and one wheel tick to the currently focused Wayland window. Run it only when that input is safe.")
        }
        onAccepted: wayTouchApi.testVirtualMouse()
    }

    FileDialog {
        id: openDialog
        title: qsTr("Open WayTouch profile")
        fileMode: FileDialog.OpenFile
        nameFilters: [qsTr("WayTouch profiles") + " (*.json)", qsTr("All files") + " (*)"]
        onAccepted: wayTouchApi.loadProfile(selectedFile.toLocalFile())
    }

    FileDialog {
        id: saveDialog
        title: qsTr("Save WayTouch profile as")
        fileMode: FileDialog.SaveFile
        nameFilters: [qsTr("WayTouch profiles") + " (*.json)"]
        onAccepted: wayTouchApi.saveProfileAs(selectedFile.toLocalFile())
    }

    Connections {
        target: wayTouchApi
        function onProfileChanged() {
            touchCanvas.requestPaint()
            window.syncProfilePicker()
        }
        function onProfileFilesChanged() { window.syncProfilePicker() }
    }

    onClosing: function(close) {
        if (wayTouchApi.controllerRunning) {
            close.accepted = false
            wayTouchApi.stopForQuit()
        }
    }
}
