import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Rectangle {
    id: root
    objectName: "controlsEditor"
    color: Theme.bg
    focus: true

    signal requestClose()

    property string profilePath: ""
    property string selectedId: ""
    property var selectedIds: ({})
    property real zoom: 1.0
    property bool showGrid: wayTouchApi.uiSetting("editor_show_grid", true)
    property bool snapToGrid: wayTouchApi.uiSetting("editor_snap", true)
    property bool showHints: wayTouchApi.uiSetting("editor_hints", true)
    property real gridStep: wayTouchApi.uiSetting("editor_grid", 0.025)
    property real defaultOpacity: wayTouchApi.uiSetting("editor_default_opacity", 0.6)
    property bool previewRunning: false
    property int previewClock: 0
    property bool dragActive: false
    property string captureTarget: ""
    property string captureField: "binding"
    property var guideX: []
    property var guideY: []
    property var dragOrigins: ({})
    property real dragPointerStartX: 0
    property real dragPointerStartY: 0
    property var controlsModel: wayTouchApi.profile && wayTouchApi.profile.controls ? wayTouchApi.profile.controls : []

    readonly property bool overlayEnabled: wayTouchApi.gameControls && wayTouchApi.gameControls.show_overlay !== undefined ? wayTouchApi.gameControls.show_overlay : true
    readonly property real overlayOpacity: wayTouchApi.gameControls && wayTouchApi.gameControls.overlay_opacity !== undefined ? wayTouchApi.gameControls.overlay_opacity : 0.6
    readonly property bool hintsVisible: overlayEnabled && showHints
    readonly property int displayWidth: wayTouchApi.profile && wayTouchApi.profile.display ? wayTouchApi.profile.display.width : 1920
    readonly property int displayHeight: wayTouchApi.profile && wayTouchApi.profile.display ? wayTouchApi.profile.display.height : 1080
    readonly property real aspect: displayWidth / Math.max(1, displayHeight)

    onSelectedIdChanged: {
        if (selectedId.length > 0 && !selectedIds[selectedId]) {
            var next = {}
            next[selectedId] = true
            selectedIds = next
        }
    }
    onCaptureTargetChanged: {
        if (captureTarget.length > 0) captureOverlay.forceActiveFocus()
        else root.forceActiveFocus()
    }
    Component.onCompleted: forceActiveFocus()

    // ------------------------------------------------------------------
    // Model helpers
    // ------------------------------------------------------------------
    function controlById(id) {
        var list = controlsModel
        for (var i = 0; i < list.length; ++i)
            if (list[i].id === id) return list[i]
        return null
    }

    function selectedList() {
        var result = []
        for (var id in selectedIds)
            if (selectedIds[id]) {
                var control = controlById(id)
                if (control) result.push(control)
            }
        return result
    }

    function selectOnly(id) {
        var next = {}
        if (id.length > 0) next[id] = true
        selectedIds = next
        selectedId = id
    }

    function toggleSelection(id) {
        var next = {}
        for (var key in selectedIds)
            if (selectedIds[key] && key !== id) next[key] = true
        if (!selectedIds[id]) next[id] = true
        selectedIds = next
        selectedId = id
    }

    function clearSelection() {
        selectedIds = ({})
        selectedId = ""
    }

    function clamp01(value) {
        return Math.max(0, Math.min(1, value))
    }

    function snapValue(value) {
        var v = clamp01(value)
        if (snapToGrid && gridStep > 0.001)
            v = clamp01(Math.round(v / gridStep) * gridStep)
        return v
    }

    function typeLabel(type) {
        var labels = {
            "tap": qsTr("Tap Spot"), "repeat_tap": qsTr("Repeated Tap"), "dpad": qsTr("D-Pad"),
            "aim": qsTr("Aim / Camera"), "swipe": qsTr("Swipe"), "zoom": qsTr("Zoom"),
            "macro": qsTr("Macro"), "multi_action": qsTr("Multi-action")
        }
        return labels[type] || type
    }

    function typeGlyph(type) {
        return { "tap": "●", "repeat_tap": "⟳", "dpad": "✥", "aim": "◎",
                 "swipe": "↗", "zoom": "⇱", "macro": "▶", "multi_action": "▶" }[type] || "?"
    }

    function typeColor(type) {
        return { "tap": Theme.accent, "repeat_tap": Theme.info, "dpad": "#9d8cff", "aim": Theme.amber,
                 "swipe": "#ff8f6b", "zoom": "#5fd0ff", "macro": Theme.good, "multi_action": Theme.good }[type] || Theme.accent
    }

    function bindingText(control) {
        if (!control)
            return ""
        var binding = control.binding || {}
        if (binding.source && binding.code !== undefined && binding.code !== null)
            return wayTouchApi.keyNameForEvdev(binding.code, binding.source)
        if (control.type === "zoom") return qsTr("Wheel")
        if (control.type === "dpad") return qsTr("Joystick")
        if (control.type === "aim") return qsTr("Camera")
        return qsTr("Unbound")
    }

    function dpadKeysText(control) {
        var keys = control && control.config && control.config.keys ? control.config.keys : null
        if (!keys) return ""
        return wayTouchApi.keyNameForEvdev(keys.up, "key") + " " + wayTouchApi.keyNameForEvdev(keys.left, "key")
             + " " + wayTouchApi.keyNameForEvdev(keys.down, "key") + " " + wayTouchApi.keyNameForEvdev(keys.right, "key")
    }

    function deleteSelected() {
        var list = selectedList()
        for (var i = 0; i < list.length; ++i)
            wayTouchApi.deleteControl(list[i].id)
        clearSelection()
    }

    function duplicateSelected() {
        var list = selectedList()
        var last = ""
        for (var i = 0; i < list.length; ++i) {
            var id = wayTouchApi.duplicateControl(list[i].id)
            if (id.length > 0) last = id
        }
        if (last.length > 0) selectOnly(last)
    }

    function nudge(dx, dy) {
        var list = selectedList()
        if (list.length === 0) return
        wayTouchApi.beginEdit()
        for (var i = 0; i < list.length; ++i) {
            var control = controlById(list[i].id)
            if (!control) continue
            wayTouchApi.updateControl(control.id, {
                position: [clamp01(control.position[0] + dx), clamp01(control.position[1] + dy)]
            })
        }
        wayTouchApi.commitEdit()
    }

    function applyCapturedBinding(controlId, field, source, code) {
        var control = controlById(controlId)
        if (!control) return
        if (field === "binding") {
            wayTouchApi.updateControl(controlId, { binding: { "source": source, "code": code } })
        } else if (["up", "left", "down", "right"].indexOf(field) >= 0) {
            if (source !== "key") return
            var keys = {}
            var existing = control.config && control.config.keys ? control.config.keys : { up: 17, left: 30, down: 31, right: 32 }
            for (var direction in existing) keys[direction] = existing[direction]
            keys[field] = code
            wayTouchApi.updateControl(controlId, { config: { "keys": keys } })
        } else if (field === "hold_button") {
            if (source !== "mouse") return
            wayTouchApi.updateControl(controlId, { binding: { "source": "mouse", "code": code } })
        }
    }

    function beginCapture(controlId, field) {
        captureField = field
        captureTarget = controlId
    }

    function previewDotX(control, clock) {
        if (control.type === "swipe") {
            var start = control.config && control.config.start ? control.config.start : control.position
            var end = control.config && control.config.end ? control.config.end : control.position
            var duration = control.config && control.config.duration_ms ? control.config.duration_ms : 300
            var total = duration + 250
            var progress = Math.min(1, (clock % Math.max(1, total)) / Math.max(1, duration))
            return start[0] + (end[0] - start[0]) * progress
        }
        return control.position[0]
    }

    function previewDotY(control, clock) {
        if (control.type === "swipe") {
            var start = control.config && control.config.start ? control.config.start : control.position
            var end = control.config && control.config.end ? control.config.end : control.position
            var duration = control.config && control.config.duration_ms ? control.config.duration_ms : 300
            var total = duration + 250
            var progress = Math.min(1, (clock % Math.max(1, total)) / Math.max(1, duration))
            return start[1] + (end[1] - start[1]) * progress
        }
        return control.position[1]
    }

    Timer {
        interval: 40
        repeat: true
        running: root.previewRunning
        onTriggered: root.previewClock = (root.previewClock + 40) % 100000
    }

    // ------------------------------------------------------------------
    // Keyboard shortcuts
    // ------------------------------------------------------------------
    Keys.onPressed: function(event) {
        if (root.captureTarget.length > 0) return
        var ctrl = (event.modifiers & Qt.ControlModifier) !== 0
        if (event.key === Qt.Key_Delete || event.key === Qt.Key_Backspace) {
            root.deleteSelected()
            event.accepted = true
        } else if (ctrl && event.key === Qt.Key_D) {
            root.duplicateSelected()
            event.accepted = true
        } else if (ctrl && event.key === Qt.Key_Z) {
            wayTouchApi.undo()
            event.accepted = true
        } else if (ctrl && event.key === Qt.Key_Y) {
            wayTouchApi.redo()
            event.accepted = true
        } else if (event.key === Qt.Key_Escape) {
            if (root.selectedId.length > 0) root.clearSelection()
            else if (!wayTouchApi.dirty) root.requestClose()
            event.accepted = true
        } else if (event.key === Qt.Key_Left) { root.nudge(-root.gridStep, 0); event.accepted = true }
        else if (event.key === Qt.Key_Right) { root.nudge(root.gridStep, 0); event.accepted = true }
        else if (event.key === Qt.Key_Up) { root.nudge(0, -root.gridStep); event.accepted = true }
        else if (event.key === Qt.Key_Down) { root.nudge(0, root.gridStep); event.accepted = true }
        else if (event.key === Qt.Key_Plus || event.key === Qt.Key_Equal) { root.zoom = Math.min(3.0, root.zoom + 0.1); event.accepted = true }
        else if (event.key === Qt.Key_Minus) { root.zoom = Math.max(0.5, root.zoom - 0.1); event.accepted = true }
    }

    // ------------------------------------------------------------------
    // Toolbar
    // ------------------------------------------------------------------
    Rectangle {
        id: toolbar
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        height: 60
        color: Theme.bgAlt
        z: 10
        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 1; color: Theme.stroke }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 14
            anchors.rightMargin: 14
            spacing: 8

            ActionButton {
                objectName: "editorCancelButton"
                text: qsTr("Cancel")
                tone: "ghost"
                onClicked: {
                    if (wayTouchApi.dirty) wayTouchApi.discardChanges()
                    root.requestClose()
                }
            }
            ActionButton {
                objectName: "editorSaveButton"
                text: qsTr("Save")
                tone: "primary"
                tooltip: qsTr("Save the profile and publish it to Android")
                onClicked: wayTouchApi.saveProfile()
            }
            Rectangle { width: 1; height: 28; color: Theme.stroke }

            ActionButton {
                text: qsTr("Undo")
                compact: true
                enabled: wayTouchApi.canUndo
                tone: "ghost"
                tooltip: qsTr("Undo (Ctrl+Z)")
                onClicked: wayTouchApi.undo()
            }
            ActionButton {
                text: qsTr("Redo")
                compact: true
                enabled: wayTouchApi.canRedo
                tone: "ghost"
                tooltip: qsTr("Redo (Ctrl+Y)")
                onClicked: wayTouchApi.redo()
            }
            ActionButton {
                text: qsTr("Reset")
                compact: true
                tone: "ghost"
                onClicked: wayTouchApi.resetProfile(root.profilePath)
            }
            Rectangle { width: 1; height: 28; color: Theme.stroke }

            Text { text: qsTr("Zoom"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
            ActionButton {
                text: "−"
                compact: true
                tone: "ghost"
                onClicked: root.zoom = Math.max(0.5, root.zoom - 0.1)
            }
            Text {
                Layout.preferredWidth: 48
                horizontalAlignment: Text.AlignHCenter
                text: Math.round(root.zoom * 100) + "%"
                color: Theme.accent
                font.family: Theme.mono
                font.pixelSize: Theme.fontSmall
            }
            ActionButton {
                text: "+"
                compact: true
                tone: "ghost"
                onClicked: root.zoom = Math.min(3.0, root.zoom + 0.1)
            }
            ActionButton {
                text: qsTr("Fit")
                compact: true
                tone: "ghost"
                onClicked: root.zoom = 1.0
            }
            Rectangle { width: 1; height: 28; color: Theme.stroke }

            ActionButton {
                text: qsTr("Grid")
                compact: true
                tone: root.showGrid ? "primary" : "ghost"
                onClicked: {
                    root.showGrid = !root.showGrid
                    wayTouchApi.setUiSetting("editor_show_grid", root.showGrid)
                }
            }
            ActionButton {
                text: qsTr("Snap")
                compact: true
                tone: root.snapToGrid ? "primary" : "ghost"
                onClicked: {
                    root.snapToGrid = !root.snapToGrid
                    wayTouchApi.setUiSetting("editor_snap", root.snapToGrid)
                }
            }
            ActionButton {
                text: qsTr("Hints")
                compact: true
                tone: root.showHints ? "primary" : "ghost"
                onClicked: {
                    root.showHints = !root.showHints
                    wayTouchApi.setUiSetting("editor_hints", root.showHints)
                }
            }
            ActionButton {
                text: qsTr("Capture screen")
                compact: true
                tone: "ghost"
                tooltip: qsTr("Take one Waydroid screenshot via ADB")
                onClicked: wayTouchApi.captureAndroidScreen()
            }
            ActionButton {
                objectName: "editorCalibrateButton"
                text: qsTr("Calibrate")
                compact: true
                tone: "ghost"
                tooltip: qsTr("Open the guided calibration workflow for the active game")
                onClicked: calibrationDialog.open()
            }
            ActionButton {
                objectName: "editorLiveScreenButton"
                text: wayTouchApi.screenPreviewEnabled ? qsTr("Live screen: on") : qsTr("Live screen")
                compact: true
                tone: wayTouchApi.screenPreviewEnabled ? "primary" : "ghost"
                tooltip: qsTr("Refresh the real game screen every 1.2 s while editing")
                onClicked: wayTouchApi.setScreenPreviewEnabled(!wayTouchApi.screenPreviewEnabled)
            }
            ActionButton {
                text: root.previewRunning ? qsTr("Stop preview") : qsTr("Live preview")
                compact: true
                tone: root.previewRunning ? "primary" : "ghost"
                tooltip: qsTr("Animate gesture controls to preview their timing")
                onClicked: root.previewRunning = !root.previewRunning
            }

            Item { Layout.fillWidth: true }

            ComboBox {
                objectName: "editorProfilePicker"
                Layout.preferredWidth: 220
                model: wayTouchApi.profiles.map(function(item) { return item.name })
                currentIndex: {
                    for (var i = 0; i < wayTouchApi.profiles.length; ++i)
                        if (wayTouchApi.profiles[i].path === wayTouchApi.profilePath) return i
                    return 0
                }
                onActivated: function(index) {
                    if (wayTouchApi.profiles[index])
                        wayTouchApi.loadProfile(wayTouchApi.profiles[index].path)
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Main editor body: properties | canvas | toolbox
    // ------------------------------------------------------------------
    RowLayout {
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: toolbar.bottom
        anchors.bottom: footer.top
        spacing: 0

        // ---------------- Properties panel ----------------
        Rectangle {
            id: propertiesPanel
            objectName: "editorPropertiesPanel"
            Layout.preferredWidth: 332
            Layout.fillHeight: true
            color: Theme.panel
            Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.stroke }

            ScrollView {
                id: propsScroll
                anchors.fill: parent
                anchors.margins: 14
                clip: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: propsScroll.availableWidth - 6
                    spacing: 10

                    Text {
                        text: qsTr("Properties")
                        color: Theme.text
                        font.pixelSize: Theme.fontTitle
                        font.bold: true
                    }

                    Text {
                        visible: root.selectedId.length === 0
                        text: qsTr("Select a control on the game canvas to edit its binding, activation, opacity and type-specific settings.\n\nDrag a tool from the right panel onto the canvas to add it. Ctrl/Shift-click selects several controls.")
                        color: Theme.muted
                        font.pixelSize: Theme.fontSmall
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    ColumnLayout {
                        visible: root.selectedId.length > 0
                        Layout.fillWidth: true
                        spacing: 10

                        Rectangle {
                            Layout.fillWidth: true
                            implicitHeight: 58
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: Theme.stroke
                            RowLayout {
                                anchors.fill: parent
                                anchors.margins: 10
                                spacing: 10
                                Rectangle {
                                    width: 34
                                    height: 34
                                    radius: 17
                                    color: Theme.alpha(root.controlById(root.selectedId) ? root.typeColor(root.controlById(root.selectedId).type) : Theme.accent, 0.18)
                                    border.width: 1
                                    border.color: root.controlById(root.selectedId) ? root.typeColor(root.controlById(root.selectedId).type) : Theme.accent
                                    Text {
                                        anchors.centerIn: parent
                                        text: root.controlById(root.selectedId) ? root.typeGlyph(root.controlById(root.selectedId).type) : "?"
                                        color: root.controlById(root.selectedId) ? root.typeColor(root.controlById(root.selectedId).type) : Theme.accent
                                        font.pixelSize: 16
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Text {
                                        text: root.controlById(root.selectedId) ? root.typeLabel(root.controlById(root.selectedId).type) : ""
                                        color: Theme.text
                                        font.pixelSize: Theme.fontBody
                                        font.bold: true
                                    }
                                    Text {
                                        text: qsTr("%1 selected").arg(Object.keys(root.selectedIds).length)
                                        color: Theme.muted
                                        font.pixelSize: Theme.fontSmall
                                    }
                                }
                            }
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text { text: qsTr("ID"); color: Theme.muted; font.pixelSize: Theme.fontSmall; Layout.preferredWidth: 64 }
                            TextField {
                                id: idField
                                Layout.fillWidth: true
                                text: root.controlById(root.selectedId) ? root.controlById(root.selectedId).id : ""
                                color: Theme.text
                                font.pixelSize: Theme.fontSmall
                                background: Rectangle {
                                    radius: Theme.radiusSmall
                                    color: Theme.bgAlt
                                    border.width: 1
                                    border.color: idField.activeFocus ? Theme.accent : Theme.stroke
                                }
                                onEditingFinished: {
                                    if (root.controlById(root.selectedId) && text !== root.selectedId)
                                        wayTouchApi.updateControl(root.selectedId, { "id": text })
                                }
                            }
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            Text { text: qsTr("Label"); color: Theme.muted; font.pixelSize: Theme.fontSmall; Layout.preferredWidth: 64 }
                            TextField {
                                id: labelField
                                Layout.fillWidth: true
                                text: root.controlById(root.selectedId) ? (root.controlById(root.selectedId).label || "") : ""
                                color: Theme.text
                                font.pixelSize: Theme.fontSmall
                                background: Rectangle {
                                    radius: Theme.radiusSmall
                                    color: Theme.bgAlt
                                    border.width: 1
                                    border.color: labelField.activeFocus ? Theme.accent : Theme.stroke
                                }
                                onEditingFinished: {
                                    if (root.controlById(root.selectedId))
                                        wayTouchApi.updateControl(root.selectedId, { "label": text })
                                }
                            }
                        }

                        ToggleRow {
                            Layout.fillWidth: true
                            label: qsTr("Enabled")
                            checked: root.controlById(root.selectedId) ? root.controlById(root.selectedId).enabled : true
                            onToggled: function(value) {
                                if (root.selectedId.length > 0) wayTouchApi.updateControl(root.selectedId, { "enabled": value })
                            }
                        }
                        ToggleRow {
                            Layout.fillWidth: true
                            label: qsTr("Visible")
                            checked: root.controlById(root.selectedId) ? root.controlById(root.selectedId).visible : true
                            onToggled: function(value) {
                                if (root.selectedId.length > 0) wayTouchApi.updateControl(root.selectedId, { "visible": value })
                            }
                        }
                        SliderRow {
                            Layout.fillWidth: true
                            label: qsTr("Opacity")
                            from: 0.05
                            to: 1.0
                            stepSize: 0.05
                            value: root.controlById(root.selectedId) ? root.controlById(root.selectedId).opacity : 0.6
                            onEdited: function(value) {
                                if (root.selectedId.length > 0) wayTouchApi.updateControl(root.selectedId, { "opacity": value })
                            }
                        }

                        // ---- Activation ----
                        ChoiceRow {
                            Layout.fillWidth: true
                            visible: root.controlById(root.selectedId) && ["tap", "repeat_tap", "swipe", "macro", "multi_action", "zoom", "aim"].indexOf(root.controlById(root.selectedId).type) >= 0
                            label: qsTr("Activation")
                            options: (root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "aim")
                                ? [qsTr("Hold"), qsTr("Toggle")]
                                : [qsTr("Hold"), qsTr("Toggle"), qsTr("Pulse")]
                            currentIndex: {
                                var control = root.controlById(root.selectedId)
                                if (!control) return 0
                                return control.activation === "toggle" ? 1 : (control.activation === "pulse" ? 2 : 0)
                            }
                            onSelected: function(index) {
                                var values = ["hold", "toggle", "pulse"]
                                wayTouchApi.updateControl(root.selectedId, { "activation": values[index] })
                            }
                        }

                        // ---- Binding ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            visible: root.controlById(root.selectedId) && ["tap", "repeat_tap", "swipe", "macro", "multi_action", "aim"].indexOf(root.controlById(root.selectedId).type) >= 0
                            Text { text: qsTr("Binding"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            RowLayout {
                                Layout.fillWidth: true
                                spacing: 8
                                Rectangle {
                                    Layout.fillWidth: true
                                    implicitHeight: 34
                                    radius: Theme.radiusSmall
                                    color: Theme.bgAlt
                                    border.width: 1
                                    border.color: Theme.stroke
                                    Text {
                                        anchors.centerIn: parent
                                        text: root.bindingText(root.controlById(root.selectedId))
                                        color: Theme.accent
                                        font.family: Theme.mono
                                        font.pixelSize: Theme.fontSmall
                                        font.bold: true
                                    }
                                }
                                ActionButton {
                                    objectName: "bindButton"
                                    text: qsTr("Bind…")
                                    compact: true
                                    tone: "ghost"
                                    onClicked: root.beginCapture(root.selectedId, "binding")
                                }
                            }
                        }

                        // ---- D-Pad keys ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 6
                            visible: root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "dpad"
                            Text { text: qsTr("Direction keys"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Repeater {
                                model: [ { field: "up", label: qsTr("Up") }, { field: "left", label: qsTr("Left") },
                                         { field: "down", label: qsTr("Down") }, { field: "right", label: qsTr("Right") } ]
                                delegate: RowLayout {
                                    required property var modelData
                                    Layout.fillWidth: true
                                    spacing: 8
                                    Text { text: modelData.label; color: Theme.text; font.pixelSize: Theme.fontSmall; Layout.preferredWidth: 56 }
                                    Rectangle {
                                        Layout.fillWidth: true
                                        implicitHeight: 30
                                        radius: Theme.radiusSmall
                                        color: Theme.bgAlt
                                        border.width: 1
                                        border.color: Theme.stroke
                                        Text {
                                            anchors.centerIn: parent
                                            text: {
                                                var control = root.controlById(root.selectedId)
                                                var keys = control && control.config && control.config.keys ? control.config.keys : null
                                                return keys && keys[modelData.field] !== undefined ? wayTouchApi.keyNameForEvdev(keys[modelData.field], "key") : "—"
                                            }
                                            color: Theme.accent
                                            font.family: Theme.mono
                                            font.pixelSize: Theme.fontSmall
                                        }
                                    }
                                    ActionButton {
                                        text: qsTr("Bind")
                                        compact: true
                                        tone: "ghost"
                                        onClicked: root.beginCapture(root.selectedId, modelData.field)
                                    }
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Radius")
                                from: 0.03
                                to: 0.3
                                stepSize: 0.005
                                decimals: 3
                                value: {
                                    var control = root.controlById(root.selectedId)
                                    return control && control.config && control.config.radius !== undefined ? control.config.radius : 0.12
                                }
                                onEdited: function(value) {
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "radius": value } })
                                }
                            }
                            ToggleRow {
                                Layout.fillWidth: true
                                label: qsTr("Diagonal normalization")
                                checked: {
                                    var control = root.controlById(root.selectedId)
                                    return control && control.config && control.config.diagonal_normalize !== undefined ? control.config.diagonal_normalize : true
                                }
                                onToggled: function(value) {
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "diagonal_normalize": value } })
                                }
                            }
                        }

                        // ---- Tap options ----
                        SliderRow {
                            Layout.fillWidth: true
                            visible: root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "tap"
                            label: qsTr("Touch duration")
                            unit: " ms"
                            from: 10
                            to: 500
                            stepSize: 5
                            decimals: 0
                            value: {
                                var control = root.controlById(root.selectedId)
                                return control && control.config && control.config.touch_duration_ms !== undefined ? control.config.touch_duration_ms : 60
                            }
                            onEdited: function(value) {
                                wayTouchApi.updateControl(root.selectedId, { "config": { "touch_duration_ms": Math.round(value) } })
                            }
                        }

                        // ---- Repeat options ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "repeat_tap"
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Repeat interval")
                                unit: " ms"
                                from: 20
                                to: 500
                                stepSize: 5
                                decimals: 0
                                value: {
                                    var control = root.controlById(root.selectedId)
                                    return control && control.config && control.config.interval_ms !== undefined ? control.config.interval_ms : 100
                                }
                                onEdited: function(value) {
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "interval_ms": Math.round(value) } })
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Maximum repeat rate")
                                unit: " Hz"
                                from: 1
                                to: 50
                                stepSize: 1
                                decimals: 0
                                value: {
                                    var control = root.controlById(root.selectedId)
                                    return control && control.config && control.config.max_rate_hz !== undefined ? control.config.max_rate_hz : 25
                                }
                                onEdited: function(value) {
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "max_rate_hz": Math.round(value) } })
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Pulse down time")
                                unit: " ms"
                                from: 5
                                to: 150
                                stepSize: 5
                                decimals: 0
                                value: {
                                    var control = root.controlById(root.selectedId)
                                    return control && control.config && control.config.pulse_ms !== undefined ? control.config.pulse_ms : 35
                                }
                                onEdited: function(value) {
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "pulse_ms": Math.round(value) } })
                                }
                            }
                        }

                        // ---- Swipe options ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "swipe"
                            Text { text: qsTr("Swipe path (normalized)"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Start X")
                                from: 0.0; to: 1.0; stepSize: 0.01
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.start ? c.config.start[0] : 0.35 }
                                onEdited: function(value) {
                                    var c = root.controlById(root.selectedId)
                                    var start = c.config.start ? c.config.start.slice() : [c.position[0], c.position[1]]
                                    start[0] = value
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "start": start } })
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Start Y")
                                from: 0.0; to: 1.0; stepSize: 0.01
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.start ? c.config.start[1] : 0.5 }
                                onEdited: function(value) {
                                    var c = root.controlById(root.selectedId)
                                    var start = c.config.start ? c.config.start.slice() : [c.position[0], c.position[1]]
                                    start[1] = value
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "start": start } })
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("End X")
                                from: 0.0; to: 1.0; stepSize: 0.01
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.end ? c.config.end[0] : 0.65 }
                                onEdited: function(value) {
                                    var c = root.controlById(root.selectedId)
                                    var end = c.config.end ? c.config.end.slice() : [c.position[0], c.position[1]]
                                    end[0] = value
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "end": end } })
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("End Y")
                                from: 0.0; to: 1.0; stepSize: 0.01
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.end ? c.config.end[1] : 0.5 }
                                onEdited: function(value) {
                                    var c = root.controlById(root.selectedId)
                                    var end = c.config.end ? c.config.end.slice() : [c.position[0], c.position[1]]
                                    end[1] = value
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "end": end } })
                                }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Duration")
                                unit: " ms"
                                from: 50; to: 2000; stepSize: 10; decimals: 0
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.duration_ms !== undefined ? c.config.duration_ms : 300 }
                                onEdited: function(value) { wayTouchApi.updateControl(root.selectedId, { "config": { "duration_ms": Math.round(value) } }) }
                            }
                            ToggleRow {
                                Layout.fillWidth: true
                                label: qsTr("Continuous")
                                checked: { var c = root.controlById(root.selectedId); return !!(c && c.config && c.config.continuous === true) }
                                onToggled: function(value) { wayTouchApi.updateControl(root.selectedId, { "config": { "continuous": value } }) }
                            }
                        }

                        // ---- Zoom options ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "zoom"
                            ChoiceRow {
                                Layout.fillWidth: true
                                label: qsTr("Pinch axis")
                                options: [qsTr("Horizontal"), qsTr("Vertical")]
                                currentIndex: { var c = root.controlById(root.selectedId); return c && c.config && c.config.axis === "vertical" ? 1 : 0 }
                                onSelected: function(index) { wayTouchApi.updateControl(root.selectedId, { "config": { "axis": index === 1 ? "vertical" : "horizontal" } }) }
                            }
                            ChoiceRow {
                                Layout.fillWidth: true
                                label: qsTr("Zoom direction")
                                options: [qsTr("Zoom in (spread)"), qsTr("Zoom out (pinch)")]
                                currentIndex: { var c = root.controlById(root.selectedId); return c && c.config && c.config.direction === "out" ? 1 : 0 }
                                onSelected: function(index) { wayTouchApi.updateControl(root.selectedId, { "config": { "direction": index === 1 ? "out" : "in" } }) }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Start gap")
                                from: 0.01; to: 0.2; stepSize: 0.005; decimals: 3
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.half_gap !== undefined ? c.config.half_gap : 0.06 }
                                onEdited: function(value) { wayTouchApi.updateControl(root.selectedId, { "config": { "half_gap": value } }) }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Finger spread")
                                from: 0.02; to: 0.4; stepSize: 0.01; decimals: 2
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.spread !== undefined ? c.config.spread : 0.12 }
                                onEdited: function(value) { wayTouchApi.updateControl(root.selectedId, { "config": { "spread": value } }) }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Duration")
                                unit: " ms"
                                from: 50; to: 1000; stepSize: 10; decimals: 0
                                value: { var c = root.controlById(root.selectedId); return c && c.config && c.config.duration_ms !== undefined ? c.config.duration_ms : 200 }
                                onEdited: function(value) { wayTouchApi.updateControl(root.selectedId, { "config": { "duration_ms": Math.round(value) } }) }
                            }
                            ToggleRow {
                                Layout.fillWidth: true
                                label: qsTr("Use mouse wheel")
                                description: qsTr("Wheel notches become pinch steps instead of native Android scroll.")
                                checked: { var c = root.controlById(root.selectedId); return !!(c && c.config && c.config.wheel === true) }
                                onToggled: function(value) { wayTouchApi.updateControl(root.selectedId, { "config": { "wheel": value } }) }
                            }
                        }

                        // ---- Macro steps ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: root.controlById(root.selectedId) && ["macro", "multi_action"].indexOf(root.controlById(root.selectedId).type) >= 0
                            Text { text: qsTr("Macro steps"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Repeater {
                                model: {
                                    var c = root.controlById(root.selectedId)
                                    return c && c.config && c.config.steps ? c.config.steps : []
                                }
                                delegate: RowLayout {
                                    required property var modelData
                                    required property int index
                                    Layout.fillWidth: true
                                    spacing: 6
                                    Text {
                                        text: qsTr("Step %1").arg(index + 1)
                                        color: Theme.text
                                        font.pixelSize: Theme.fontSmall
                                        Layout.preferredWidth: 54
                                    }
                                    TextField {
                                        Layout.preferredWidth: 62
                                        text: modelData.position ? modelData.position[0].toFixed(2) : "0.50"
                                        color: Theme.accent
                                        font.family: Theme.mono
                                        font.pixelSize: Theme.fontSmall
                                        background: Rectangle { radius: 4; color: Theme.bgAlt; border.width: 1; border.color: Theme.stroke }
                                        onEditingFinished: {
                                            var c = root.controlById(root.selectedId)
                                            var steps = c.config.steps.map(function(step) { return JSON.parse(JSON.stringify(step)) })
                                            steps[index].position[0] = root.clamp01(parseFloat(text) || 0)
                                            wayTouchApi.updateControl(root.selectedId, { "config": { "steps": steps } })
                                        }
                                    }
                                    TextField {
                                        Layout.preferredWidth: 62
                                        text: modelData.position ? modelData.position[1].toFixed(2) : "0.50"
                                        color: Theme.accent
                                        font.family: Theme.mono
                                        font.pixelSize: Theme.fontSmall
                                        background: Rectangle { radius: 4; color: Theme.bgAlt; border.width: 1; border.color: Theme.stroke }
                                        onEditingFinished: {
                                            var c = root.controlById(root.selectedId)
                                            var steps = c.config.steps.map(function(step) { return JSON.parse(JSON.stringify(step)) })
                                            steps[index].position[1] = root.clamp01(parseFloat(text) || 0)
                                            wayTouchApi.updateControl(root.selectedId, { "config": { "steps": steps } })
                                        }
                                    }
                                    ActionButton {
                                        compact: true
                                        text: "×"
                                        tone: "ghost"
                                        onClicked: {
                                            var c = root.controlById(root.selectedId)
                                            if (!c || !c.config || !c.config.steps || c.config.steps.length <= 1) return
                                            var steps = c.config.steps.slice()
                                            steps.splice(index, 1)
                                            wayTouchApi.updateControl(root.selectedId, { "config": { "steps": steps } })
                                        }
                                    }
                                }
                            }
                            ActionButton {
                                compact: true
                                tone: "ghost"
                                text: qsTr("Add step")
                                onClicked: {
                                    var c = root.controlById(root.selectedId)
                                    if (!c || !c.config || !c.config.steps || c.config.steps.length >= 16) return
                                    var steps = c.config.steps.map(function(step) { return JSON.parse(JSON.stringify(step)) })
                                    var last = steps[steps.length - 1]
                                    steps.push({
                                        position: [root.clamp01(last.position[0] + 0.06), last.position[1]],
                                        duration_ms: last.duration_ms || 60,
                                        delay_ms: 0
                                    })
                                    wayTouchApi.updateControl(root.selectedId, { "config": { "steps": steps } })
                                }
                            }
                        }

                        // ---- Aim options (mirror mouse.look) ----
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            visible: root.controlById(root.selectedId) && root.controlById(root.selectedId).type === "aim"
                            Text { text: qsTr("Camera tuning (mouse.look)"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            ChoiceRow {
                                Layout.fillWidth: true
                                label: qsTr("Camera mode")
                                options: [qsTr("Touch drag"), qsTr("Relative mouse")]
                                currentIndex: {
                                    var profile = wayTouchApi.profile
                                    return profile && profile.mouse && profile.mouse.look && profile.mouse.look.mode === "relative_mouse" ? 1 : 0
                                }
                                onSelected: function(index) { wayTouchApi.setValue("mouse.look.mode", index === 1 ? "relative_mouse" : "touch_drag") }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Sensitivity X")
                                from: 0.1; to: 5.0; stepSize: 0.05
                                value: { var p = wayTouchApi.profile; return p && p.mouse && p.mouse.look ? p.mouse.look.sensitivity_x : 1 }
                                onEdited: function(value) { wayTouchApi.setValue("mouse.look.sensitivity_x", value) }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Sensitivity Y")
                                from: 0.1; to: 5.0; stepSize: 0.05
                                value: { var p = wayTouchApi.profile; return p && p.mouse && p.mouse.look ? p.mouse.look.sensitivity_y : 1 }
                                onEdited: function(value) { wayTouchApi.setValue("mouse.look.sensitivity_y", value) }
                            }
                            SliderRow {
                                Layout.fillWidth: true
                                label: qsTr("Touch scale")
                                from: 0.1; to: 3.0; stepSize: 0.05
                                value: { var p = wayTouchApi.profile; return p && p.mouse && p.mouse.look ? p.mouse.look.touch_scale : 1 }
                                onEdited: function(value) { wayTouchApi.setValue("mouse.look.touch_scale", value) }
                            }
                            ToggleRow {
                                Layout.fillWidth: true
                                label: qsTr("Invert Y")
                                checked: { var p = wayTouchApi.profile; return p && p.mouse && p.mouse.look ? p.mouse.look.invert_y : false }
                                onToggled: function(value) { wayTouchApi.setValue("mouse.look.invert_y", value) }
                            }
                        }

                        Rectangle { Layout.fillWidth: true; height: 1; color: Theme.strokeSoft }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: 8
                            ActionButton {
                                Layout.fillWidth: true
                                text: qsTr("Duplicate")
                                tone: "ghost"
                                enabled: root.selectedId.length > 0 && root.controlById(root.selectedId) && root.controlById(root.selectedId).type !== "aim"
                                onClicked: root.duplicateSelected()
                            }
                            ActionButton {
                                Layout.fillWidth: true
                                text: qsTr("Delete")
                                tone: "danger"
                                onClicked: root.deleteSelected()
                            }
                        }
                    }

                    Item { implicitHeight: 20 }
                }
            }
        }

        // ---------------- Canvas ----------------
        Rectangle {
            id: viewport
            Layout.fillWidth: true
            Layout.fillHeight: true
            color: "#070d17"
            clip: true

            readonly property real baseWidth: Math.max(280, Math.min(width - 96, (height - 96) * root.aspect))
            readonly property real baseHeight: baseWidth / root.aspect

            Flickable {
                id: flick
                anchors.fill: parent
                contentWidth: Math.max(width, canvas.width + 96)
                contentHeight: Math.max(height, canvas.height + 96)
                boundsBehavior: Flickable.StopAtBounds
                interactive: !root.dragActive
                clip: true

                Rectangle {
                    id: canvas
                    objectName: "editorCanvas"
                    width: viewport.baseWidth * root.zoom
                    height: viewport.baseHeight * root.zoom
                    x: Math.max(48, (flick.width - width) / 2)
                    y: Math.max(48, (flick.height - height) / 2)
                    color: "#0f1c2e"
                    border.width: 2
                    border.color: Theme.stroke
                    radius: 6
                    clip: true

                    // Live Waydroid screen capture (fallback: grid only)
                    Image {
                        anchors.fill: parent
                        anchors.margins: 2
                        fillMode: Image.Stretch
                        asynchronous: true
                        cache: false
                        opacity: 0.9
                        visible: status === Image.Ready
                        source: wayTouchApi.screenCapturePath.length > 0
                                ? "file://" + wayTouchApi.screenCapturePath + "?v=" + wayTouchApi.screenCaptureStamp
                                : ""
                    }

                    Text {
                        anchors.centerIn: parent
                        visible: wayTouchApi.screenCapturePath.length === 0
                        horizontalAlignment: Text.AlignHCenter
                        text: qsTr("Game screen preview\nCapture the live Waydroid screen with “Capture screen”,\nor design the layout on this proportional grid.")
                        color: Theme.faint
                        font.pixelSize: root.zoom > 1.4 ? 16 : 13
                        lineHeight: 1.3
                    }

                    // Grid
                    Canvas {
                        id: gridCanvas
                        anchors.fill: parent
                        visible: root.showGrid
                        onPaint: {
                            var ctx = getContext("2d")
                            ctx.reset()
                            if (root.gridStep <= 0.001) return
                            ctx.strokeStyle = Qt.rgba(0.31, 0.42, 0.55, 0.22)
                            ctx.lineWidth = 1
                            var stepX = width * root.gridStep
                            var stepY = height * root.gridStep
                            for (var x = stepX; x < width; x += stepX) {
                                ctx.beginPath(); ctx.moveTo(x, 0); ctx.lineTo(x, height); ctx.stroke()
                            }
                            for (var y = stepY; y < height; y += stepY) {
                                ctx.beginPath(); ctx.moveTo(0, y); ctx.lineTo(width, y); ctx.stroke()
                            }
                            ctx.strokeStyle = Qt.rgba(0.26, 0.84, 0.76, 0.45)
                            ctx.lineWidth = 1.5
                            ctx.beginPath(); ctx.moveTo(width / 2, 0); ctx.lineTo(width / 2, height); ctx.stroke()
                            ctx.beginPath(); ctx.moveTo(0, height / 2); ctx.lineTo(width, height / 2); ctx.stroke()
                        }
                        onWidthChanged: requestPaint()
                        onHeightChanged: requestPaint()
                    }
                    Connections {
                        target: root
                        function onShowGridChanged() { gridCanvas.requestPaint() }
                        function onGridStepChanged() { gridCanvas.requestPaint() }
                    }

                    // Gesture guides for every control (static hints)
                    Repeater {
                        model: root.controlsModel
                        delegate: Item {
                            required property var modelData
                            readonly property bool isAim: modelData.type === "aim"
                            readonly property bool isSwipe: modelData.type === "swipe"
                            readonly property bool isZoom: modelData.type === "zoom"

                            visible: root.hintsVisible && (isAim || isSwipe || isZoom) && modelData.visible !== false
                            anchors.fill: parent

                            // Swipe path
                            Rectangle {
                                readonly property real startX: (modelData.config && modelData.config.start ? modelData.config.start[0] : 0) * canvas.width
                                readonly property real startY: (modelData.config && modelData.config.start ? modelData.config.start[1] : 0) * canvas.height
                                readonly property real endX: (modelData.config && modelData.config.end ? modelData.config.end[0] : 0) * canvas.width
                                readonly property real endY: (modelData.config && modelData.config.end ? modelData.config.end[1] : 0) * canvas.height
                                readonly property real dx: endX - startX
                                readonly property real dy: endY - startY
                                visible: isSwipe && modelData.config && modelData.config.start && modelData.config.end
                                x: startX
                                y: startY - 1
                                height: 2
                                width: Math.hypot(dx, dy)
                                transformOrigin: Item.Left
                                rotation: Math.atan2(dy, dx) * 180 / Math.PI
                                color: Theme.alpha(Theme.amber, 0.7)
                            }
                            Rectangle {
                                visible: isSwipe && modelData.config && modelData.config.end
                                x: (modelData.config && modelData.config.end ? modelData.config.end[0] : 0) * canvas.width - 5
                                y: (modelData.config && modelData.config.end ? modelData.config.end[1] : 0) * canvas.height - 5
                                width: 10; height: 10; radius: 5
                                color: Theme.amber
                            }
                            // Zoom fingers (symmetric around center along the active pinch axis)
                            Item {
                                visible: isZoom
                                anchors.fill: parent
                                readonly property bool vertical: !!(modelData.config && modelData.config.axis === "vertical")
                                readonly property real cx: (modelData.config && modelData.config.center ? modelData.config.center[0] : modelData.position[0]) * canvas.width
                                readonly property real cy: (modelData.config && modelData.config.center ? modelData.config.center[1] : modelData.position[1]) * canvas.height
                                readonly property real halfGap: modelData.config && modelData.config.half_gap !== undefined ? modelData.config.half_gap : 0.06
                                readonly property real spread: modelData.config && modelData.config.spread !== undefined ? modelData.config.spread : 0.12
                                readonly property real offset: modelData.config && modelData.config.direction === "out" ? halfGap + spread : halfGap
                                readonly property real spanPx: offset * (vertical ? canvas.height : canvas.width)
                                Rectangle {
                                    x: parent.vertical ? parent.cx - 1 : parent.cx - parent.spanPx
                                    y: parent.vertical ? parent.cy - parent.spanPx : parent.cy - 1
                                    width: parent.vertical ? 2 : parent.spanPx * 2
                                    height: parent.vertical ? parent.spanPx * 2 : 2
                                    color: Theme.alpha("#5fd0ff", 0.55)
                                }
                                Rectangle {
                                    width: canvas.width * 0.02; height: width; radius: width / 2
                                    x: (parent.vertical ? parent.cx : parent.cx - parent.spanPx) - width / 2
                                    y: (parent.vertical ? parent.cy - parent.spanPx : parent.cy) - height / 2
                                    color: Theme.alpha("#5fd0ff", 0.85)
                                }
                                Rectangle {
                                    width: canvas.width * 0.02; height: width; radius: width / 2
                                    x: (parent.vertical ? parent.cx : parent.cx + parent.spanPx) - width / 2
                                    y: (parent.vertical ? parent.cy + parent.spanPx : parent.cy) - height / 2
                                    color: Theme.alpha("#5fd0ff", 0.85)
                                }
                            }
                        }
                    }

                    // Alignment guides
                    Repeater {
                        model: root.guideX
                        delegate: Rectangle {
                            required property var modelData
                            x: modelData * canvas.width
                            y: 0
                            width: 1
                            height: canvas.height
                            color: Theme.alpha(Theme.amber, 0.85)
                        }
                    }
                    Repeater {
                        model: root.guideY
                        delegate: Rectangle {
                            required property var modelData
                            x: 0
                            y: modelData * canvas.height
                            width: canvas.width
                            height: 1
                            color: Theme.alpha(Theme.amber, 0.85)
                        }
                    }

                    // Control delegates
                    Repeater {
                        model: root.controlsModel
                        delegate: Item {
                            id: controlItem
                            required property var modelData
                            required property int index
                            readonly property bool selected: root.selectedIds[modelData.id] === true
                            readonly property bool primary: root.selectedId === modelData.id
                            readonly property bool isDpad: modelData.type === "dpad"
                            readonly property bool isAim: modelData.type === "aim"
                            readonly property real boxWidth: Math.max(26, (isDpad && modelData.config && modelData.config.radius !== undefined
                                                                         ? modelData.config.radius * 2 * Math.min(canvas.width, canvas.height) / canvas.width
                                                                         : modelData.size[0]) * canvas.width)
                            readonly property real boxHeight: Math.max(26, (isDpad && modelData.config && modelData.config.radius !== undefined
                                                                           ? modelData.config.radius * 2 * Math.min(canvas.width, canvas.height) / canvas.height
                                                                           : modelData.size[1]) * canvas.height)
                            readonly property color tint: root.typeColor(modelData.type)

                            visible: modelData.visible !== false
                            x: modelData.position[0] * canvas.width - width / 2
                            y: modelData.position[1] * canvas.height - height / 2
                            width: boxWidth
                            height: boxHeight
                            z: selected ? 20 : 5
                            opacity: modelData.enabled === false
                                     ? 0.35
                                     : (root.overlayEnabled
                                        ? Math.max(0.15, (modelData.opacity !== undefined ? modelData.opacity : 0.6) * (0.4 + 0.6 * root.overlayOpacity))
                                        : 0.35)

                            Rectangle {
                                anchors.fill: parent
                                radius: controlItem.isAim ? 6 : (controlItem.modelData.type === "tap" || controlItem.isDpad ? width / 2 : 10)
                                color: Theme.alpha(controlItem.tint, controlItem.selected ? 0.3 : 0.18)
                                border.width: controlItem.selected ? 2.5 : 1.5
                                border.color: controlItem.selected ? Theme.accent : controlItem.tint

                                ColumnLayout {
                                    anchors.centerIn: parent
                                    width: parent.width - 6
                                    spacing: 0
                                    Text {
                                        visible: root.hintsVisible
                                        Layout.alignment: Qt.AlignHCenter
                                        text: root.typeGlyph(controlItem.modelData.type)
                                        color: controlItem.tint
                                        font.pixelSize: controlItem.isAim ? 14 : Math.min(22, controlItem.height * 0.34)
                                    }
                                    Text {
                                        visible: root.hintsVisible
                                        Layout.alignment: Qt.AlignHCenter
                                        Layout.maximumWidth: parent.width
                                        text: controlItem.modelData.label && controlItem.modelData.label.length > 0 ? controlItem.modelData.label : controlItem.modelData.id
                                        color: Theme.text
                                        font.pixelSize: Math.max(9, Math.min(12, controlItem.height * 0.24))
                                        font.bold: true
                                        elide: Text.ElideRight
                                    }
                                    Text {
                                        visible: root.hintsVisible && !controlItem.isAim
                                        Layout.alignment: Qt.AlignHCenter
                                        Layout.maximumWidth: parent.width
                                        text: controlItem.isDpad ? root.dpadKeysText(controlItem.modelData) : root.bindingText(controlItem.modelData)
                                        color: Theme.accent
                                        font.family: Theme.mono
                                        font.pixelSize: Math.max(8, Math.min(10, controlItem.height * 0.2))
                                        elide: Text.ElideRight
                                    }
                                }
                            }

                            // Select + drag
                            MouseArea {
                                id: moveArea
                                anchors.fill: parent
                                acceptedButtons: Qt.LeftButton
                                propagateComposedEvents: false
                                preventStealing: true
                                cursorShape: Qt.SizeAllCursor
                                property real startPointerX: 0
                                property real startPointerY: 0

                                onPressed: function(mouse) {
                                    var multi = (mouse.modifiers & (Qt.ControlModifier | Qt.ShiftModifier)) !== 0
                                    if (multi) root.toggleSelection(controlItem.modelData.id)
                                    else if (!controlItem.selected) root.selectOnly(controlItem.modelData.id)
                                    else root.selectedId = controlItem.modelData.id
                                    var point = mapToItem(canvas, mouse.x, mouse.y)
                                    moveArea.startPointerX = point.x
                                    moveArea.startPointerY = point.y
                                    var origins = {}
                                    var list = root.selectedList()
                                    for (var i = 0; i < list.length; ++i)
                                        origins[list[i].id] = [list[i].position[0], list[i].position[1]]
                                    root.dragOrigins = origins
                                    root.dragActive = true
                                    wayTouchApi.beginEdit()
                                }
                                onPositionChanged: function(mouse) {
                                    if (!pressed || !root.dragActive) return
                                    var point = mapToItem(canvas, mouse.x, mouse.y)
                                    var dx = (point.x - moveArea.startPointerX) / canvas.width
                                    var dy = (point.y - moveArea.startPointerY) / canvas.height
                                    var ids = Object.keys(root.dragOrigins)
                                    if (ids.length === 0) return
                                    var primaryId = controlItem.modelData.id
                                    var origin = root.dragOrigins[primaryId]
                                    var guidesX = []
                                    var guidesY = []
                                    var targetX = root.snapValue(origin[0] + dx)
                                    var targetY = root.snapValue(origin[1] + dy)
                                    if (root.snapToGrid === false) {
                                        // Alignment snapping even without grid snap.
                                    }
                                    var threshold = 0.012
                                    for (var i = 0; i < root.controlsModel.length; ++i) {
                                        var other = root.controlsModel[i]
                                        if (root.dragOrigins[other.id]) continue
                                        if (Math.abs(other.position[0] - targetX) < threshold) { targetX = other.position[0]; guidesX.push(targetX) }
                                        if (Math.abs(other.position[1] - targetY) < threshold) { targetY = other.position[1]; guidesY.push(targetY) }
                                    }
                                    if (Math.abs(0.5 - targetX) < threshold) { targetX = 0.5; guidesX.push(0.5) }
                                    if (Math.abs(0.5 - targetY) < threshold) { targetY = 0.5; guidesY.push(0.5) }
                                    root.guideX = guidesX
                                    root.guideY = guidesY
                                    var adjustedDx = targetX - origin[0]
                                    var adjustedDy = targetY - origin[1]
                                    for (var j = 0; j < ids.length; ++j) {
                                        var id = ids[j]
                                        var base = root.dragOrigins[id]
                                        wayTouchApi.updateControl(id, {
                                            position: [root.clamp01(base[0] + adjustedDx), root.clamp01(base[1] + adjustedDy)]
                                        })
                                    }
                                }
                                onReleased: {
                                    if (root.dragActive) {
                                        root.dragActive = false
                                        root.guideX = []
                                        root.guideY = []
                                        root.dragOrigins = ({})
                                        wayTouchApi.commitEdit()
                                    }
                                }
                                onCanceled: {
                                    if (root.dragActive) {
                                        root.dragActive = false
                                        root.guideX = []
                                        root.guideY = []
                                        wayTouchApi.commitEdit()
                                    }
                                }
                            }

                            // Resize handle (primary selection)
                            Rectangle {
                                visible: controlItem.primary && controlItem.modelData.type !== "swipe"
                                width: 14
                                height: 14
                                radius: 3
                                color: Theme.accent
                                border.width: 1
                                border.color: Theme.bg
                                anchors.right: parent.right
                                anchors.bottom: parent.bottom
                                anchors.rightMargin: 2
                                anchors.bottomMargin: 2
                                z: 4

                                MouseArea {
                                    id: resizeArea
                                    anchors.fill: parent
                                    cursorShape: Qt.SizeFDiagCursor
                                    preventStealing: true
                                    property real startWidth: 0
                                    property real startHeight: 0
                                    property real startX: 0
                                    property real startY: 0

                                    onPressed: function(mouse) {
                                        var point = mapToItem(canvas, mouse.x, mouse.y)
                                        resizeArea.startX = point.x
                                        resizeArea.startY = point.y
                                        resizeArea.startWidth = controlItem.boxWidth
                                        resizeArea.startHeight = controlItem.boxHeight
                                        wayTouchApi.beginEdit()
                                    }
                                    onPositionChanged: function(mouse) {
                                        if (!pressed) return
                                        var point = mapToItem(canvas, mouse.x, mouse.y)
                                        var newW = Math.max(22, resizeArea.startWidth + (point.x - resizeArea.startX) * 2)
                                        var newH = Math.max(22, resizeArea.startHeight + (point.y - resizeArea.startY) * 2)
                                        var normalizedW = Math.min(1.0, Math.max(0.02, newW / canvas.width))
                                        var normalizedH = Math.min(1.0, Math.max(0.02, newH / canvas.height))
                                        if (controlItem.modelData.type === "dpad") {
                                            var radius = (normalizedW * canvas.width / 2) / Math.min(canvas.width, canvas.height)
                                            wayTouchApi.updateControl(controlItem.modelData.id, {
                                                "size": [normalizedW, normalizedH],
                                                "config": { "radius": Math.max(0.005, Math.min(0.5, radius)) }
                                            })
                                        } else {
                                            wayTouchApi.updateControl(controlItem.modelData.id, {
                                                "size": [normalizedW, normalizedH]
                                            })
                                        }
                                    }
                                    onReleased: wayTouchApi.commitEdit()
                                    onCanceled: wayTouchApi.commitEdit()
                                }
                            }
                        }
                    }

                    // Live preview dots
                    Repeater {
                        model: root.previewRunning ? root.controlsModel : []
                        delegate: Rectangle {
                            required property var modelData
                            readonly property bool animated: ["swipe", "repeat_tap", "zoom"].indexOf(modelData.type) >= 0
                            visible: animated
                            width: 16
                            height: 16
                            radius: 8
                            color: Theme.alpha(Theme.accent, 0.85)
                            border.width: 2
                            border.color: "#ffffff"
                            x: root.previewDotX(modelData, root.previewClock) * canvas.width - width / 2
                            y: root.previewDotY(modelData, root.previewClock) * canvas.height - height / 2
                            z: 40
                        }
                    }

                    // Drop area for toolbox drag & drop
                    DropArea {
                        id: canvasDrop
                        anchors.fill: parent
                        onDropped: function(drop) {
                            if (!drop.hasText) return
                            var point = mapToItem(canvas, drop.x, drop.y)
                            var id = wayTouchApi.addControl(String(drop.text).trim(), root.snapValue(point.x / canvas.width), root.snapValue(point.y / canvas.height))
                            if (id.length > 0) root.selectOnly(id)
                            drop.accept()
                        }
                        Rectangle {
                            anchors.fill: parent
                            visible: canvasDrop.containsDrag
                            color: Theme.alpha(Theme.accent, 0.08)
                            border.width: 2
                            border.color: Theme.accent
                            radius: 6
                        }
                    }

                    // Click empty canvas to clear selection
                    MouseArea {
                        anchors.fill: parent
                        z: -1
                        acceptedButtons: Qt.LeftButton
                        onPressed: root.clearSelection()
                    }
                }
            }

            // Canvas overlays: live-screen badge + resolution label
            Rectangle {
                visible: wayTouchApi.screenPreviewEnabled
                anchors.right: parent.right
                anchors.top: parent.top
                anchors.rightMargin: 14
                anchors.topMargin: 12
                height: 26
                width: liveRow.implicitWidth + 20
                radius: 13
                color: Theme.alpha(Theme.bgAlt, 0.88)
                border.width: 1
                border.color: Theme.danger
                RowLayout {
                    id: liveRow
                    anchors.centerIn: parent
                    spacing: 6
                    Rectangle {
                        width: 8
                        height: 8
                        radius: 4
                        color: Theme.danger
                    }
                    Text {
                        text: qsTr("LIVE")
                        color: Theme.danger
                        font.pixelSize: Theme.fontTiny
                        font.bold: true
                    }
                }
            }
            Rectangle {
                anchors.left: parent.left
                anchors.bottom: parent.bottom
                anchors.leftMargin: 14
                anchors.bottomMargin: 12
                height: 26
                width: displayInfo.implicitWidth + 20
                radius: 13
                color: Theme.alpha(Theme.bgAlt, 0.88)
                border.width: 1
                border.color: Theme.stroke
                Text {
                    id: displayInfo
                    anchors.centerIn: parent
                    text: root.displayWidth + " × " + root.displayHeight + "  ·  " + root.controlsModel.length + qsTr(" controls  ·  ")
                          + qsTr("%1 selected").arg(Object.keys(root.selectedIds).length)
                    color: Theme.muted
                    font.family: Theme.mono
                    font.pixelSize: Theme.fontSmall
                }
            }
        }

        // ---------------- Toolbox ----------------
        Rectangle {
            id: toolbox
            objectName: "editorToolbox"
            Layout.preferredWidth: 232
            Layout.fillHeight: true
            color: Theme.panel
            Rectangle { anchors.left: parent.left; width: 1; height: parent.height; color: Theme.stroke }

            ScrollView {
                anchors.fill: parent
                anchors.margins: 14
                clip: true
                contentWidth: availableWidth

                ColumnLayout {
                    width: parent.width
                    spacing: 8

                    Text {
                        text: qsTr("Toolbox")
                        color: Theme.text
                        font.pixelSize: Theme.fontTitle
                        font.bold: true
                    }
                    Text {
                        text: qsTr("Drag a tool onto the game screen, or click it to add at the centre.")
                        color: Theme.muted
                        font.pixelSize: Theme.fontSmall
                        wrapMode: Text.WordWrap
                        Layout.fillWidth: true
                    }

                    Repeater {
                        model: [
                            { type: "tap", label: qsTr("Tap Spot"), hint: qsTr("One key → one touch point") },
                            { type: "repeat_tap", label: qsTr("Repeated Tap"), hint: qsTr("Rapid fire while held/toggled") },
                            { type: "dpad", label: qsTr("D-Pad"), hint: qsTr("8-direction virtual joystick") },
                            { type: "aim", label: qsTr("Aim / Camera"), hint: qsTr("Mouse look + pinch region") },
                            { type: "swipe", label: qsTr("Swipe"), hint: qsTr("Animated drag gesture") },
                            { type: "zoom", label: qsTr("Zoom"), hint: qsTr("Two-finger pinch / wheel") },
                            { type: "macro", label: qsTr("Macro"), hint: qsTr("Timed multi-touch sequence") }
                        ]
                        delegate: Rectangle {
                            id: tile
                            required property var modelData
                            Layout.fillWidth: true
                            implicitHeight: 62
                            radius: Theme.radiusSmall
                            color: tileArea.containsMouse ? Theme.panelAlt : Theme.bgAlt
                            border.width: 1
                            border.color: tileArea.containsMouse ? root.typeColor(modelData.type) : Theme.strokeSoft
                            readonly property bool alreadyHasAim: modelData.type === "aim" && root.controlsModel.some(function(c) { return c.type === "aim" })

                            RowLayout {
                                anchors.fill: parent
                                anchors.leftMargin: 10
                                anchors.rightMargin: 8
                                spacing: 10
                                Rectangle {
                                    width: 32
                                    height: 32
                                    radius: 16
                                    color: Theme.alpha(root.typeColor(tile.modelData.type), 0.16)
                                    border.width: 1
                                    border.color: root.typeColor(tile.modelData.type)
                                    Text {
                                        anchors.centerIn: parent
                                        text: root.typeGlyph(tile.modelData.type)
                                        color: root.typeColor(tile.modelData.type)
                                        font.pixelSize: 15
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true
                                    spacing: 0
                                    Text { text: tile.modelData.label; color: Theme.text; font.pixelSize: Theme.fontBody; font.bold: true }
                                    Text {
                                        text: tile.alreadyHasAim ? qsTr("Already defined") : tile.modelData.hint
                                        color: Theme.muted
                                        font.pixelSize: Theme.fontTiny
                                        elide: Text.ElideRight
                                        Layout.fillWidth: true
                                    }
                                }
                                ActionButton {
                                    compact: true
                                    text: "+"
                                    tone: "ghost"
                                    enabled: !tile.alreadyHasAim
                                    onClicked: {
                                        var offset = (root.controlsModel.length % 6) * 0.02
                                        var id = wayTouchApi.addControl(tile.modelData.type, root.clamp01(0.5 + offset), root.clamp01(0.5 + offset))
                                        if (id.length > 0) root.selectOnly(id)
                                    }
                                }
                            }

                            MouseArea {
                                id: tileArea
                                anchors.fill: parent
                                anchors.rightMargin: 52
                                hoverEnabled: true
                                cursorShape: Qt.OpenHandCursor
                                acceptedButtons: Qt.LeftButton
                                drag.target: dragGhost
                                drag.threshold: 8
                                onPressed: {
                                    dragGhost.controlType = tile.modelData.type
                                    dragGhost.label = tile.modelData.label
                                    dragGhost.x = tileArea.mapToItem(root, 0, 0).x + tileArea.width / 2
                                    dragGhost.y = tileArea.mapToItem(root, 0, 0).y
                                    dragGhost.visible = true
                                }
                                onPositionChanged: {
                                    if (pressed && drag.active && !dragGhost.toolboxDragging) {
                                        dragGhost.toolboxDragging = true
                                    }
                                }
                                onReleased: { dragGhost.toolboxDragging = false; dragGhost.visible = false }
                                onCanceled: { dragGhost.toolboxDragging = false; dragGhost.visible = false }
                            }
                        }
                    }

                    Rectangle { Layout.fillWidth: true; height: 1; color: Theme.strokeSoft }

                    Text { text: qsTr("Shortcuts"); color: Theme.muted; font.pixelSize: Theme.fontSmall }
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("Del — remove selected\nCtrl+D — duplicate\nArrow keys — nudge\nCtrl+Z / Ctrl+Y — undo / redo\nCtrl or Shift + click — multi-select\nWheel / + − — zoom")
                        color: Theme.muted
                        font.pixelSize: Theme.fontSmall
                        lineHeight: 1.25
                    }
                }
            }
        }
    }

    // Floating drag ghost for toolbox drag & drop
    Rectangle {
        id: dragGhost
        property string controlType: "tap"
        property string label: ""
        property bool toolboxDragging: false
        parent: root
        visible: false
        z: 600
        width: 132
        height: 42
        radius: Theme.radiusSmall
        color: Theme.panelAlt
        border.width: 2
        border.color: root.typeColor(controlType)
        opacity: 0.92
        Drag.active: dragGhost.toolboxDragging
        Drag.hotSpot.x: 24
        Drag.hotSpot.y: 21
        Drag.mimeData: ({ "text/plain": controlType })
        Drag.dragType: Drag.Automatic
        Drag.onDragFinished: { dragGhost.toolboxDragging = false; dragGhost.visible = false }
        Drag.keys: ["text/plain"]
        Text {
            anchors.centerIn: parent
            text: root.typeGlyph(dragGhost.controlType) + "  " + dragGhost.label
            color: Theme.text
            font.pixelSize: Theme.fontSmall
            font.bold: true
        }
    }

    // ------------------------------------------------------------------
    // Keyboard / mouse binding capture overlay
    // ------------------------------------------------------------------
    Rectangle {
        id: captureOverlay
        objectName: "editorCaptureOverlay"
        visible: root.captureTarget.length > 0
        anchors.fill: parent
        z: 500
        color: Theme.alpha("#050b14", 0.72)
        focus: visible

        Keys.onPressed: function(event) {
            var code = wayTouchApi.evdevCodeForQtKey(event.key, event.text ? event.text : "")
            if (code >= 0) {
                root.applyCapturedBinding(root.captureTarget, root.captureField, "key", code)
                root.captureTarget = ""
            }
            event.accepted = true
        }
        Keys.onEscapePressed: { root.captureTarget = "" }

        MouseArea {
            anchors.fill: parent
            acceptedButtons: Qt.AllButtons
            onPressed: function(mouse) {
                var code = -1
                if (mouse.button === Qt.LeftButton) code = 272
                else if (mouse.button === Qt.RightButton) code = 273
                else if (mouse.button === Qt.MiddleButton) code = 274
                else if (mouse.button === Qt.BackButton) code = 275
                else if (mouse.button === Qt.ForwardButton) code = 276
                if (code >= 0) {
                    if (root.captureField === "binding" || root.captureField === "hold_button")
                        root.applyCapturedBinding(root.captureTarget, root.captureField, "mouse", code)
                    root.captureTarget = ""
                }
            }
        }

        Rectangle {
            anchors.centerIn: parent
            width: 460
            height: 190
            radius: Theme.radius
            color: Theme.panel
            border.width: 1
            border.color: Theme.accent

            ColumnLayout {
                anchors.fill: parent
                anchors.margins: 24
                spacing: 10
                Text {
                    text: qsTr("Bind an input")
                    color: Theme.text
                    font.pixelSize: Theme.fontTitle
                    font.bold: true
                }
                Text {
                    Layout.fillWidth: true
                    wrapMode: Text.WordWrap
                    text: root.captureField === "binding" && root.controlById(root.captureTarget) && root.controlById(root.captureTarget).type === "aim"
                          ? qsTr("Press a mouse button (left, right, middle, side or extra) to activate camera aim.")
                          : root.captureField === "binding"
                            ? qsTr("Press a keyboard key or click a mouse button. Reserved keys (F1, F2, Ctrl, Alt, Esc) and keys already in use are rejected.")
                            : qsTr("Press a keyboard direction key (%1).").arg(root.captureField)
                    color: Theme.muted
                    font.pixelSize: Theme.fontBody
                }
                RowLayout {
                    spacing: 10
                    ActionButton {
                        text: qsTr("Cancel")
                        tone: "ghost"
                        onClicked: root.captureTarget = ""
                    }
                }
            }
        }
    }

    // ------------------------------------------------------------------
    // Footer
    // ------------------------------------------------------------------
    Rectangle {
        id: footer
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.bottom: parent.bottom
        height: 30
        color: Theme.bgAlt
        z: 10
        Rectangle { anchors.top: parent.top; width: parent.width; height: 1; color: Theme.stroke }

        RowLayout {
            anchors.fill: parent
            anchors.leftMargin: 16
            anchors.rightMargin: 16
            spacing: 14
            Text {
                Layout.fillWidth: true
                text: wayTouchApi.statusMessage
                color: Theme.muted
                font.pixelSize: Theme.fontSmall
                elide: Text.ElideRight
            }
            Text {
                visible: !(wayTouchApi.gameControls && wayTouchApi.gameControls.enabled !== false)
                text: qsTr("Game Controls are disabled")
                color: Theme.danger
                font.pixelSize: Theme.fontSmall
                font.bold: true
            }
            Text {
                text: wayTouchApi.dirty ? qsTr("Unsaved changes") : qsTr("All changes saved")
                color: wayTouchApi.dirty ? Theme.amber : Theme.good
                font.pixelSize: Theme.fontSmall
            }
            Text {
                text: qsTr("Undo %1 · Redo %2").arg(wayTouchApi.undoDepth, wayTouchApi.redoDepth)
                color: Theme.faint
                font.pixelSize: Theme.fontSmall
            }
        }
    }

    CalibrationDialog {
        id: calibrationDialog
        gameName: wayTouchApi.profile && wayTouchApi.profile.game && wayTouchApi.profile.game.length > 0
                  ? wayTouchApi.profile.game : qsTr("Free Fire")
        onRequestLiveScreen: function(enabled) { wayTouchApi.setScreenPreviewEnabled(enabled) }
    }
}
