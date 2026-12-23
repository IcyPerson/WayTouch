import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "mouseSettingsPage"

    function mouseValue(key, fallback) {
        var profile = wayTouchApi.profile
        if (profile && profile.mouse && profile.mouse[key] !== undefined)
            return profile.mouse[key]
        return fallback
    }

    function cursorValue(key, fallback) {
        var profile = wayTouchApi.profile
        if (profile && profile.mouse && profile.mouse.cursor && profile.mouse.cursor[key] !== undefined)
            return profile.mouse.cursor[key]
        return fallback
    }

    function lookValue(key, fallback) {
        var profile = wayTouchApi.profile
        if (profile && profile.mouse && profile.mouse.look && profile.mouse.look[key] !== undefined)
            return profile.mouse.look[key]
        return fallback
    }

    function accelValue(key, fallback) {
        var look = page.lookValue("acceleration", null)
        if (look && look[key] !== undefined) return look[key]
        return fallback
    }

    function boundsValue(index, fallback) {
        var bounds = page.lookValue("touch_bounds", null)
        if (bounds && bounds.length === 4) return bounds[index]
        return fallback
    }

    function anchorValue(index, fallback) {
        var anchor = page.lookValue("touch_anchor", null)
        if (anchor && anchor.length === 2) return anchor[index]
        return fallback
    }

    function setBound(index, value) {
        var bounds = page.lookValue("touch_bounds", [0.52, 0.06, 0.98, 0.94]).slice()
        bounds[index] = Math.max(0, Math.min(1, value))
        wayTouchApi.setValue("mouse.look.touch_bounds", bounds)
    }

    function setAnchor(index, value) {
        var anchor = page.lookValue("touch_anchor", [0.76, 0.55]).slice()
        anchor[index] = Math.max(0, Math.min(1, value))
        wayTouchApi.setValue("mouse.look.touch_anchor", anchor)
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
                title: qsTr("Mouse Settings")
                subtitle: qsTr("Pointer forwarding, custom Android cursor and the Aim / Touch-drag camera engine of the active profile.")
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Presets")

                Flow {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: qsTr("FPS camera")
                        tone: "ghost"
                        onClicked: wayTouchApi.setLookPreset("fps")
                    }
                    ActionButton {
                        text: qsTr("RPG camera")
                        tone: "ghost"
                        onClicked: wayTouchApi.setLookPreset("rpg")
                    }
                    ActionButton {
                        text: qsTr("MOBA camera")
                        tone: "ghost"
                        onClicked: wayTouchApi.setLookPreset("moba")
                    }
                    ActionButton {
                        text: qsTr("Mobile shooter")
                        tone: "ghost"
                        onClicked: wayTouchApi.setMousePreset("mobile_shooter")
                    }
                    ActionButton {
                        text: qsTr("Native relative")
                        tone: "ghost"
                        onClicked: wayTouchApi.setMousePreset("native_relative")
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Pointer forwarding")
                subtitle: qsTr("Native Android mouse events are forwarded over the WTM3 channel (port 27186).")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Forward mouse to Android")
                    description: qsTr("Relative movement, buttons and scroll (WTM3).")
                    checked: page.mouseValue("enabled", true)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.enabled", value) }
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Native mouse buttons")
                    description: qsTr("Forward unmapped mouse buttons to Android as native clicks.")
                    checked: page.mouseValue("native_buttons", true)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.native_buttons", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Cursor speed")
                    description: qsTr("Scale factor for the virtual Linux mouse (uinput).")
                    from: 0.1
                    to: 5.0
                    stepSize: 0.05
                    value: page.mouseValue("cursor_speed", 2.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.cursor_speed", value) }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Custom Android cursor")
                subtitle: qsTr("Drawn by the Android service at the authoritative cursor position.")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Show custom cursor")
                    checked: page.cursorValue("enabled", true)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.cursor.enabled", value) }
                }
                ChoiceRow {
                    Layout.fillWidth: true
                    label: qsTr("Cursor style")
                    options: [qsTr("Crosshair"), qsTr("Pointer"), qsTr("Dot")]
                    currentIndex: { var s = page.cursorValue("style", "crosshair"); return s === "pointer" ? 1 : (s === "dot" ? 2 : 0) }
                    onSelected: function(index) { wayTouchApi.setValue("mouse.cursor.style", ["crosshair", "pointer", "dot"][index]) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Cursor size")
                    unit: " px"
                    from: 8
                    to: 96
                    stepSize: 2
                    decimals: 0
                    value: page.cursorValue("size", 28)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.cursor.size", value) }
                }
                FieldRow {
                    Layout.fillWidth: true
                    label: qsTr("Cursor color")
                    description: qsTr("Hex color, for example #ff3158.")
                    monospace: true
                    text: page.cursorValue("color", "#ff3158")
                    onAccepted: wayTouchApi.setValue("mouse.cursor.color", text)
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Hide while aiming")
                    checked: page.cursorValue("hide_while_aiming", true)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.cursor.hide_while_aiming", value) }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Aim / camera engine")
                subtitle: qsTr("Touch drag injects a dedicated camera finger; relative mouse forwards raw motion. This engine is untouched from the original low-latency implementation.")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Enable camera control")
                    description: qsTr("Disabling removes the Aim / Camera control from the editor.")
                    checked: page.lookValue("enabled", true)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.look.enabled", value) }
                }
                ChoiceRow {
                    Layout.fillWidth: true
                    label: qsTr("Camera mode")
                    options: [qsTr("Touch drag"), qsTr("Relative mouse")]
                    currentIndex: page.lookValue("mode", "touch_drag") === "relative_mouse" ? 1 : 0
                    onSelected: function(index) { wayTouchApi.setValue("mouse.look.mode", index === 1 ? "relative_mouse" : "touch_drag") }
                }
                ChoiceRow {
                    Layout.fillWidth: true
                    label: qsTr("Activation button")
                    description: qsTr("Mouse button that activates the camera gesture / F2 toggles Aim lock.")
                    options: [qsTr("Left button (272)"), qsTr("Right button (273)"), qsTr("Middle button (274)"), qsTr("Side button (275)"), qsTr("Extra button (276)")]
                    currentIndex: Math.max(0, Math.min(4, page.lookValue("hold_button", 273) - 272))
                    onSelected: function(index) { wayTouchApi.setValue("mouse.look.hold_button", 272 + index) }
                }
                ChoiceRow {
                    Layout.fillWidth: true
                    label: qsTr("Activation mode")
                    options: [qsTr("Hold"), qsTr("Toggle")]
                    currentIndex: page.lookValue("activation_mode", "hold") === "toggle" ? 1 : 0
                    onSelected: function(index) { wayTouchApi.setValue("mouse.look.activation_mode", index === 1 ? "toggle" : "hold") }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Sensitivity X")
                    from: 0.1
                    to: 5.0
                    stepSize: 0.05
                    value: page.lookValue("sensitivity_x", 1.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.sensitivity_x", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Sensitivity Y")
                    from: 0.1
                    to: 5.0
                    stepSize: 0.05
                    value: page.lookValue("sensitivity_y", 1.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.sensitivity_y", value) }
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Invert Y")
                    checked: page.lookValue("invert_y", false)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.look.invert_y", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Smoothing")
                    from: 0.0
                    to: 0.95
                    stepSize: 0.05
                    value: page.lookValue("smoothing", 0.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.smoothing", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Deadzone")
                    unit: " counts"
                    from: 0.0
                    to: 8.0
                    stepSize: 0.25
                    value: page.lookValue("deadzone", 0.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.deadzone", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Touch scale (Aim sensitivity)")
                    from: 0.1
                    to: 3.0
                    stepSize: 0.05
                    value: page.lookValue("touch_scale", 1.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.touch_scale", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Motion rate cap")
                    unit: " Hz"
                    from: 30
                    to: 1000
                    stepSize: 10
                    decimals: 0
                    value: page.lookValue("rate_cap_hz", 240)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.rate_cap_hz", Math.round(value)) }
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Edge recenter")
                    description: qsTr("Recenter the camera finger before it reaches the edge of the touch bounds.")
                    checked: page.lookValue("edge_recenter", true)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.look.edge_recenter", value) }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Acceleration")
                subtitle: qsTr("Velocity-aware gain curve for relative mouse motion.")

                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Enable acceleration")
                    checked: page.accelValue("enabled", false)
                    onToggled: function(value) { wayTouchApi.setValue("mouse.look.acceleration.enabled", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Threshold")
                    description: qsTr("Raw counts per millisecond before acceleration starts.")
                    from: 0.1
                    to: 10.0
                    stepSize: 0.1
                    value: page.accelValue("threshold", 1.2)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.acceleration.threshold", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Maximum gain")
                    from: 1.0
                    to: 5.0
                    stepSize: 0.1
                    value: page.accelValue("max_gain", 2.5)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.acceleration.max_gain", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Exponent")
                    from: 0.5
                    to: 3.0
                    stepSize: 0.05
                    value: page.accelValue("exponent", 1.35)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.acceleration.exponent", value) }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Camera touch region")
                subtitle: qsTr("Normalized anchor and bounds of the camera finger. The Aim / Camera control in the editor edits the same values.")

                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Anchor X")
                    from: 0.0
                    to: 1.0
                    stepSize: 0.01
                    value: page.anchorValue(0, 0.76)
                    onEdited: function(value) { page.setAnchor(0, value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Anchor Y")
                    from: 0.0
                    to: 1.0
                    stepSize: 0.01
                    value: page.anchorValue(1, 0.55)
                    onEdited: function(value) { page.setAnchor(1, value) }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 18
                    Repeater {
                        model: [qsTr("Left"), qsTr("Top"), qsTr("Right"), qsTr("Bottom")]
                        delegate: ColumnLayout {
                            required property string modelData
                            required property int index
                            Layout.fillWidth: true
                            spacing: 2
                            Text { text: modelData; color: Theme.muted; font.pixelSize: Theme.fontSmall }
                            Slider {
                                Layout.fillWidth: true
                                from: 0.0
                                to: 1.0
                                stepSize: 0.01
                                value: page.boundsValue(index, [0.52, 0.06, 0.98, 0.94][index])
                                onPressedChanged: if (!pressed) page.setBound(index, value)
                            }
                        }
                    }
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
