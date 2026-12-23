import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../components"

Item {
    id: page
    objectName: "gameControlsPage"
    property bool showAdvanced: false
    property string schemeNameDraft: ""

    function lookValue(key, fallback) {
        var profile = wayTouchApi.profile
        if (profile && profile.mouse && profile.mouse.look && profile.mouse.look[key] !== undefined)
            return profile.mouse.look[key]
        return fallback
    }

    function schemeIndex() {
        var active = wayTouchApi.activeScheme
        for (var i = 0; i < wayTouchApi.schemes.length; ++i)
            if (wayTouchApi.schemes[i].id === active) return i
        return 0
    }

    function schemeNames() {
        return wayTouchApi.schemes.map(function(item) { return item.name })
    }

    function profileIndex() {
        for (var i = 0; i < wayTouchApi.profiles.length; ++i)
            if (wayTouchApi.profiles[i].path === wayTouchApi.profilePath) return i
        return 0
    }

    function profileNames() {
        return wayTouchApi.profiles.map(function(item) { return item.name })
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
                title: qsTr("Game Controls")
                subtitle: qsTr("Master switches, control scheme and sensitivity for the active profile. Everything here is wired to the Rust input engine.")
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Game Controls")
                subtitle: qsTr("Disabling Game Controls makes every mapped touch control inert while the mouse camera keeps working. Hiding on-screen controls only hides the editor overlay.")

                ToggleRow {
                    objectName: "gameControlsEnabledSwitch"
                    Layout.fillWidth: true
                    label: qsTr("Enable Game Controls")
                    description: qsTr("Master switch for tap, repeated tap, D-Pad, swipe, zoom and macro controls.")
                    checked: wayTouchApi.gameControls.enabled !== undefined ? wayTouchApi.gameControls.enabled : true
                    onToggled: function(value) { wayTouchApi.setGameControlsEnabled(value) }
                }
                ToggleRow {
                    Layout.fillWidth: true
                    label: qsTr("Show on-screen controls")
                    description: qsTr("Shows the passive in-game controls overlay on Android while the controller runs, and control hints in the editor. Values above 0.8 are capped on Android 12+ to keep touches passing through.")
                    checked: wayTouchApi.gameControls.show_overlay !== undefined ? wayTouchApi.gameControls.show_overlay : true
                    onToggled: function(value) { wayTouchApi.setShowOverlay(value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Controls opacity")
                    description: qsTr("Opacity of the on-screen control overlay. Key mapping is not affected.")
                    from: 0.05
                    to: 1.0
                    stepSize: 0.05
                    value: wayTouchApi.gameControls.overlay_opacity !== undefined ? wayTouchApi.gameControls.overlay_opacity : 0.6
                    onEdited: function(value) { wayTouchApi.setOverlayOpacity(value) }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Control scheme")
                subtitle: qsTr("Each profile can hold several control schemes for the same game.")

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme.gap
                    ComboBox {
                        id: schemePicker
                        objectName: "schemePicker"
                        Layout.preferredWidth: 300
                        model: page.schemeNames()
                        currentIndex: page.schemeIndex()
                        onActivated: function(index) {
                            if (wayTouchApi.schemes[index]) wayTouchApi.setActiveScheme(wayTouchApi.schemes[index].id)
                        }
                    }
                    ActionButton {
                        text: qsTr("Delete scheme")
                        enabled: wayTouchApi.schemes.length > 1
                        tone: "ghost"
                        onClicked: wayTouchApi.deleteScheme(wayTouchApi.activeScheme)
                    }
                    Item { Layout.fillWidth: true }
                    TextField {
                        id: schemeNameField
                        Layout.preferredWidth: 220
                        placeholderText: qsTr("New scheme name")
                        placeholderTextColor: Theme.faint
                        color: Theme.text
                        background: Rectangle {
                            radius: Theme.radiusSmall
                            color: Theme.bgAlt
                            border.width: 1
                            border.color: schemeNameField.activeFocus ? Theme.accent : Theme.stroke
                        }
                    }
                    ActionButton {
                        text: qsTr("Add scheme")
                        tone: "ghost"
                        onClicked: {
                            if (wayTouchApi.addScheme(schemeNameField.text).length > 0) schemeNameField.text = ""
                        }
                    }
                    ActionButton {
                        text: qsTr("Rename")
                        tone: "ghost"
                        onClicked: {
                            if (schemeNameField.text.trim().length > 0)
                                wayTouchApi.renameScheme(wayTouchApi.activeScheme, schemeNameField.text)
                        }
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Profiles and bindings")
                subtitle: qsTr("A keyboard profile is a complete control scheme: bindings, layout and sensitivity.")

                ChoiceRow {
                    Layout.fillWidth: true
                    label: qsTr("Keyboard profile")
                    description: qsTr("Switch the active game profile.")
                    options: page.profileNames()
                    currentIndex: page.profileIndex()
                    onSelected: function(index) {
                        if (wayTouchApi.profiles[index]) wayTouchApi.loadProfile(wayTouchApi.profiles[index].path)
                    }
                }
                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    Rectangle {
                        Layout.fillWidth: true
                        implicitHeight: 40
                        radius: Theme.radiusSmall
                        color: Theme.bgAlt
                        border.width: 1
                        border.color: Theme.strokeSoft
                        Text {
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.left: parent.left
                            anchors.leftMargin: 12
                            text: qsTr("Gamepad profile: reserved for a future release — gamepad mapping is not implemented yet.")
                            color: Theme.faint
                            font.pixelSize: Theme.fontSmall
                        }
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Mouse sensitivity")
                subtitle: qsTr("Applied live by the camera engine (mouse.look) of the active profile.")

                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Mouse Sensitivity X")
                    from: 0.1
                    to: 5.0
                    stepSize: 0.05
                    value: page.lookValue("sensitivity_x", 1.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.sensitivity_x", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Mouse Sensitivity Y")
                    from: 0.1
                    to: 5.0
                    stepSize: 0.05
                    value: page.lookValue("sensitivity_y", 1.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.sensitivity_y", value) }
                }
                SliderRow {
                    Layout.fillWidth: true
                    label: qsTr("Aim sensitivity")
                    description: qsTr("Android pixels moved per raw mouse count during a touch-drag camera gesture.")
                    from: 0.1
                    to: 3.0
                    stepSize: 0.05
                    value: page.lookValue("touch_scale", 1.0)
                    onEdited: function(value) { wayTouchApi.setValue("mouse.look.touch_scale", value) }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: page.showAdvanced ? qsTr("Hide advanced mouse settings") : qsTr("Advanced mouse settings")
                        tone: "ghost"
                        onClicked: page.showAdvanced = !page.showAdvanced
                    }
                    ActionButton {
                        text: qsTr("Reset sensitivity")
                        tone: "ghost"
                        onClicked: {
                            wayTouchApi.setValue("mouse.look.sensitivity_x", 1.0)
                            wayTouchApi.setValue("mouse.look.sensitivity_y", 1.0)
                            wayTouchApi.setValue("mouse.look.touch_scale", 1.0)
                        }
                    }
                }

                ColumnLayout {
                    visible: page.showAdvanced
                    Layout.fillWidth: true
                    spacing: 10
                    Rectangle { Layout.fillWidth: true; height: 1; color: Theme.strokeSoft }

                    ChoiceRow {
                        Layout.fillWidth: true
                        label: qsTr("Camera mode")
                        options: [qsTr("Touch drag"), qsTr("Relative mouse")]
                        currentIndex: page.lookValue("mode", "touch_drag") === "relative_mouse" ? 1 : 0
                        onSelected: function(index) { wayTouchApi.setValue("mouse.look.mode", index === 1 ? "relative_mouse" : "touch_drag") }
                    }
                    ChoiceRow {
                        Layout.fillWidth: true
                        label: qsTr("Activation mode")
                        options: [qsTr("Hold"), qsTr("Toggle")]
                        currentIndex: page.lookValue("activation_mode", "hold") === "toggle" ? 1 : 0
                        onSelected: function(index) { wayTouchApi.setValue("mouse.look.activation_mode", index === 1 ? "toggle" : "hold") }
                    }
                    ToggleRow {
                        Layout.fillWidth: true
                        label: qsTr("Invert Y")
                        checked: page.lookValue("invert_y", false)
                        onToggled: function(value) { wayTouchApi.setValue("mouse.look.invert_y", value) }
                    }
                    ToggleRow {
                        Layout.fillWidth: true
                        label: qsTr("Edge recenter")
                        checked: page.lookValue("edge_recenter", true)
                        onToggled: function(value) { wayTouchApi.setValue("mouse.look.edge_recenter", value) }
                    }
                    ToggleRow {
                        Layout.fillWidth: true
                        label: qsTr("Mouse acceleration")
                        checked: page.lookValue("acceleration", {enabled: false}).enabled === true
                        onToggled: function(value) { wayTouchApi.setValue("mouse.look.acceleration.enabled", value) }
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
                        label: qsTr("Motion rate cap")
                        unit: " Hz"
                        from: 30
                        to: 1000
                        stepSize: 10
                        decimals: 0
                        value: page.lookValue("rate_cap_hz", 240)
                        onEdited: function(value) { wayTouchApi.setValue("mouse.look.rate_cap_hz", Math.round(value)) }
                    }
                    ActionButton {
                        text: qsTr("Open full Mouse Settings")
                        tone: "ghost"
                        onClicked: window.sectionIndex = 4
                    }
                }
            }

            Card {
                Layout.fillWidth: true
                heading: qsTr("Layout actions")

                Flow {
                    Layout.fillWidth: true
                    spacing: 10
                    ActionButton {
                        text: qsTr("Open Controls Editor")
                        tone: "primary"
                        onClicked: window.openControlsEditor()
                    }
                    ActionButton {
                        text: qsTr("Reset controls")
                        tone: "ghost"
                        onClicked: wayTouchApi.resetProfile("")
                    }
                    ActionButton {
                        text: qsTr("Validate profile")
                        tone: "ghost"
                        onClicked: wayTouchApi.validateProfile()
                    }
                    ActionButton {
                        text: qsTr("Save profile")
                        enabled: wayTouchApi.dirty
                        onClicked: wayTouchApi.saveProfile()
                    }
                }
            }

            Item { implicitHeight: 24 }
        }
    }
}
