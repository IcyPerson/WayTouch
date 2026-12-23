use crate::controls::{
    ControlActivation, ControlBinding, ControlConfig, ControlType, ZoomAxis, ZoomDirection,
    validate_controls,
};
use crate::input::{DeviceMessage, InputFrame, RawInputEvent, is_event_node};
use crate::mouse::{AimActivationMode, MouseConfig};
use crate::protocol::{Action, Frame, MAX_POINTERS, Pointer};
use evdev::{EventType, KeyCode};
use serde::{Deserialize, Serialize};
use std::collections::{HashMap, HashSet};
use std::fs::{self, OpenOptions};
use std::io::Write;
use std::path::{Path, PathBuf};
use std::str::FromStr;

const EV_KEY: u16 = EventType::KEY.0;
const INPUT_DOWN: i32 = 1;
const INPUT_UP: i32 = 0;

/// Keyboard codes reserved by the controller: F1 capture, F2 camera lock and
/// the Ctrl+Alt+Esc emergency chord. Movement keys and bindings must avoid them.
const RESERVED_EMERGENCY_CODES: [u16; 7] = [
    KeyCode::KEY_LEFTCTRL.0,
    KeyCode::KEY_RIGHTCTRL.0,
    KeyCode::KEY_LEFTALT.0,
    KeyCode::KEY_RIGHTALT.0,
    KeyCode::KEY_ESC.0,
    KeyCode::KEY_F1.0,
    KeyCode::KEY_F2.0,
];

/// Shared button-name limit across Rust, the Android service, and both editors.
const MAX_BUTTON_NAME_LENGTH: usize = 40;

/// Profile file schema understood by this host. Every saved profile records
/// the version it was written with; a missing `schema_version` means the
/// original version 1 format. Version 2 adds the generic `controls` array
/// while keeping `buttons` and `movement` as wire/Android projections, so a
/// version 1 profile is migrated transparently on load. Unknown fields are
/// tolerated instead of rejected, so a profile saved by a newer WayTouch
/// still loads here after the fields it does not know are ignored.
pub(crate) const PROFILE_SCHEMA_VERSION: u32 = 2;

fn current_profile_schema_version() -> u32 {
    PROFILE_SCHEMA_VERSION
}

/// Parse a canonical evdev name such as `KEY_SPACE` or `BTN_LEFT` (case
/// insensitive) into its Linux event code.
fn parse_input_code_name(name: &str) -> Result<u16, String> {
    let normalized = name.trim().to_ascii_uppercase();
    KeyCode::from_str(&normalized)
        .map(|code| code.0)
        .map_err(|_| {
            format!(
                "unknown input code name '{name}': use a Linux KEY_*/BTN_* name \
             (for example KEY_SPACE or BTN_LEFT) or a numeric event code"
            )
        })
}

/// Profile input codes accept two writings: the raw Linux event code
/// (`57`) and the canonical evdev name (`KEY_SPACE`). Serialization always
/// writes the numeric code, so the Android layout channel, both editors and
/// hand-edited profiles keep one stable wire representation.
pub(crate) fn deserialize_input_code<'de, D>(deserializer: D) -> Result<u16, D::Error>
where
    D: serde::Deserializer<'de>,
{
    struct InputCodeVisitor;

    impl<'de> serde::de::Visitor<'de> for InputCodeVisitor {
        type Value = u16;

        fn expecting(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
            formatter.write_str("a Linux input code number or a KEY_*/BTN_* name")
        }

        fn visit_u64<E: serde::de::Error>(self, value: u64) -> Result<u16, E> {
            u16::try_from(value)
                .map_err(|_| E::custom(format!("input code {value} is outside 0..=65535")))
        }

        fn visit_i64<E: serde::de::Error>(self, value: i64) -> Result<u16, E> {
            u16::try_from(value)
                .map_err(|_| E::custom(format!("input code {value} is outside 0..=65535")))
        }

        fn visit_str<E: serde::de::Error>(self, value: &str) -> Result<u16, E> {
            parse_input_code_name(value).map_err(E::custom)
        }
    }

    deserializer.deserialize_any(InputCodeVisitor)
}

/// `Option<u16>` variant of [`deserialize_input_code`] for layout fields that
/// are absent in the original position-only Android layout schema.
pub(crate) fn deserialize_optional_input_code<'de, D>(
    deserializer: D,
) -> Result<Option<u16>, D::Error>
where
    D: serde::Deserializer<'de>,
{
    match Option::<serde_json::Value>::deserialize(deserializer)? {
        None | Some(serde_json::Value::Null) => Ok(None),
        Some(serde_json::Value::Number(number)) => number
            .as_u64()
            .and_then(|value| u16::try_from(value).ok())
            .map(Some)
            .ok_or_else(|| {
                serde::de::Error::custom(format!("input code {number} is outside 0..=65535"))
            }),
        Some(serde_json::Value::String(name)) => parse_input_code_name(&name)
            .map(Some)
            .map_err(serde::de::Error::custom),
        Some(other) => Err(serde::de::Error::custom(format!(
            "input code must be a number or a KEY_*/BTN_* name, not {other}"
        ))),
    }
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq, Hash)]
#[serde(rename_all = "lowercase")]
pub(crate) enum ButtonSource {
    Key,
    Mouse,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub(crate) struct Profile {
    #[serde(default = "current_profile_schema_version")]
    pub(crate) schema_version: u32,
    #[serde(default)]
    pub(crate) layout_revision: u64,
    pub(crate) display: DisplayConfig,
    pub(crate) devices: DeviceConfig,
    pub(crate) movement: MovementConfig,
    #[serde(default)]
    pub(crate) mouse: MouseConfig,
    pub(crate) buttons: Vec<ButtonConfig>,
    /// Schema v2 control definitions. Empty in legacy files; migrated from
    /// `movement` + `buttons` + `mouse.look` on load.
    #[serde(default)]
    pub(crate) controls: Vec<ControlConfig>,
    #[serde(default)]
    pub(crate) game_controls: GameControlsConfig,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub(crate) struct DisplayConfig {
    pub(crate) width: u32,
    pub(crate) height: u32,
    #[serde(default)]
    pub(crate) rotation: u32,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub(crate) struct DeviceConfig {
    pub(crate) keyboard: Vec<PathBuf>,
    pub(crate) mouse: Vec<PathBuf>,
    #[serde(default)]
    pub(crate) suppress: Vec<PathBuf>,
}

#[derive(Clone, Debug, Deserialize, Serialize)]
pub(crate) struct MovementConfig {
    pub(crate) center: [f32; 2],
    pub(crate) radius: f32,
    pub(crate) keys: MovementKeys,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub(crate) struct MovementKeys {
    #[serde(deserialize_with = "deserialize_input_code")]
    pub(crate) up: u16,
    #[serde(deserialize_with = "deserialize_input_code")]
    pub(crate) left: u16,
    #[serde(deserialize_with = "deserialize_input_code")]
    pub(crate) down: u16,
    #[serde(deserialize_with = "deserialize_input_code")]
    pub(crate) right: u16,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
pub(crate) struct ButtonConfig {
    pub(crate) name: String,
    pub(crate) source: ButtonSource,
    #[serde(deserialize_with = "deserialize_input_code")]
    pub(crate) code: u16,
    pub(crate) position: [f32; 2],
}

/// Shared Android/Linux layout and input-binding snapshot.
/// Optional fields accept the original position-only schema during migration.
/// Profile-level Game Controls switches. `enabled` is the master switch for
/// every mapped touch control (tap, repeat, D-Pad, swipe, zoom, macro); the
/// mouse-look camera continues to work. `show_overlay` and `overlay_opacity`
/// drive the on-screen control hints in both editors and never affect input.
#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
#[serde(default, deny_unknown_fields)]
pub(crate) struct GameControlsConfig {
    pub(crate) enabled: bool,
    pub(crate) show_overlay: bool,
    pub(crate) overlay_opacity: f32,
}

impl Default for GameControlsConfig {
    fn default() -> Self {
        Self {
            enabled: true,
            show_overlay: true,
            overlay_opacity: 0.6,
        }
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
pub(crate) struct LayoutSnapshot {
    movement: LayoutMovement,
    buttons: Vec<LayoutButton>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
struct LayoutMovement {
    center: [f32; 2],
    radius: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    keys: Option<MovementKeys>,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
struct LayoutButton {
    name: String,
    position: [f32; 2],
    #[serde(default, skip_serializing_if = "Option::is_none")]
    source: Option<ButtonSource>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "deserialize_optional_input_code"
    )]
    code: Option<u16>,
}

impl Profile {
    pub(crate) fn load(path: &Path) -> Result<Self, Box<dyn std::error::Error>> {
        let bytes = fs::read(path)?;
        let value: serde_json::Value = serde_json::from_slice(&bytes)?;
        let declared_schema = value
            .get("schema_version")
            .and_then(serde_json::Value::as_u64)
            .unwrap_or(u64::from(PROFILE_SCHEMA_VERSION));
        if declared_schema > u64::from(PROFILE_SCHEMA_VERSION) {
            return Err(format!(
                "profile schema version {declared_schema} is newer than this WayTouch host \
                 supports ({PROFILE_SCHEMA_VERSION}); update WayTouch to load this profile"
            )
            .into());
        }
        // Older profile schema versions are migrated in place, one step at a
        // time, before validation below: schema v1 (no `controls`) gains a
        // typed control list derived from movement, buttons and mouse.look.
        let mut profile: Self = serde_json::from_value(value)?;
        profile.ensure_controls()?;
        profile.validate()?;
        Ok(profile)
    }

    /// Bring a profile to the current schema in memory: derive `controls` for
    /// a legacy file, mirror the camera engine into the aim control, and keep
    /// the legacy `buttons`/`movement` projection in sync with the controls.
    pub(crate) fn ensure_controls(&mut self) -> Result<(), String> {
        if self.controls.is_empty() {
            self.migrate_legacy_controls();
        }
        self.sync_aim_control();
        self.project_legacy_from_controls();
        if self.schema_version < PROFILE_SCHEMA_VERSION {
            self.schema_version = PROFILE_SCHEMA_VERSION;
        }
        Ok(())
    }

    /// Build a schema v2 control list from a version 1 profile.
    fn migrate_legacy_controls(&mut self) {
        let mut controls = Vec::new();
        let mut used_ids = HashSet::new();
        for button in &self.buttons {
            used_ids.insert(button.name.clone());
        }
        let mut dpad_id = String::from("movement");
        let mut suffix = 1u32;
        while used_ids.contains(&dpad_id) {
            dpad_id = format!("movement_{suffix}");
            suffix += 1;
        }
        let mut dpad = ControlConfig::new(dpad_id, ControlType::Dpad, self.movement.center);
        dpad.label = "Movement".into();
        let radius = self.movement.radius;
        dpad.size = [radius * 2.0, radius * 2.0];
        dpad.config.keys = Some(self.movement.keys.clone());
        dpad.config.radius = Some(radius);
        dpad.config.diagonal_normalize = Some(true);
        dpad.opacity = 0.5;
        controls.push(dpad);
        for button in &self.buttons {
            let mut tap =
                ControlConfig::new(button.name.clone(), ControlType::Tap, button.position);
            tap.label = button.name.clone();
            tap.binding = ControlBinding {
                source: Some(button.source),
                code: Some(button.code),
            };
            controls.push(tap);
        }
        self.controls = controls;
        self.sync_aim_control();
    }

    /// Mirror the authoritative `mouse.look` camera engine into the aim
    /// control (position = touch region centre, size = touch bounds, binding =
    /// camera activation button). No aim control exists while look is disabled.
    pub(crate) fn sync_aim_control(&mut self) {
        let existing = self
            .controls
            .iter()
            .position(|control| control.kind == ControlType::Aim);
        if !self.mouse.look.enabled {
            if let Some(index) = existing {
                self.controls.remove(index);
            }
            return;
        }
        let bounds = self.mouse.look.touch_bounds;
        let position = [
            ((bounds[0] + bounds[2]) * 0.5).clamp(0.0, 1.0),
            ((bounds[1] + bounds[3]) * 0.5).clamp(0.0, 1.0),
        ];
        let size = [
            (bounds[2] - bounds[0]).abs().clamp(0.01, 1.0),
            (bounds[3] - bounds[1]).abs().clamp(0.01, 1.0),
        ];
        let activation = match self.mouse.look.activation_mode {
            AimActivationMode::Hold => ControlActivation::Hold,
            AimActivationMode::Toggle => ControlActivation::Toggle,
        };
        let binding = ControlBinding {
            source: Some(ButtonSource::Mouse),
            code: Some(self.mouse.look.hold_button),
        };
        let anchor = self.mouse.look.touch_anchor;
        if let Some(index) = existing {
            let control = &mut self.controls[index];
            control.position = position;
            control.size = size;
            control.binding = binding;
            control.activation = activation;
            if control.label.trim().is_empty() {
                control.label = "Aim / Camera".into();
            }
            let _ = anchor;
        } else {
            let mut used_ids = self
                .controls
                .iter()
                .map(|control| control.id.clone())
                .collect::<HashSet<_>>();
            let mut id = String::from("camera");
            let mut suffix = 2u32;
            while used_ids.contains(&id) {
                id = format!("camera_{suffix}");
                suffix += 1;
            }
            used_ids.insert(id.clone());
            let mut control = ControlConfig::new(id, ControlType::Aim, position);
            control.label = "Aim / Camera".into();
            control.size = size;
            control.binding = binding;
            control.activation = activation;
            control.opacity = 0.5;
            self.controls.push(control);
        }
    }

    /// Project typed controls onto the legacy `movement` + `buttons` fields
    /// consumed by the Android layout channel and WTCH v2 protocol.
    pub(crate) fn project_legacy_from_controls(&mut self) {
        if self.controls.is_empty() {
            return;
        }
        if let Some(dpad) = self
            .controls
            .iter()
            .find(|control| control.kind == ControlType::Dpad)
        {
            self.movement.center = dpad.position;
            if let Some(radius) = dpad.config.radius {
                self.movement.radius = radius;
            }
            if let Some(keys) = dpad.config.keys.as_ref() {
                self.movement.keys = keys.clone();
            }
        }
        let mut buttons = Vec::new();
        for control in self
            .controls
            .iter()
            .filter(|control| control.kind == ControlType::Tap)
        {
            if let Some((source, code)) = control.binding.complete() {
                buttons.push(ButtonConfig {
                    name: control.id.clone(),
                    source,
                    code,
                    position: control.position,
                });
            }
        }
        self.buttons = buttons;
    }

    pub(crate) fn display_size(&self) -> (u32, u32) {
        (self.display.width, self.display.height)
    }

    pub(crate) fn set_display_size(&mut self, width: u32, height: u32) {
        if width >= 2 && height >= 2 {
            self.display.width = width;
            self.display.height = height;
        }
    }

    pub(crate) fn display_rotation(&self) -> u32 {
        self.display.rotation.min(3)
    }

    pub(crate) fn set_display_calibration_rotation(&mut self, rotation: u32) {
        self.display.rotation = rotation.min(3);
    }

    pub(crate) fn has_required_devices(&self) -> bool {
        !self.devices.keyboard.is_empty() && !self.devices.mouse.is_empty()
    }

    pub(crate) fn replace_device_paths(
        &mut self,
        keyboard: Vec<PathBuf>,
        mouse: Vec<PathBuf>,
        suppress: Vec<PathBuf>,
    ) -> Result<(), String> {
        self.devices.keyboard = keyboard;
        self.devices.mouse = mouse;
        self.devices.suppress = suppress;
        self.validate()
    }

    pub(crate) fn layout_snapshot(&self) -> LayoutSnapshot {
        let mut movement = LayoutMovement {
            center: self.movement.center,
            radius: self.movement.radius,
            keys: Some(self.movement.keys.clone()),
        };
        let mut buttons = self
            .buttons
            .iter()
            .map(|button| LayoutButton {
                name: button.name.clone(),
                position: button.position,
                source: Some(button.source),
                code: Some(button.code),
            })
            .collect::<Vec<_>>();
        if !self.controls.is_empty() {
            if let Some(dpad) = self
                .controls
                .iter()
                .find(|control| control.kind == ControlType::Dpad)
            {
                movement.center = dpad.position;
                if let Some(radius) = dpad.config.radius {
                    movement.radius = radius;
                }
                if let Some(keys) = dpad.config.keys.as_ref() {
                    movement.keys = Some(keys.clone());
                }
            }
            buttons = self
                .controls
                .iter()
                .filter(|control| control.kind == ControlType::Tap)
                .filter_map(|control| {
                    let (source, code) = control.binding.complete()?;
                    Some(LayoutButton {
                        name: control.id.clone(),
                        position: control.position,
                        source: Some(source),
                        code: Some(code),
                    })
                })
                .collect();
        }
        LayoutSnapshot { movement, buttons }
    }

    pub(crate) fn persist_atomic(&self, path: &Path) -> Result<(), Box<dyn std::error::Error>> {
        let parent = path.parent().unwrap_or_else(|| Path::new("."));
        let name = path
            .file_name()
            .and_then(|value| value.to_str())
            .unwrap_or("profile.json");
        static TEMP_NONCE: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
        let nonce = TEMP_NONCE.fetch_add(1, std::sync::atomic::Ordering::Relaxed);
        let epoch_nanos = std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let temporary = parent.join(format!(
            ".{name}.waytouch-{}-{epoch_nanos}-{nonce}.tmp",
            std::process::id()
        ));
        let bytes = serde_json::to_vec_pretty(self)?;
        let previous_permissions = fs::metadata(path)
            .ok()
            .map(|metadata| metadata.permissions());

        let result = (|| -> Result<(), Box<dyn std::error::Error>> {
            let mut file = OpenOptions::new()
                .write(true)
                .create_new(true)
                .open(&temporary)?;
            file.write_all(&bytes)?;
            file.write_all(b"\n")?;
            file.sync_all()?;
            drop(file);

            if let Some(permissions) = previous_permissions {
                fs::set_permissions(&temporary, permissions)?;
            }
            fs::rename(&temporary, path)?;
            if let Ok(directory) = fs::File::open(parent) {
                directory.sync_all()?;
            }
            Ok(())
        })();

        if result.is_err() {
            let _ = fs::remove_file(&temporary);
        }
        result
    }

    pub(crate) fn validate(&self) -> Result<(), String> {
        if self.schema_version > PROFILE_SCHEMA_VERSION {
            return Err(format!(
                "profile schema version {} is newer than this host supports ({PROFILE_SCHEMA_VERSION})",
                self.schema_version
            ));
        }
        if self.display.width < 2 || self.display.height < 2 {
            return Err("display width and height must both be at least 2".into());
        }
        let mut device_paths = HashSet::new();
        for path in self
            .devices
            .keyboard
            .iter()
            .chain(&self.devices.mouse)
            .chain(&self.devices.suppress)
        {
            if !is_event_node(path) {
                return Err(format!(
                    "invalid profile input device path: {}",
                    path.display()
                ));
            }
            if !device_paths.insert(path) {
                return Err(format!(
                    "input device path is duplicated or assigned to both roles: {}",
                    path.display()
                ));
            }
        }
        // Empty device lists are valid for a fresh template. Runtime control
        // requires both roles and reports a discovery instruction before capture.

        self.mouse.validate()?;
        if !self.game_controls.overlay_opacity.is_finite()
            || !(0.0..=1.0).contains(&self.game_controls.overlay_opacity)
        {
            return Err("game_controls.overlay_opacity must be in [0, 1]".into());
        }

        let center = self.movement.center;
        if !valid_normalized(center) {
            return Err("movement center must be normalized to [0, 1]".into());
        }
        if !self.movement.radius.is_finite()
            || self.movement.radius <= 0.0
            || self.movement.radius > 0.5
        {
            return Err("movement radius must be finite and in (0, 0.5]".into());
        }

        let movement_codes = [
            self.movement.keys.up,
            self.movement.keys.left,
            self.movement.keys.down,
            self.movement.keys.right,
        ];
        let movement_set = movement_codes.into_iter().collect::<HashSet<_>>();
        if movement_set.len() != 4 || movement_set.iter().any(|code| *code > 767) {
            return Err("movement key codes must be unique and within the Linux key range".into());
        }
        if movement_set
            .iter()
            .any(|code| RESERVED_EMERGENCY_CODES.contains(code))
        {
            return Err(
                "F1 is reserved for mouse capture; F2 for camera Aim lock; Ctrl/Alt/Esc for emergency stop"
                    .into(),
            );
        }

        let mut binding_names = HashSet::new();
        let mut triggers = HashSet::new();
        for button in &self.buttons {
            if button.name.trim().is_empty()
                || button.name.chars().count() > MAX_BUTTON_NAME_LENGTH
                || !binding_names.insert(button.name.as_str())
            {
                return Err(
                    "button names must be non-empty, unique, and at most 40 characters".into(),
                );
            }
            if !valid_normalized(button.position) {
                return Err(format!(
                    "button '{}' position must be normalized to [0, 1]",
                    button.name
                ));
            }
            if !triggers.insert((button.source, button.code)) {
                return Err(format!(
                    "duplicate {:?} trigger code {}",
                    button.source, button.code
                ));
            }
            let valid_code = match button.source {
                ButtonSource::Key => button.code <= 767,
                ButtonSource::Mouse => (272..=287).contains(&button.code),
            };
            if !valid_code {
                return Err(format!(
                    "button '{}' has an invalid {:?} input code {}",
                    button.name, button.source, button.code
                ));
            }
            if button.source == ButtonSource::Key && movement_set.contains(&button.code) {
                return Err(format!(
                    "button '{}' reuses a movement key; each key must have one role",
                    button.name
                ));
            }
            if button.source == ButtonSource::Key && RESERVED_EMERGENCY_CODES.contains(&button.code)
            {
                return Err(format!(
                    "button '{}' uses a key reserved for a global WayTouch shortcut",
                    button.name
                ));
            }
        }
        if !self.controls.is_empty() {
            validate_controls(&self.controls, &HashSet::new())?;
        }
        Ok(())
    }

    pub(crate) fn device_paths(&self) -> Vec<PathBuf> {
        self.devices
            .keyboard
            .iter()
            .chain(&self.devices.mouse)
            .chain(&self.devices.suppress)
            .cloned()
            .collect()
    }

    pub(crate) fn suppressed_device_paths(&self) -> &[PathBuf] {
        &self.devices.suppress
    }

    fn is_keyboard(&self, path: &Path) -> bool {
        self.devices.keyboard.iter().any(|item| item == path)
    }

    pub(crate) fn is_keyboard_device(&self, path: &Path) -> bool {
        self.is_keyboard(path)
    }

    pub(crate) fn is_mouse_device(&self, path: &Path) -> bool {
        self.devices.mouse.iter().any(|item| item == path)
    }

    pub(crate) fn is_mapped_mouse_button(&self, code: u16) -> bool {
        if self
            .buttons
            .iter()
            .any(|button| button.source == ButtonSource::Mouse && button.code == code)
        {
            return true;
        }
        self.controls.iter().any(|control| {
            control.kind != ControlType::Aim
                && control
                    .triggers()
                    .iter()
                    .any(|(source, trigger)| *source == ButtonSource::Mouse && *trigger == code)
        })
    }

    /// Whether any enabled zoom control converts physical wheel events into
    /// pinch gestures instead of letting Android handle native scrolling.
    pub(crate) fn consumes_mouse_wheel(&self) -> bool {
        self.game_controls.enabled
            && self.controls.iter().any(|control| {
                control.enabled && control.kind == ControlType::Zoom && control.config.wheel()
            })
    }

    fn point(&self, normalized: [f32; 2]) -> (f32, f32) {
        (
            normalized[0] * (self.display.width - 1) as f32,
            normalized[1] * (self.display.height - 1) as f32,
        )
    }
}

fn valid_normalized(point: [f32; 2]) -> bool {
    point
        .iter()
        .all(|value| value.is_finite() && (0.0..=1.0).contains(value))
}

#[derive(Clone, Debug, Hash, PartialEq, Eq)]
struct SourceKey {
    path: PathBuf,
    code: u16,
}

const EV_REL_CODE: u16 = 2;
const REL_HWHEEL_CODE: u16 = 6;
const REL_WHEEL_CODE: u16 = 8;

fn timestamp_ms(timestamp_micros: u128) -> u64 {
    (timestamp_micros / 1000).min(u128::from(u64::MAX)) as u64
}

fn clamp_point(point: [f32; 2]) -> [f32; 2] {
    [point[0].clamp(0.0, 1.0), point[1].clamp(0.0, 1.0)]
}

fn flip_zoom_direction(direction: ZoomDirection) -> ZoomDirection {
    match direction {
        ZoomDirection::In => ZoomDirection::Out,
        ZoomDirection::Out => ZoomDirection::In,
    }
}

#[derive(Clone, Debug, Default)]
struct TapState {
    pointer: Option<u8>,
    release_at_ms: Option<u64>,
}

#[derive(Clone, Debug, Default)]
struct RepeatState {
    pointer: Option<u8>,
    active: bool,
    toggled: bool,
    next_pulse_ms: u64,
    release_at_ms: Option<u64>,
}

#[derive(Clone, Debug, Default)]
struct SwipeState {
    pointer: Option<u8>,
    active: bool,
    toggled: bool,
    started_at_ms: u64,
}

#[derive(Clone, Debug, Default)]
struct ZoomState {
    pointers: Option<(u8, u8)>,
    started_at_ms: u64,
    from_offset: f32,
    to_offset: f32,
}

#[derive(Clone, Debug, Default)]
struct MacroState {
    pointer: Option<u8>,
    running: bool,
    step: usize,
    on_hold: bool,
    phase_start_ms: u64,
    wait_until_ms: u64,
}

/// Runtime state for one typed control. Only controls that have been
/// triggered at least once allocate an entry.
#[derive(Clone, Debug)]
enum ControlState {
    Tap(TapState),
    Repeat(RepeatState),
    Swipe(SwipeState),
    Zoom(ZoomState),
    Macro(MacroState),
}

impl ControlState {
    fn needs_tick(&self) -> bool {
        match self {
            ControlState::Tap(state) => state.release_at_ms.is_some(),
            ControlState::Repeat(state) => state.active || state.pointer.is_some(),
            ControlState::Swipe(state) => state.active || state.pointer.is_some(),
            ControlState::Zoom(state) => state.pointers.is_some(),
            ControlState::Macro(state) => state.running,
        }
    }
}

pub(crate) struct TouchMapper {
    profile: Profile,
    active: Vec<Pointer>,
    /// Tap-control pointers keyed by the physical trigger that pressed them.
    buttons_held: HashMap<SourceKey, u8>,
    control_states: HashMap<String, ControlState>,
    /// Device path that activated each currently active toggle/gesture.
    active_source: HashMap<String, PathBuf>,
    movement_held: HashSet<SourceKey>,
    movement_pointer: Option<u8>,
    camera_pointer: Option<u8>,
    rotation_delta: u32,
    now_ms: u64,
}

impl TouchMapper {
    pub(crate) fn new(mut profile: Profile) -> Self {
        if let Err(error) = profile.ensure_controls() {
            eprintln!("CONTROL_MODEL_WARNING: {error}");
        }
        Self {
            profile,
            active: Vec::new(),
            buttons_held: HashMap::new(),
            control_states: HashMap::new(),
            active_source: HashMap::new(),
            movement_held: HashSet::new(),
            movement_pointer: None,
            camera_pointer: None,
            rotation_delta: 0,
            now_ms: 0,
        }
    }

    pub(crate) fn set_rotation_delta(&mut self, rotation_delta: u32) {
        self.rotation_delta = rotation_delta % 4;
    }

    pub(crate) fn set_display_calibration_rotation(&mut self, rotation: u32) {
        self.profile.set_display_calibration_rotation(rotation);
        self.rotation_delta = 0;
    }

    fn map_point(&self, normalized: [f32; 2]) -> (f32, f32) {
        let mut point = normalized;
        for _ in 0..self.rotation_delta {
            point = [1.0 - point[1], point[0]];
        }
        self.profile.point(point)
    }

    pub(crate) fn camera_drag_start<F>(
        &mut self,
        normalized: [f32; 2],
        send: &mut F,
    ) -> Result<bool, String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if self.camera_pointer.is_some() {
            return Ok(true);
        }
        if !valid_normalized(normalized) {
            return Err("camera touch position must be normalized to [0, 1]".into());
        }
        let (x, y) = self.map_point(normalized);
        self.camera_pointer = self.add_pointer(x, y, send)?;
        Ok(self.camera_pointer.is_some())
    }

    pub(crate) fn camera_drag_move<F>(
        &mut self,
        normalized: [f32; 2],
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if !valid_normalized(normalized) {
            return Err("camera touch position must be normalized to [0, 1]".into());
        }
        if let Some(id) = self.camera_pointer {
            let (x, y) = self.map_point(normalized);
            self.move_pointer(id, x, y, send)?;
        }
        Ok(())
    }

    pub(crate) fn camera_drag_end<F>(&mut self, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if let Some(id) = self.camera_pointer.take() {
            self.remove_pointer(id, send)?;
        }
        Ok(())
    }

    pub(crate) fn set_display_geometry<F>(
        &mut self,
        width: u32,
        height: u32,
        rotation_delta: u32,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let (old_width, old_height) = self.profile.display_size();
        let width = width.max(2);
        let height = height.max(2);
        let rotation_delta = rotation_delta % 4;
        let quarter_turns = (rotation_delta + 4 - self.rotation_delta) % 4;
        if (old_width, old_height) == (width, height) && quarter_turns == 0 {
            return Ok(());
        }

        let mut next_active = self.active.clone();
        for pointer in &mut next_active {
            let mut normalized = [
                pointer.x / (old_width - 1) as f32,
                pointer.y / (old_height - 1) as f32,
            ];
            for _ in 0..quarter_turns {
                normalized = [1.0 - normalized[1], normalized[0]];
            }
            pointer.x = normalized[0] * (width - 1) as f32;
            pointer.y = normalized[1] * (height - 1) as f32;
        }
        if !next_active.is_empty() {
            send(Action::Move, 0, next_active.clone())?;
        }
        self.active = next_active;
        self.profile.set_display_size(width, height);
        self.rotation_delta = rotation_delta;
        Ok(())
    }

    pub(crate) fn layout_revision(&self) -> u64 {
        self.profile.layout_revision
    }

    pub(crate) fn set_layout_revision(&mut self, revision: u64) {
        self.profile.layout_revision = revision;
    }

    pub(crate) fn layout_snapshot(&self) -> LayoutSnapshot {
        self.profile.layout_snapshot()
    }

    pub(crate) fn persist_profile(&self, path: &Path) -> Result<(), Box<dyn std::error::Error>> {
        self.profile.persist_atomic(path)
    }

    /// Whether the live profile maps this Linux mouse-button code to a touch
    /// control. Reads the mapper's current profile so Android-side layout
    /// edits are honored immediately instead of the startup snapshot.
    pub(crate) fn is_mapped_mouse_button(&self, code: u16) -> bool {
        self.profile.is_mapped_mouse_button(code)
    }

    /// Whether an enabled zoom control consumes physical mouse wheel events.
    pub(crate) fn consumes_mouse_wheel(&self) -> bool {
        self.profile.consumes_mouse_wheel()
    }

    pub(crate) fn refresh_movement<F>(&mut self, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if self.movement_held.is_empty() {
            Ok(())
        } else {
            self.update_movement(send)
        }
    }

    fn active_dpad(&self) -> Option<&ControlConfig> {
        self.profile
            .controls
            .iter()
            .find(|control| control.enabled && control.kind == ControlType::Dpad)
    }

    fn dpad_uses_code(&self, code: u16) -> bool {
        self.active_dpad().is_some_and(|dpad| {
            dpad.config
                .keys
                .as_ref()
                .is_some_and(|keys| [keys.up, keys.left, keys.down, keys.right].contains(&code))
        })
    }

    pub(crate) fn apply_layout<F>(
        &mut self,
        layout: LayoutSnapshot,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if !valid_normalized(layout.movement.center)
            || !layout.movement.radius.is_finite()
            || !(0.001..=0.5).contains(&layout.movement.radius)
        {
            return Err("Android layout contains invalid movement coordinates or radius".into());
        }
        let next_keys = layout
            .movement
            .keys
            .clone()
            .unwrap_or_else(|| self.profile.movement.keys.clone());
        let movement_codes = [
            next_keys.up,
            next_keys.left,
            next_keys.down,
            next_keys.right,
        ];
        let movement_set = movement_codes.into_iter().collect::<HashSet<_>>();
        if movement_set.len() != 4
            || movement_set.iter().any(|code| *code > 767)
            || movement_set
                .iter()
                .any(|code| RESERVED_EMERGENCY_CODES.contains(code))
        {
            return Err("Android layout contains invalid or reserved movement keys".into());
        }

        let existing_taps = self
            .profile
            .controls
            .iter()
            .filter(|control| control.kind == ControlType::Tap)
            .map(|control| (control.id.clone(), control.clone()))
            .collect::<HashMap<_, _>>();
        let mut names = HashSet::new();
        let mut triggers = HashSet::new();
        let mut next_taps = Vec::with_capacity(layout.buttons.len());
        for button in layout.buttons {
            if button.name.trim().is_empty()
                || button.name.chars().count() > MAX_BUTTON_NAME_LENGTH
                || !names.insert(button.name.clone())
                || !valid_normalized(button.position)
            {
                return Err("Android layout contains an invalid or duplicate button".into());
            }
            let previous = existing_taps.get(&button.name);
            let (source, code) = match (button.source, button.code) {
                (Some(source), Some(code)) => (source, code),
                (None, None) => {
                    let Some(previous) = previous else {
                        return Err(format!(
                            "new Android button '{}' must define its input source and code",
                            button.name
                        ));
                    };
                    let Some(trigger) = previous.binding.complete() else {
                        return Err(format!(
                            "new Android button '{}' must define its input source and code",
                            button.name
                        ));
                    };
                    trigger
                }
                _ => return Err("Android button source and code must be supplied together".into()),
            };
            let valid_code = match source {
                ButtonSource::Key => {
                    code <= 767
                        && !movement_set.contains(&code)
                        && !RESERVED_EMERGENCY_CODES.contains(&code)
                }
                ButtonSource::Mouse => (272..=287).contains(&code),
            };
            if !valid_code || !triggers.insert((source, code)) {
                return Err(format!(
                    "Android layout contains an invalid or duplicate {:?} trigger code {}",
                    source, code
                ));
            }
            let mut control = previous.cloned().unwrap_or_else(|| {
                let mut control =
                    ControlConfig::new(button.name.clone(), ControlType::Tap, button.position);
                control.label = button.name.clone();
                control
            });
            control.position = button.position;
            control.binding = ControlBinding {
                source: Some(source),
                code: Some(code),
            };
            next_taps.push(control);
        }

        // The layout carries exactly one movement joystick; update the first
        // D-Pad control (or add one when a controls-only profile has none).
        let mut next_dpad = self
            .profile
            .controls
            .iter()
            .find(|control| control.kind == ControlType::Dpad)
            .cloned();
        match next_dpad.as_mut() {
            Some(dpad) => {
                dpad.position = layout.movement.center;
                dpad.config.radius = Some(layout.movement.radius);
                dpad.config.keys = Some(next_keys.clone());
            }
            None => {
                let mut used_ids = self
                    .profile
                    .controls
                    .iter()
                    .map(|control| control.id.clone())
                    .collect::<HashSet<_>>();
                let mut id = String::from("movement");
                let mut suffix = 1u32;
                while used_ids.contains(&id) {
                    id = format!("movement_{suffix}");
                    suffix += 1;
                }
                used_ids.insert(id.clone());
                let mut dpad = ControlConfig::new(id, ControlType::Dpad, layout.movement.center);
                dpad.label = "Movement".into();
                dpad.size = default_control_size_for_radius(layout.movement.radius);
                dpad.config.keys = Some(next_keys.clone());
                dpad.config.radius = Some(layout.movement.radius);
                dpad.config.diagonal_normalize = Some(true);
                dpad.opacity = 0.5;
                next_dpad = Some(dpad);
            }
        }

        let mut next_controls = Vec::with_capacity(self.profile.controls.len() + next_taps.len());
        let mut used_tap_ids = HashSet::new();
        let mut dpad_updated = false;
        let next_tap_ids = next_taps
            .iter()
            .map(|tap| tap.id.clone())
            .collect::<HashSet<_>>();
        let mut taken_ids = self
            .profile
            .controls
            .iter()
            .map(|control| control.id.clone())
            .chain(next_tap_ids.iter().cloned())
            .collect::<HashSet<_>>();
        for control in &self.profile.controls {
            match control.kind {
                ControlType::Dpad if !dpad_updated => {
                    if let Some(dpad) = next_dpad.take() {
                        next_controls.push(dpad);
                    }
                    dpad_updated = true;
                }
                ControlType::Dpad => {}
                ControlType::Tap => {
                    if let Some(updated) = next_taps.iter().find(|tap| tap.id == control.id) {
                        next_controls.push(updated.clone());
                        used_tap_ids.insert(control.id.clone());
                    }
                }
                ControlType::Aim if next_tap_ids.contains(&control.id) => {
                    // The Android editor named a new tap button the same as
                    // the camera control's id. Tap ids are the wire button
                    // names, so the camera control yields with a fresh id.
                    let mut renamed = control.clone();
                    let mut suffix = 2u32;
                    let mut candidate = format!("{}_camera", control.id);
                    while taken_ids.contains(&candidate) {
                        candidate = format!("{}_camera_{suffix}", control.id);
                        suffix += 1;
                    }
                    taken_ids.insert(candidate.clone());
                    renamed.id = candidate;
                    next_controls.push(renamed);
                }
                _ => next_controls.push(control.clone()),
            }
        }
        for tap in &next_taps {
            if !used_tap_ids.contains(&tap.id) {
                next_controls.push(tap.clone());
            }
        }
        if !dpad_updated && let Some(dpad) = next_dpad.take() {
            next_controls.push(dpad);
        }
        validate_controls(&next_controls, &HashSet::new())?;

        let movement_keys_changed = {
            let old_keys = self.profile.movement.keys.clone();
            let old_radius = self.profile.movement.radius;
            let old_center = self.profile.movement.center;
            old_keys != next_keys
                || (old_radius - layout.movement.radius).abs() > f32::EPSILON
                || old_center != layout.movement.center
        };
        let bindings_changed = {
            let old_taps = self
                .profile
                .controls
                .iter()
                .filter(|control| control.kind == ControlType::Tap)
                .collect::<Vec<_>>();
            old_taps.len() != next_taps.len()
                || old_taps.iter().any(|old| {
                    !next_taps.iter().any(|new| {
                        old.id == new.id
                            && old.binding.source == new.binding.source
                            && old.binding.code == new.binding.code
                    })
                })
        };
        let old_keys_changed = self.profile.movement.keys != next_keys;
        if old_keys_changed || bindings_changed {
            // Detect whether the D-Pad keys themselves changed (center/radius
            // moves are handled by refresh_movement instead of a release).
            let dpad_keys_changed = self
                .profile
                .controls
                .iter()
                .find(|control| control.kind == ControlType::Dpad)
                .is_some_and(|dpad| {
                    dpad.config
                        .keys
                        .as_ref()
                        .is_some_and(|keys| *keys != next_keys)
                });
            if dpad_keys_changed {
                self.movement_held.clear();
                if let Some(id) = self.movement_pointer.take() {
                    self.remove_pointer(id, send)?;
                }
            }
            if bindings_changed {
                // Never leave a touch held by a control that has just been
                // removed or rebound while Android processes the new layout.
                self.release_all_control_states(send)?;
            }
        }
        let _ = movement_keys_changed;

        self.profile.controls = next_controls;
        self.profile.project_legacy_from_controls();
        println!(
            "LAYOUT_UPDATED source=android controls={} buttons={} movement_keys_changed={}",
            self.profile.controls.len(),
            self.profile.buttons.len(),
            old_keys_changed
        );
        Ok(())
    }

    pub(crate) fn refresh_buttons<F>(&mut self, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let held = self
            .buttons_held
            .iter()
            .map(|(source_key, id)| (source_key.clone(), *id))
            .collect::<Vec<_>>();
        for (source_key, id) in held {
            let source = if self.profile.is_keyboard(&source_key.path) {
                ButtonSource::Key
            } else if self.profile.is_mouse_device(&source_key.path) {
                ButtonSource::Mouse
            } else {
                continue;
            };
            let Some(control) = self.profile.controls.iter().find(|control| {
                control.binding.matches(source, source_key.code)
                    && matches!(
                        control.kind,
                        ControlType::Tap | ControlType::RepeatTap | ControlType::Macro
                    )
            }) else {
                continue;
            };
            let position = control.position;
            let (x, y) = self.map_point(position);
            self.move_pointer(id, x, y, send)?;
        }
        let repeats = self
            .control_states
            .iter()
            .filter_map(|(id, state)| match state {
                ControlState::Repeat(repeat) => repeat.pointer.map(|pointer| (id.clone(), pointer)),
                _ => None,
            })
            .collect::<Vec<_>>();
        for (id, pointer) in repeats {
            if let Some(control) = self
                .profile
                .controls
                .iter()
                .find(|control| control.id == id)
            {
                let position = control.position;
                let (x, y) = self.map_point(position);
                self.move_pointer(pointer, x, y, send)?;
            }
        }
        Ok(())
    }

    pub(crate) fn handle_message<F>(
        &mut self,
        message: DeviceMessage,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        match message {
            DeviceMessage::Frame(frame) => self.handle_frame(&frame, send),
            DeviceMessage::Removed { path } => self.release_device(&path, send),
            DeviceMessage::Tick { timestamp_micros } => {
                self.now_ms = timestamp_ms(timestamp_micros);
                self.advance_timers(send)
            }
        }
    }

    pub(crate) fn active_pointer_count(&self) -> usize {
        self.active.len()
    }

    pub(crate) fn handle_frame<F>(&mut self, frame: &InputFrame, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let source = if self.profile.is_keyboard(&frame.path) {
            ButtonSource::Key
        } else if self.profile.is_mouse_device(&frame.path) {
            ButtonSource::Mouse
        } else {
            return Ok(());
        };
        self.now_ms = timestamp_ms(frame.timestamp_micros);

        if frame.resynchronized {
            self.release_device(&frame.path, send)?;
        }

        for event in &frame.events {
            self.handle_raw_event(&frame.path, source, event, send)?;
        }
        Ok(())
    }

    pub(crate) fn handle_raw_event<F>(
        &mut self,
        path: &Path,
        source: ButtonSource,
        event: &RawInputEvent,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if !self.profile.game_controls.enabled {
            // Master Game Controls switch: mapped touch controls are inert;
            // the mouse-look camera keeps working through MouseLookEngine.
            return Ok(());
        }
        if event.event_type == EV_REL_CODE {
            return self.handle_wheel_event(path, event, send);
        }
        if event.event_type != EV_KEY {
            // Relative mouse motion is handled by MouseLookEngine and the uinput output device.
            return Ok(());
        }
        if event.value != INPUT_DOWN && event.value != INPUT_UP {
            // Ignore autorepeat and non-binary key states.
            return Ok(());
        }

        let source_key = SourceKey {
            path: path.to_path_buf(),
            code: event.code,
        };
        let pressed = event.value == INPUT_DOWN;

        if source == ButtonSource::Key && self.dpad_uses_code(event.code) {
            match event.value {
                INPUT_DOWN => {
                    if self.movement_held.insert(source_key) {
                        self.update_movement(send)?;
                    }
                }
                INPUT_UP if self.movement_held.remove(&source_key) => {
                    self.update_movement(send)?;
                }
                _ => {}
            }
            return Ok(());
        }

        // Only enabled controls driven by a trigger take part in key mapping.
        // Aim is owned by MouseLookEngine via mouse.look; D-Pad keys were
        // handled above.
        let Some(control) = self
            .profile
            .controls
            .iter()
            .find(|control| {
                control.enabled
                    && matches!(
                        control.kind,
                        ControlType::Tap
                            | ControlType::RepeatTap
                            | ControlType::Swipe
                            | ControlType::Zoom
                            | ControlType::Macro
                            | ControlType::MultiAction
                    )
                    && control.binding.matches(source, event.code)
            })
            .cloned()
        else {
            return Ok(());
        };

        match control.kind {
            ControlType::Tap => self.on_tap(&control, &source_key, pressed, send),
            ControlType::RepeatTap => self.on_repeat(&control, &source_key, pressed, send),
            ControlType::Swipe => self.on_swipe(&control, &source_key, pressed, send),
            ControlType::Zoom => {
                if pressed {
                    self.active_source
                        .insert(control.id.clone(), path.to_path_buf());
                    self.start_zoom(&control, None, send)?;
                }
                Ok(())
            }
            ControlType::Macro | ControlType::MultiAction => {
                if pressed {
                    self.active_source
                        .insert(control.id.clone(), path.to_path_buf());
                    self.prepare_macro(&control)?;
                    self.tick_macro_control(&control, send)?;
                }
                Ok(())
            }
            _ => Ok(()),
        }
    }

    fn handle_wheel_event<F>(
        &mut self,
        path: &Path,
        event: &RawInputEvent,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if event.code != REL_WHEEL_CODE && event.code != REL_HWHEEL_CODE {
            return Ok(());
        }
        if event.value == 0 {
            return Ok(());
        }
        let zoom_controls = self
            .profile
            .controls
            .iter()
            .filter(|control| {
                control.enabled && control.kind == ControlType::Zoom && control.config.wheel()
            })
            .cloned()
            .collect::<Vec<_>>();
        for control in zoom_controls {
            let direction = if event.value > 0 {
                control.config.direction()
            } else {
                flip_zoom_direction(control.config.direction())
            };
            self.active_source
                .insert(control.id.clone(), path.to_path_buf());
            self.start_zoom(&control, Some(direction), send)?;
        }
        Ok(())
    }

    fn ensure_state(&mut self, id: &str, make: impl FnOnce() -> ControlState) {
        if !self.control_states.contains_key(id) {
            self.control_states.insert(id.to_string(), make());
        }
    }

    fn purge_buttons_held_value(&mut self, pointer: u8) {
        self.buttons_held.retain(|_, value| *value != pointer);
    }

    fn set_tap_pointer(&mut self, id: &str, pointer: Option<u8>) {
        if let Some(ControlState::Tap(state)) = self.control_states.get_mut(id) {
            state.pointer = pointer;
            if pointer.is_none() {
                state.release_at_ms = None;
            }
        }
    }

    fn tap_pointer(&self, id: &str) -> Option<u8> {
        match self.control_states.get(id) {
            Some(ControlState::Tap(state)) => state.pointer,
            _ => None,
        }
    }

    fn release_tap_pointer<F>(&mut self, id: &str, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if let Some(pointer) = self.tap_pointer(id) {
            self.remove_pointer(pointer, send)?;
            self.purge_buttons_held_value(pointer);
            self.set_tap_pointer(id, None);
            self.active_source.remove(id);
        }
        Ok(())
    }

    fn on_tap<F>(
        &mut self,
        control: &ControlConfig,
        source_key: &SourceKey,
        pressed: bool,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.as_str();
        self.ensure_state(id, || ControlState::Tap(TapState::default()));
        if !matches!(self.control_states.get(id), Some(ControlState::Tap(_))) {
            return Ok(());
        }
        match control.activation {
            ControlActivation::Hold => {
                if pressed {
                    if self.tap_pointer(id).is_none() {
                        let (x, y) = self.map_point(control.position);
                        if let Some(pointer) = self.add_pointer(x, y, send)? {
                            self.set_tap_pointer(id, Some(pointer));
                            self.buttons_held.insert(source_key.clone(), pointer);
                            self.active_source
                                .insert(id.to_string(), source_key.path.clone());
                            println!(
                                "MAP_DOWN source={:?} control={id} pointer={pointer}",
                                source_key.source_label()
                            );
                        }
                    }
                } else {
                    self.release_tap_pointer(id, send)?;
                }
            }
            ControlActivation::Toggle => {
                if pressed {
                    if self.tap_pointer(id).is_some() {
                        self.release_tap_pointer(id, send)?;
                    } else {
                        let (x, y) = self.map_point(control.position);
                        if let Some(pointer) = self.add_pointer(x, y, send)? {
                            self.set_tap_pointer(id, Some(pointer));
                            self.buttons_held.insert(source_key.clone(), pointer);
                            self.active_source
                                .insert(id.to_string(), source_key.path.clone());
                        }
                    }
                }
            }
            ControlActivation::Pulse => {
                if pressed && self.tap_pointer(id).is_none() {
                    let (x, y) = self.map_point(control.position);
                    if let Some(pointer) = self.add_pointer(x, y, send)? {
                        self.set_tap_pointer(id, Some(pointer));
                        let release_at =
                            self.now_ms + u64::from(control.config.touch_duration_ms());
                        if let Some(ControlState::Tap(state)) = self.control_states.get_mut(id) {
                            state.release_at_ms = Some(release_at);
                        }
                        self.buttons_held.insert(source_key.clone(), pointer);
                        self.active_source
                            .insert(id.to_string(), source_key.path.clone());
                    }
                }
            }
        }
        Ok(())
    }

    fn tick_tap_control<F>(&mut self, control: &ControlConfig, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let release_at = match self.control_states.get(&control.id) {
            Some(ControlState::Tap(state)) => state.release_at_ms,
            _ => None,
        };
        if release_at.is_some_and(|deadline| self.now_ms >= deadline) {
            self.release_tap_pointer(&control.id, send)?;
        }
        Ok(())
    }

    fn on_repeat<F>(
        &mut self,
        control: &ControlConfig,
        source_key: &SourceKey,
        pressed: bool,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.clone();
        self.ensure_state(&id, || ControlState::Repeat(RepeatState::default()));
        let (mut active, mut toggled) = match self.control_states.get(&id) {
            Some(ControlState::Repeat(state)) => (state.active, state.toggled),
            _ => return Ok(()),
        };
        let toggle_mode = control.activation == ControlActivation::Toggle;
        let mut changed = false;
        if toggle_mode {
            if pressed {
                if active {
                    active = false;
                    toggled = false;
                    changed = true;
                } else {
                    active = true;
                    toggled = true;
                    changed = true;
                }
            }
        } else if pressed {
            if !active {
                active = true;
                changed = true;
            }
        } else if active {
            active = false;
            changed = true;
        }
        if !changed {
            return Ok(());
        }
        if let Some(ControlState::Repeat(state)) = self.control_states.get_mut(&id) {
            state.active = active;
            state.toggled = toggled;
            if active {
                state.next_pulse_ms = self.now_ms;
            }
        }
        if active {
            self.active_source
                .insert(id.clone(), source_key.path.clone());
            self.tick_repeat_control(control, send)?;
        } else {
            self.stop_repeat_control(&id, send)?;
        }
        Ok(())
    }

    fn stop_repeat_control<F>(&mut self, id: &str, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let pointer = match self.control_states.get(id) {
            Some(ControlState::Repeat(state)) => state.pointer,
            _ => None,
        };
        if let Some(pointer) = pointer {
            self.remove_pointer(pointer, send)?;
            self.purge_buttons_held_value(pointer);
        }
        if let Some(ControlState::Repeat(state)) = self.control_states.get_mut(id) {
            state.active = false;
            state.toggled = false;
            state.pointer = None;
            state.release_at_ms = None;
        }
        self.active_source.remove(id);
        Ok(())
    }

    fn tick_repeat_control<F>(
        &mut self,
        control: &ControlConfig,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.as_str();
        let Some(ControlState::Repeat(state)) = self.control_states.get(id) else {
            return Ok(());
        };
        if !state.active {
            return Ok(());
        }
        let pointer = state.pointer;
        let release_at = state.release_at_ms;
        let next_pulse = state.next_pulse_ms;
        if let Some(pointer) = pointer {
            if release_at.is_some_and(|deadline| self.now_ms >= deadline) {
                self.remove_pointer(pointer, send)?;
                self.purge_buttons_held_value(pointer);
                if let Some(ControlState::Repeat(state)) = self.control_states.get_mut(id) {
                    state.pointer = None;
                    state.release_at_ms = None;
                }
            } else {
                return Ok(());
            }
        }
        if self.now_ms < next_pulse {
            return Ok(());
        }
        let interval = u64::from(control.config.effective_interval_ms());
        if let Some(ControlState::Repeat(state)) = self.control_states.get(id)
            && state.pointer.is_some()
        {
            return Ok(());
        }
        let (x, y) = self.map_point(control.position);
        match self.add_pointer(x, y, send)? {
            Some(pointer) => {
                let pulse = u64::from(control.config.pulse_ms());
                if let Some(ControlState::Repeat(state)) = self.control_states.get_mut(id) {
                    state.pointer = Some(pointer);
                    state.release_at_ms = Some(self.now_ms + pulse);
                    // Advance from the scheduled grid, not from the (possibly
                    // late) tick time, so tick jitter never accumulates into
                    // interval drift. If the loop stalled for more than a full
                    // interval, skip the missed slots instead of bursting.
                    let scheduled = state.next_pulse_ms.saturating_add(interval);
                    let after_pulse = self.now_ms.saturating_add(pulse.max(1));
                    state.next_pulse_ms = if scheduled > after_pulse {
                        scheduled
                    } else {
                        self.now_ms.saturating_add(interval)
                    };
                }
            }
            None => {
                if let Some(ControlState::Repeat(state)) = self.control_states.get_mut(id) {
                    state.next_pulse_ms = self.now_ms + interval;
                }
            }
        }
        Ok(())
    }

    fn on_swipe<F>(
        &mut self,
        control: &ControlConfig,
        source_key: &SourceKey,
        pressed: bool,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.clone();
        self.ensure_state(&id, || ControlState::Swipe(SwipeState::default()));
        let (mut active, pointer) = match self.control_states.get(&id) {
            Some(ControlState::Swipe(state)) => (state.active, state.pointer),
            _ => return Ok(()),
        };
        match control.activation {
            ControlActivation::Hold => {
                if pressed {
                    if !active {
                        active = true;
                        if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(&id) {
                            state.active = true;
                            state.toggled = false;
                        }
                        self.active_source
                            .insert(id.clone(), source_key.path.clone());
                        self.start_swipe_pointer(control, send)?;
                    }
                } else if active {
                    active = false;
                    self.stop_swipe_control(&id, pointer, send)?;
                }
            }
            ControlActivation::Toggle => {
                if pressed {
                    if active {
                        self.stop_swipe_control(&id, pointer, send)?;
                    } else {
                        if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(&id) {
                            state.active = true;
                            state.toggled = true;
                        }
                        self.active_source
                            .insert(id.clone(), source_key.path.clone());
                        self.start_swipe_pointer(control, send)?;
                    }
                }
            }
            ControlActivation::Pulse => {
                if pressed && !active {
                    if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(&id) {
                        state.active = true;
                        state.toggled = false;
                    }
                    self.active_source
                        .insert(id.clone(), source_key.path.clone());
                    self.start_swipe_pointer(control, send)?;
                }
            }
        }
        let _ = active;
        Ok(())
    }

    fn start_swipe_pointer<F>(
        &mut self,
        control: &ControlConfig,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let start = clamp_point(control.config.start.unwrap_or(control.position));
        let (x, y) = self.map_point(start);
        let Some(pointer) = self.add_pointer(x, y, send)? else {
            if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(&control.id) {
                state.active = false;
            }
            return Ok(());
        };
        if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(&control.id) {
            state.pointer = Some(pointer);
            state.started_at_ms = self.now_ms;
        }
        Ok(())
    }

    fn stop_swipe_control<F>(
        &mut self,
        id: &str,
        pointer: Option<u8>,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if let Some(pointer) = pointer {
            self.remove_pointer(pointer, send)?;
            self.purge_buttons_held_value(pointer);
        }
        if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(id) {
            state.active = false;
            state.toggled = false;
            state.pointer = None;
        }
        self.active_source.remove(id);
        Ok(())
    }

    fn tick_swipe_control<F>(&mut self, control: &ControlConfig, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.as_str();
        let (active, pointer, started_at) = match self.control_states.get(id) {
            Some(ControlState::Swipe(state)) => (state.active, state.pointer, state.started_at_ms),
            _ => return Ok(()),
        };
        if !active {
            return Ok(());
        }
        let Some(pointer) = pointer else {
            return self.start_swipe_pointer(control, send);
        };
        let duration = u64::from(control.config.duration_ms().max(20));
        let elapsed = self.now_ms.saturating_sub(started_at);
        let progress = (elapsed as f32 / duration as f32).clamp(0.0, 1.0);
        let start = clamp_point(control.config.start.unwrap_or(control.position));
        let end = clamp_point(control.config.end.unwrap_or(control.position));
        let point = [
            start[0] + (end[0] - start[0]) * progress,
            start[1] + (end[1] - start[1]) * progress,
        ];
        let (x, y) = self.map_point(point);
        self.move_pointer(pointer, x, y, send)?;
        if progress >= 1.0 {
            self.remove_pointer(pointer, send)?;
            self.purge_buttons_held_value(pointer);
            if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(id) {
                state.pointer = None;
            }
            let repeat =
                control.config.continuous() && control.activation != ControlActivation::Pulse;
            if repeat {
                self.start_swipe_pointer(control, send)?;
            } else {
                if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(id) {
                    state.active = false;
                    state.toggled = false;
                }
                self.active_source.remove(id);
            }
        }
        Ok(())
    }

    fn start_zoom<F>(
        &mut self,
        control: &ControlConfig,
        direction_override: Option<ZoomDirection>,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.clone();
        self.ensure_state(&id, || ControlState::Zoom(ZoomState::default()));
        match self.control_states.get(&id) {
            Some(ControlState::Zoom(state)) if state.pointers.is_some() => return Ok(()),
            Some(ControlState::Zoom(_)) => {}
            _ => return Ok(()),
        }
        let center = control.config.center();
        let axis = control.config.axis();
        let direction = direction_override.unwrap_or_else(|| control.config.direction());
        let half_gap = control.config.half_gap();
        let spread = control.config.spread();
        let (from_offset, to_offset) = match direction {
            ZoomDirection::In => (half_gap, half_gap + spread),
            ZoomDirection::Out => (half_gap + spread, half_gap),
        };
        let axis_vector = match axis {
            ZoomAxis::Horizontal => [1.0, 0.0],
            ZoomAxis::Vertical => [0.0, 1.0],
        };
        let start_one = clamp_point([
            center[0] + axis_vector[0] * from_offset,
            center[1] + axis_vector[1] * from_offset,
        ]);
        let start_two = clamp_point([
            center[0] - axis_vector[0] * from_offset,
            center[1] - axis_vector[1] * from_offset,
        ]);
        let (x1, y1) = self.map_point(start_one);
        let (x2, y2) = self.map_point(start_two);
        let Some(first) = self.add_pointer(x1, y1, send)? else {
            return Ok(());
        };
        match self.add_pointer(x2, y2, send)? {
            Some(second) => {
                if let Some(ControlState::Zoom(state)) = self.control_states.get_mut(&id) {
                    state.pointers = Some((first, second));
                    state.started_at_ms = self.now_ms;
                    state.from_offset = from_offset;
                    state.to_offset = to_offset;
                }
            }
            None => {
                self.remove_pointer(first, send)?;
            }
        }
        Ok(())
    }

    fn tick_zoom_control<F>(&mut self, control: &ControlConfig, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.as_str();
        let Some(ControlState::Zoom(state)) = self.control_states.get(id) else {
            return Ok(());
        };
        let Some((first, second)) = state.pointers else {
            return Ok(());
        };
        let started_at = state.started_at_ms;
        let from_offset = state.from_offset;
        let to_offset = state.to_offset;
        let duration = u64::from(control.config.duration_ms().max(20));
        let elapsed = self.now_ms.saturating_sub(started_at);
        let progress = (elapsed as f32 / duration as f32).clamp(0.0, 1.0);
        let offset = from_offset + (to_offset - from_offset) * progress;
        let center = control.config.center();
        let axis_vector = match control.config.axis() {
            ZoomAxis::Horizontal => [1.0, 0.0],
            ZoomAxis::Vertical => [0.0, 1.0],
        };
        let one = clamp_point([
            center[0] + axis_vector[0] * offset,
            center[1] + axis_vector[1] * offset,
        ]);
        let two = clamp_point([
            center[0] - axis_vector[0] * offset,
            center[1] - axis_vector[1] * offset,
        ]);
        let (x1, y1) = self.map_point(one);
        let (x2, y2) = self.map_point(two);
        self.move_pointer(first, x1, y1, send)?;
        self.move_pointer(second, x2, y2, send)?;
        if progress >= 1.0 {
            self.remove_pointer(second, send)?;
            self.remove_pointer(first, send)?;
            if let Some(ControlState::Zoom(state)) = self.control_states.get_mut(id) {
                state.pointers = None;
            }
            self.active_source.remove(id);
        }
        Ok(())
    }

    fn prepare_macro(&mut self, control: &ControlConfig) -> Result<(), String> {
        let id = control.id.clone();
        self.ensure_state(&id, || ControlState::Macro(MacroState::default()));
        let Some(ControlState::Macro(state)) = self.control_states.get(&id) else {
            return Ok(());
        };
        if state.running {
            return Ok(());
        }
        let has_steps = control
            .config
            .steps
            .as_ref()
            .is_some_and(|steps| !steps.is_empty());
        if !has_steps {
            return Ok(());
        }
        if let Some(ControlState::Macro(state)) = self.control_states.get_mut(&id) {
            state.running = true;
            state.step = 0;
            state.on_hold = false;
            state.pointer = None;
            state.phase_start_ms = self.now_ms;
            state.wait_until_ms = self.now_ms;
        }
        Ok(())
    }

    fn tick_macro_control<F>(&mut self, control: &ControlConfig, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let id = control.id.clone();
        let Some(steps) = control.config.steps.clone() else {
            return Ok(());
        };
        let max_iterations = steps.len() * 2 + 2;
        for _ in 0..max_iterations {
            let Some(ControlState::Macro(state)) = self.control_states.get(&id) else {
                break;
            };
            if !state.running {
                break;
            }
            let step_index = state.step;
            let on_hold = state.on_hold;
            let phase_start = state.phase_start_ms;
            let wait_until = state.wait_until_ms;
            let pointer = state.pointer;
            if step_index >= steps.len() {
                if let Some(pointer) = pointer {
                    self.remove_pointer(pointer, send)?;
                    self.purge_buttons_held_value(pointer);
                }
                if let Some(ControlState::Macro(state)) = self.control_states.get_mut(&id) {
                    state.pointer = None;
                    state.running = false;
                    state.on_hold = false;
                    state.step = 0;
                }
                self.active_source.remove(&id);
                break;
            }
            if !on_hold {
                if self.now_ms < wait_until {
                    break;
                }
                let (x, y) = self.map_point(clamp_point(steps[step_index].position));
                match self.add_pointer(x, y, send)? {
                    Some(pointer) => {
                        if let Some(ControlState::Macro(state)) = self.control_states.get_mut(&id) {
                            state.pointer = Some(pointer);
                            state.on_hold = true;
                            state.phase_start_ms = self.now_ms;
                        }
                    }
                    None => {
                        if let Some(ControlState::Macro(state)) = self.control_states.get_mut(&id) {
                            state.wait_until_ms = self.now_ms + 20;
                        }
                        break;
                    }
                }
            } else {
                let hold = u64::from(steps[step_index].duration_ms);
                if self.now_ms < phase_start + hold {
                    break;
                }
                if let Some(pointer) = pointer {
                    self.remove_pointer(pointer, send)?;
                    self.purge_buttons_held_value(pointer);
                }
                let delay = u64::from(steps[step_index].delay_ms);
                let next_step = step_index + 1;
                if let Some(ControlState::Macro(state)) = self.control_states.get_mut(&id) {
                    state.pointer = None;
                    state.on_hold = false;
                    state.step = next_step;
                    state.wait_until_ms = self.now_ms + delay;
                }
                if delay > 0 {
                    break;
                }
            }
        }
        Ok(())
    }

    fn advance_timers<F>(&mut self, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let active_ids = self
            .control_states
            .iter()
            .filter(|(_, state)| state.needs_tick())
            .map(|(id, _)| id.clone())
            .collect::<Vec<_>>();
        for id in active_ids {
            let Some(control) = self
                .profile
                .controls
                .iter()
                .find(|control| control.id == id)
                .cloned()
            else {
                self.release_control_state_by_id(&id, send)?;
                continue;
            };
            match control.kind {
                ControlType::Tap => self.tick_tap_control(&control, send)?,
                ControlType::RepeatTap => self.tick_repeat_control(&control, send)?,
                ControlType::Swipe => self.tick_swipe_control(&control, send)?,
                ControlType::Zoom => self.tick_zoom_control(&control, send)?,
                ControlType::Macro | ControlType::MultiAction => {
                    self.tick_macro_control(&control, send)?
                }
                _ => {}
            }
        }
        Ok(())
    }

    fn release_control_state_by_id<F>(&mut self, id: &str, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let Some(state) = self.control_states.get(id).cloned() else {
            return Ok(());
        };
        match state {
            ControlState::Tap(tap) => {
                if let Some(pointer) = tap.pointer {
                    self.remove_pointer(pointer, send)?;
                    self.purge_buttons_held_value(pointer);
                }
                if let Some(ControlState::Tap(state)) = self.control_states.get_mut(id) {
                    *state = TapState::default();
                }
            }
            ControlState::Repeat(repeat) => {
                if let Some(pointer) = repeat.pointer {
                    self.remove_pointer(pointer, send)?;
                    self.purge_buttons_held_value(pointer);
                }
                if let Some(ControlState::Repeat(state)) = self.control_states.get_mut(id) {
                    *state = RepeatState::default();
                }
            }
            ControlState::Swipe(swipe) => {
                if let Some(pointer) = swipe.pointer {
                    self.remove_pointer(pointer, send)?;
                    self.purge_buttons_held_value(pointer);
                }
                if let Some(ControlState::Swipe(state)) = self.control_states.get_mut(id) {
                    *state = SwipeState::default();
                }
            }
            ControlState::Zoom(zoom) => {
                if let Some((first, second)) = zoom.pointers {
                    self.remove_pointer(second, send)?;
                    self.remove_pointer(first, send)?;
                }
                if let Some(ControlState::Zoom(state)) = self.control_states.get_mut(id) {
                    *state = ZoomState::default();
                }
            }
            ControlState::Macro(macro_state) => {
                if let Some(pointer) = macro_state.pointer {
                    self.remove_pointer(pointer, send)?;
                    self.purge_buttons_held_value(pointer);
                }
                if let Some(ControlState::Macro(state)) = self.control_states.get_mut(id) {
                    *state = MacroState::default();
                }
            }
        }
        self.active_source.remove(id);
        Ok(())
    }

    fn release_all_control_states<F>(&mut self, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let mut ids = self
            .profile
            .controls
            .iter()
            .map(|control| control.id.clone())
            .collect::<Vec<_>>();
        for id in self.control_states.keys() {
            if !ids.contains(id) {
                ids.push(id.clone());
            }
        }
        for id in ids {
            self.release_control_state_by_id(&id, send)?;
        }
        self.buttons_held.clear();
        self.active_source.clear();
        Ok(())
    }

    fn allocate_pointer_id(&self) -> Option<u8> {
        (0..=31).find(|id| self.active.iter().all(|pointer| pointer.id != *id))
    }

    fn add_pointer<F>(&mut self, x: f32, y: f32, send: &mut F) -> Result<Option<u8>, String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if self.active.len() >= MAX_POINTERS {
            eprintln!("Touch limit reached; ignoring additional mapped control.");
            return Ok(None);
        }
        let Some(id) = self.allocate_pointer_id() else {
            return Err("no free Android pointer ID".into());
        };
        let pointer = Pointer::finger(id, x, y);
        let mut pointers = self.active.clone();
        pointers.push(pointer);
        let action = if self.active.is_empty() {
            Action::Down
        } else {
            Action::PointerDown
        };
        let index = (pointers.len() - 1) as u8;
        self.transmit(action, index, pointers, send)?;
        Ok(Some(id))
    }

    fn remove_pointer<F>(&mut self, id: u8, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let Some(index) = self.active.iter().position(|pointer| pointer.id == id) else {
            return Ok(());
        };
        let action = if self.active.len() == 1 {
            Action::Up
        } else {
            Action::PointerUp
        };
        self.transmit(action, index as u8, self.active.clone(), send)
    }

    fn move_pointer<F>(&mut self, id: u8, x: f32, y: f32, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let mut pointers = self.active.clone();
        let Some(pointer) = pointers.iter_mut().find(|pointer| pointer.id == id) else {
            return Ok(());
        };
        if (pointer.x - x).abs() < 0.01 && (pointer.y - y).abs() < 0.01 {
            return Ok(());
        }
        pointer.x = x;
        pointer.y = y;
        self.transmit(Action::Move, 0, pointers, send)
    }

    fn transmit<F>(
        &mut self,
        action: Action,
        action_index: u8,
        pointers: Vec<Pointer>,
        send: &mut F,
    ) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        let frame = Frame {
            sequence: 0,
            action,
            action_index,
            pointers: pointers.clone(),
        };
        let next_active = frame.next_active(&self.active)?;
        send(action, action_index, pointers)?;
        self.active = next_active;
        Ok(())
    }

    fn update_movement<F>(&mut self, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        if self.movement_held.is_empty() {
            if let Some(id) = self.movement_pointer.take() {
                self.remove_pointer(id, send)?;
            }
            return Ok(());
        }
        let dpad = self
            .profile
            .controls
            .iter()
            .find(|control| control.kind == ControlType::Dpad)
            .cloned();
        let (keys, radius, center, normalize) = match dpad {
            Some(control) => (
                control
                    .config
                    .keys
                    .clone()
                    .unwrap_or_else(|| self.profile.movement.keys.clone()),
                control
                    .config
                    .radius
                    .unwrap_or(self.profile.movement.radius),
                control.position,
                control.config.diagonal_normalize(),
            ),
            None => (
                self.profile.movement.keys.clone(),
                self.profile.movement.radius,
                self.profile.movement.center,
                true,
            ),
        };

        let up = self.movement_held.iter().any(|key| key.code == keys.up);
        let down = self.movement_held.iter().any(|key| key.code == keys.down);
        let left = self.movement_held.iter().any(|key| key.code == keys.left);
        let right = self.movement_held.iter().any(|key| key.code == keys.right);

        let mut dx = f32::from(right as u8) - f32::from(left as u8);
        let mut dy = f32::from(down as u8) - f32::from(up as u8);
        let length = (dx * dx + dy * dy).sqrt();
        if normalize && length > 1.0 {
            dx /= length;
            dy /= length;
        }

        let scale = (self.profile.display.width.min(self.profile.display.height) - 1) as f32;
        let scaled_radius = radius * scale;
        let x_norm = (center[0] + dx * scaled_radius / (self.profile.display.width - 1) as f32)
            .clamp(0.0, 1.0);
        let y_norm = (center[1] + dy * scaled_radius / (self.profile.display.height - 1) as f32)
            .clamp(0.0, 1.0);
        let (x, y) = self.map_point([x_norm, y_norm]);

        match self.movement_pointer {
            Some(id) => self.move_pointer(id, x, y, send),
            None => {
                self.movement_pointer = self.add_pointer(x, y, send)?;
                Ok(())
            }
        }
    }

    fn release_device<F>(&mut self, path: &Path, send: &mut F) -> Result<(), String>
    where
        F: FnMut(Action, u8, Vec<Pointer>) -> Result<(), String> + ?Sized,
    {
        // Release everything activated from this physical device, including
        // toggled taps, repeat pulses and in-flight gestures.
        let affected = self
            .active_source
            .iter()
            .filter(|(_, source)| source.as_path() == path)
            .map(|(id, _)| id.clone())
            .collect::<Vec<_>>();
        for id in affected {
            self.release_control_state_by_id(&id, send)?;
        }

        let button_ids = self
            .buttons_held
            .iter()
            .filter(|(source, _)| source.path == path)
            .map(|(source, id)| (source.clone(), *id))
            .collect::<Vec<_>>();
        for (source, id) in button_ids {
            self.remove_pointer(id, send)?;
            self.buttons_held.remove(&source);
        }

        let removed = self
            .movement_held
            .iter()
            .filter(|source| source.path == path)
            .cloned()
            .collect::<Vec<_>>();
        let movement_changed = !removed.is_empty();
        for source in removed {
            self.movement_held.remove(&source);
        }
        if movement_changed {
            self.update_movement(send)?;
        }
        Ok(())
    }
}

impl SourceKey {
    fn source_label(&self) -> String {
        format!("{}:{}", self.path.display(), self.code)
    }
}

fn default_control_size_for_radius(radius: f32) -> [f32; 2] {
    let diameter = (radius * 2.0).clamp(0.01, 1.0);
    [diameter, diameter]
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::input::{InputFrame, RawInputEvent};
    use evdev::KeyCode;
    use std::sync::{Arc, Mutex};

    type RecordedFrames = Arc<Mutex<Vec<(Action, u8, Vec<Pointer>)>>>;
    type FrameSink = Box<dyn FnMut(Action, u8, Vec<Pointer>) -> Result<(), String>>;

    fn profile() -> Profile {
        Profile {
            schema_version: PROFILE_SCHEMA_VERSION,
            layout_revision: 0,
            display: DisplayConfig {
                width: 1920,
                height: 1042,
                rotation: 0,
            },
            devices: DeviceConfig {
                keyboard: vec![PathBuf::from("/dev/input/event2")],
                mouse: vec![PathBuf::from("/dev/input/event13")],
                suppress: Vec::new(),
            },
            movement: MovementConfig {
                center: [0.16, 0.78],
                radius: 0.07,
                keys: MovementKeys {
                    up: KeyCode::KEY_W.0,
                    left: KeyCode::KEY_A.0,
                    down: KeyCode::KEY_S.0,
                    right: KeyCode::KEY_D.0,
                },
            },
            mouse: MouseConfig::default(),
            buttons: vec![
                ButtonConfig {
                    name: "jump".into(),
                    source: ButtonSource::Key,
                    code: KeyCode::KEY_SPACE.0,
                    position: [0.83, 0.81],
                },
                ButtonConfig {
                    name: "fire".into(),
                    source: ButtonSource::Mouse,
                    code: 272,
                    position: [0.88, 0.56],
                },
            ],
            controls: Vec::new(),
            game_controls: GameControlsConfig::default(),
        }
    }

    fn key_frame(path: &str, code: u16, value: i32) -> InputFrame {
        InputFrame {
            path: PathBuf::from(path),
            device_name: "test".into(),
            timestamp_micros: 0,
            resynchronized: false,
            events: vec![RawInputEvent {
                event_type: EV_KEY,
                code,
                value,
            }],
        }
    }

    fn capture() -> (RecordedFrames, FrameSink) {
        let events = Arc::new(Mutex::new(Vec::new()));
        let captured = Arc::clone(&events);
        let collector: FrameSink = Box::new(move |action, index, pointers| {
            captured.lock().unwrap().push((action, index, pointers));
            Ok(())
        });
        (events, collector)
    }

    fn v2_profile(controls: serde_json::Value) -> Profile {
        let mut value = serde_json::to_value(profile()).unwrap();
        value["schema_version"] = serde_json::json!(2);
        value["buttons"] = serde_json::json!([]);
        value["controls"] = controls;
        let mut profile: Profile = serde_json::from_value(value).unwrap();
        profile.ensure_controls().unwrap();
        profile.validate().unwrap();
        profile
    }

    fn key_frame_at(path: &str, code: u16, value: i32, millis: u64) -> InputFrame {
        let mut frame = key_frame(path, code, value);
        frame.timestamp_micros = u128::from(millis) * 1000;
        frame
    }

    fn tick_at(mapper: &mut TouchMapper, millis: u64, send: &mut FrameSink) {
        mapper
            .handle_message(
                DeviceMessage::Tick {
                    timestamp_micros: u128::from(millis) * 1000,
                },
                send,
            )
            .unwrap();
    }

    #[test]
    fn legacy_profile_migrates_to_typed_controls_and_keeps_the_layout_snapshot() {
        let legacy_snapshot = profile().layout_snapshot();
        let mapper = TouchMapper::new(profile());
        assert_eq!(mapper.profile.schema_version, PROFILE_SCHEMA_VERSION);
        let kinds = mapper
            .profile
            .controls
            .iter()
            .map(|control| control.kind)
            .collect::<Vec<_>>();
        assert!(kinds.contains(&ControlType::Dpad));
        assert!(kinds.contains(&ControlType::Aim));
        assert_eq!(
            kinds
                .iter()
                .filter(|kind| **kind == ControlType::Tap)
                .count(),
            2
        );
        assert_eq!(mapper.layout_snapshot(), legacy_snapshot);
        let dpad = mapper
            .profile
            .controls
            .iter()
            .find(|control| control.kind == ControlType::Dpad)
            .unwrap();
        assert_eq!(dpad.config.keys.as_ref().unwrap().up, KeyCode::KEY_W.0);
        assert_eq!(dpad.position, [0.16, 0.78]);
        let tap = mapper
            .profile
            .controls
            .iter()
            .find(|control| control.id == "jump")
            .unwrap();
        assert_eq!(tap.binding.source, Some(ButtonSource::Key));
        assert_eq!(tap.binding.code, Some(KeyCode::KEY_SPACE.0));
    }

    /// Runs timed controls against a continuous 1-frame-per-millisecond
    /// keyboard flood with the deadline-based tick scheduler polled after
    /// every frame (the same discipline as the real input loop).
    fn run_flood(
        mapper: &mut TouchMapper,
        until_ms: u64,
        mut each_ms: impl FnMut(&mut TouchMapper, u64, &mut FrameSink),
        sink: &mut FrameSink,
    ) {
        use std::time::{Duration, Instant};
        let start = Instant::now();
        let mut ticks = crate::input::TickScheduler::new(Duration::from_millis(16), start);
        for ms in 0..=until_ms {
            each_ms(mapper, ms, sink);
            // Continuous keyboard traffic: an unbound key every millisecond.
            mapper
                .handle_frame(
                    &key_frame_at(
                        "/dev/input/event2",
                        KeyCode::KEY_Z.0,
                        i32::from(ms.is_multiple_of(2)),
                        ms,
                    ),
                    sink,
                )
                .unwrap();
            if ticks.poll(start + Duration::from_millis(ms)) {
                mapper
                    .handle_message(
                        DeviceMessage::Tick {
                            timestamp_micros: u128::from(ms) * 1000,
                        },
                        sink,
                    )
                    .unwrap();
            }
        }
    }

    #[test]
    fn repeated_tap_keeps_predictable_intervals_under_keyboard_flood() {
        use std::sync::atomic::{AtomicU64, Ordering};
        let profile = v2_profile(serde_json::json!([{
            "id": "auto",
            "type": "repeat_tap",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 33},
            "activation": "hold",
            "config": {"interval_ms": 100, "max_rate_hz": 50.0, "pulse_ms": 30}
        }]));
        let mut mapper = TouchMapper::new(profile);
        let clock = std::sync::Arc::new(AtomicU64::new(0));
        let events = std::sync::Arc::new(Mutex::new(Vec::<(u64, Action, usize)>::new()));
        let mut sink: FrameSink = Box::new({
            let events = std::sync::Arc::clone(&events);
            let clock = std::sync::Arc::clone(&clock);
            move |action, _index, pointers| {
                events.lock().unwrap().push((
                    clock.load(Ordering::Relaxed),
                    action,
                    pointers.len(),
                ));
                Ok(())
            }
        });
        run_flood(
            &mut mapper,
            6_000,
            |mapper, ms, sink| {
                clock.store(ms, Ordering::Relaxed);
                if ms == 0 {
                    mapper
                        .handle_frame(&key_frame_at("/dev/input/event2", 33, 1, 0), sink)
                        .unwrap();
                }
                if ms == 5_900 {
                    mapper
                        .handle_frame(&key_frame_at("/dev/input/event2", 33, 0, 5_900), sink)
                        .unwrap();
                }
            },
            &mut sink,
        );
        let events = events.lock().unwrap();
        let mut pulse_starts = Vec::new();
        let mut held = false;
        for (ms, action, _count) in events.iter() {
            match action {
                Action::Down | Action::PointerDown => {
                    if !held {
                        pulse_starts.push(*ms);
                        held = true;
                    }
                }
                Action::Up | Action::PointerUp => held = false,
                _ => {}
            }
        }
        assert!(
            pulse_starts.len() >= 57,
            "repeat pulses starved under flood: {}",
            pulse_starts.len()
        );
        for window in pulse_starts.windows(2) {
            let interval = window[1] - window[0];
            assert!(
                (84..=116).contains(&interval),
                "repeat interval out of range: {interval} ms"
            );
        }
        // Every pulse k must land within one tick (16 ms) of its ideal slot
        // k * 100 ms: jitter is bounded and never drifts.
        let max_error = pulse_starts
            .iter()
            .enumerate()
            .map(|(index, start)| start.abs_diff(index as u64 * 100))
            .max()
            .unwrap();
        assert!(
            max_error <= 16,
            "repeat deadline error exceeded one tick: {max_error} ms"
        );
        assert!(
            mapper.active.is_empty(),
            "repeat pointer must stop on key-up"
        );
    }

    #[test]
    fn swipe_zoom_and_macro_complete_under_simultaneous_input_flood() {
        let profile = v2_profile(serde_json::json!([
            {
                "id": "flick",
                "type": "swipe",
                "position": [0.5, 0.5],
                "binding": {"source": "key", "code": 33},
                "activation": "pulse",
                "config": {"start": [0.2, 0.5], "end": [0.8, 0.5], "duration_ms": 200}
            },
            {
                "id": "pinch",
                "type": "zoom",
                "position": [0.5, 0.5],
                "config": {"center": [0.5, 0.5], "half_gap": 0.05, "spread": 0.1,
                           "duration_ms": 200, "wheel": true}
            },
            {
                "id": "combo",
                "type": "macro",
                "position": [0.4, 0.8],
                "binding": {"source": "key", "code": 50},
                "config": {"steps": [
                    {"position": [0.1, 0.1], "duration_ms": 100, "delay_ms": 0},
                    {"position": [0.2, 0.2], "duration_ms": 100, "delay_ms": 0}
                ]}
            }
        ]));
        let mut mapper = TouchMapper::new(profile);
        let (events, mut sink) = capture();
        let mut max_pointers = 0usize;
        let mut finished_at = None;
        run_flood(
            &mut mapper,
            600,
            |mapper, ms, sink| {
                if ms == 0 {
                    mapper
                        .handle_frame(&key_frame_at("/dev/input/event2", 33, 1, 0), sink)
                        .unwrap();
                }
                if ms == 10 {
                    mapper
                        .handle_frame(&key_frame_at("/dev/input/event2", 50, 1, 10), sink)
                        .unwrap();
                }
                if ms == 12 {
                    let wheel = RawInputEvent {
                        event_type: 2,
                        code: 8,
                        value: 1,
                    };
                    mapper
                        .handle_raw_event(
                            Path::new("/dev/input/event13"),
                            ButtonSource::Mouse,
                            &wheel,
                            sink,
                        )
                        .unwrap();
                }
                max_pointers = max_pointers.max(mapper.active.len());
                if ms > 300 && finished_at.is_none() && mapper.active.is_empty() {
                    finished_at = Some(ms);
                }
            },
            &mut sink,
        );
        let finished_at = finished_at.expect("timed controls must finish under flood");
        assert!(
            finished_at <= 400,
            "timed controls took too long: {finished_at} ms"
        );
        assert!(
            (1..=4).contains(&max_pointers),
            "unexpected pointer high-water mark: {max_pointers}"
        );
        assert!(
            mapper.active.is_empty(),
            "all pointers released after completion"
        );
        let actions = events.lock().unwrap();
        assert!(actions.iter().any(|frame| frame.0 == Action::Move));
        assert!(
            actions
                .iter()
                .filter(|frame| frame.0 == Action::PointerDown)
                .count()
                >= 2
        );
    }

    #[test]
    fn disconnect_during_timed_actions_releases_every_pointer() {
        let profile = v2_profile(serde_json::json!([
            {
                "id": "flick",
                "type": "swipe",
                "position": [0.5, 0.5],
                "binding": {"source": "key", "code": 33},
                "activation": "pulse",
                "config": {"start": [0.2, 0.5], "end": [0.8, 0.5], "duration_ms": 2000}
            },
            {
                "id": "pinch",
                "type": "zoom",
                "position": [0.5, 0.5],
                "config": {"center": [0.5, 0.5], "duration_ms": 2000, "wheel": true}
            },
            {
                "id": "rapid",
                "type": "repeat_tap",
                "position": [0.3, 0.3],
                "binding": {"source": "key", "code": 42},
                "activation": "toggle",
                "config": {"interval_ms": 100, "max_rate_hz": 20.0, "pulse_ms": 30}
            }
        ]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut sink) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 33, 1, 0), &mut sink)
            .unwrap();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 42, 1, 1), &mut sink)
            .unwrap();
        let wheel = RawInputEvent {
            event_type: 2,
            code: 8,
            value: 1,
        };
        mapper
            .handle_raw_event(
                Path::new("/dev/input/event13"),
                ButtonSource::Mouse,
                &wheel,
                &mut sink,
            )
            .unwrap();
        assert!(!mapper.active.is_empty());
        // Keyboard device disappears mid-gesture: swipe and repeat release at once.
        mapper
            .handle_message(
                DeviceMessage::Removed {
                    path: PathBuf::from("/dev/input/event2"),
                },
                &mut sink,
            )
            .unwrap();
        assert_eq!(mapper.active.len(), 2, "only the mouse pinch may remain");
        mapper
            .handle_message(
                DeviceMessage::Removed {
                    path: PathBuf::from("/dev/input/event13"),
                },
                &mut sink,
            )
            .unwrap();
        assert!(mapper.active.is_empty(), "every pointer must be released");
        tick_at(&mut mapper, 3000, &mut sink);
        assert!(
            mapper.active.is_empty(),
            "timers must not resurrect pointers"
        );
    }

    #[test]
    fn legacy_schema_one_file_loads_migrates_and_persists_as_schema_two() {
        let value = serde_json::json!({
            "schema_version": 1,
            "display": {"width": 1920, "height": 1080, "rotation": 0},
            "devices": {"keyboard": ["/dev/input/event2"], "mouse": ["/dev/input/event13"], "suppress": []},
            "movement": {
                "center": [0.2, 0.7], "radius": 0.12,
                "keys": {"up": 17, "left": 30, "down": 31, "right": 32}
            },
            "mouse": {"enabled": true, "look": {"enabled": true, "hold_button": 273, "activation_mode": "toggle"}},
            "buttons": [
                {"name": "jump", "source": "key", "code": 57, "position": [0.9, 0.7]},
                {"name": "fire", "source": "mouse", "code": 272, "position": [0.85, 0.65]}
            ]
        });
        let path = std::env::temp_dir().join(format!(
            "waytouch-profile-{}-legacy-v1.json",
            std::process::id()
        ));
        fs::write(&path, serde_json::to_vec(&value).unwrap()).unwrap();

        let migrated = Profile::load(&path).unwrap();
        assert_eq!(migrated.schema_version, 2);
        assert_eq!(migrated.controls.len(), 4, "dpad + two taps + aim");
        let aim = migrated
            .controls
            .iter()
            .find(|control| control.kind == ControlType::Aim)
            .unwrap();
        assert_eq!(aim.binding.source, Some(ButtonSource::Mouse));
        assert_eq!(aim.binding.code, Some(273));
        assert_eq!(aim.activation, ControlActivation::Toggle);
        assert_eq!(migrated.layout_snapshot().buttons.len(), 2);

        migrated.persist_atomic(&path).unwrap();
        let saved: serde_json::Value = serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert_eq!(saved["schema_version"], 2);
        assert_eq!(saved["controls"].as_array().unwrap().len(), 4);
        assert_eq!(saved["buttons"].as_array().unwrap().len(), 2);
        fs::remove_file(path).unwrap();
    }

    #[test]
    fn android_layout_preserves_v2_only_controls_and_rejects_trigger_conflicts() {
        let profile = v2_profile(serde_json::json!([
            {
                "id": "movement",
                "type": "dpad",
                "position": [0.2, 0.7],
                "size": [0.24, 0.24],
                "config": {"keys": {"up": 17, "left": 30, "down": 31, "right": 32}, "radius": 0.12}
            },
            {
                "id": "jump",
                "type": "tap",
                "position": [0.9, 0.7],
                "binding": {"source": "key", "code": 57}
            },
            {
                "id": "sprint",
                "type": "repeat_tap",
                "position": [0.9, 0.1],
                "binding": {"source": "key", "code": 42},
                "activation": "toggle",
                "config": {"interval_ms": 80, "max_rate_hz": 20.0, "pulse_ms": 30}
            }
        ]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut send) = capture();
        // Android rebinds jump to key 18: allowed, repeat_tap control is preserved.
        let layout: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": {"center": [0.25, 0.68], "radius": 0.13, "keys": {"up": 17, "left": 30, "down": 31, "right": 32}},
            "buttons": [{"name": "jump", "position": [0.8, 0.75], "source": "key", "code": 18}]
        }))
        .unwrap();
        mapper.apply_layout(layout, &mut send).unwrap();
        let repeat = mapper
            .profile
            .controls
            .iter()
            .find(|control| control.id == "sprint")
            .expect("v2-only control must survive an Android layout edit");
        assert_eq!(repeat.kind, ControlType::RepeatTap);
        assert_eq!(repeat.config.interval_ms, Some(80));
        assert_eq!(mapper.profile.buttons[0].code, 18);

        // Android tries to assign the repeat control's key to a tap button.
        let conflicting: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": {"center": [0.25, 0.68], "radius": 0.13},
            "buttons": [{"name": "jump", "position": [0.8, 0.75], "source": "key", "code": 42}]
        }))
        .unwrap();
        assert!(mapper.apply_layout(conflicting, &mut send).is_err());
        assert_eq!(
            mapper.profile.buttons[0].code, 18,
            "rejected layout is atomic"
        );
    }

    #[test]
    fn v2_controls_project_onto_legacy_buttons_and_movement() {
        let profile = v2_profile(serde_json::json!([
            {
                "id": "move",
                "type": "dpad",
                "position": [0.2, 0.7],
                "size": [0.28, 0.28],
                "config": {
                    "keys": {"up": 17, "left": 30, "down": 31, "right": 32},
                    "radius": 0.14
                }
            },
            {
                "id": "jump",
                "type": "tap",
                "position": [0.9, 0.7],
                "binding": {"source": "key", "code": 57}
            },
            {
                "id": "sprint",
                "type": "repeat_tap",
                "position": [0.9, 0.1],
                "binding": {"source": "key", "code": 42},
                "activation": "toggle",
                "config": {"interval_ms": 80, "max_rate_hz": 20, "pulse_ms": 30}
            },
            {
                "id": "flick",
                "type": "swipe",
                "position": [0.5, 0.5],
                "binding": {"source": "key", "code": 33},
                "activation": "pulse",
                "config": {"start": [0.2, 0.5], "end": [0.8, 0.5], "duration_ms": 150}
            },
            {
                "id": "pinch",
                "type": "zoom",
                "position": [0.5, 0.5],
                "config": {"center": [0.5, 0.5], "half_gap": 0.05, "spread": 0.1, "duration_ms": 100, "wheel": true}
            },
            {
                "id": "combo",
                "type": "macro",
                "position": [0.4, 0.8],
                "binding": {"source": "key", "code": 50},
                "config": {"steps": [
                    {"position": [0.1, 0.1], "duration_ms": 50, "delay_ms": 0},
                    {"position": [0.2, 0.2], "duration_ms": 50, "delay_ms": 0}
                ]}
            }
        ]));
        // Only tap controls project to the legacy `buttons` array.
        assert_eq!(profile.buttons.len(), 1);
        assert_eq!(profile.buttons[0].name, "jump");
        assert_eq!(profile.buttons[0].code, 57);
        assert_eq!(profile.movement.center, [0.2, 0.7]);
        assert_eq!(profile.movement.radius, 0.14);
        assert!(!profile.is_mapped_mouse_button(272));
        assert!(profile.consumes_mouse_wheel());
    }

    #[test]
    fn tap_pulse_releases_after_touch_duration() {
        let profile = v2_profile(serde_json::json!([{
            "id": "shoot",
            "type": "tap",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 18},
            "activation": "pulse",
            "config": {"touch_duration_ms": 80}
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (events, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 18, 1, 1000), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 1);
        tick_at(&mut mapper, 1050, &mut send);
        assert_eq!(mapper.active.len(), 1, "pulse must stay down for 80 ms");
        tick_at(&mut mapper, 1081, &mut send);
        assert!(mapper.active.is_empty());
        // The release edge is ignored for a pulse control.
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 18, 0, 1090), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty());
        let actions = events
            .lock()
            .unwrap()
            .iter()
            .map(|frame| frame.0)
            .collect::<Vec<_>>();
        assert_eq!(actions, vec![Action::Down, Action::Up]);
    }

    #[test]
    fn tap_toggle_holds_until_the_second_press() {
        let profile = v2_profile(serde_json::json!([{
            "id": "crouch",
            "type": "tap",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 46},
            "activation": "toggle"
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 46, 1, 10), &mut send)
            .unwrap();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 46, 0, 20), &mut send)
            .unwrap();
        assert_eq!(
            mapper.active.len(),
            1,
            "release must not clear a toggled tap"
        );
        tick_at(&mut mapper, 500, &mut send);
        assert_eq!(mapper.active.len(), 1);
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 46, 1, 600), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty(), "second press releases the toggle");
    }

    #[test]
    fn repeat_tap_pulses_without_overlap_and_stops_on_release() {
        let profile = v2_profile(serde_json::json!([{
            "id": "sprint",
            "type": "repeat_tap",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 42},
            "activation": "hold",
            "config": {"interval_ms": 100, "max_rate_hz": 50.0, "pulse_ms": 30}
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (events, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 42, 1, 0), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 1, "first pulse starts immediately");
        tick_at(&mut mapper, 20, &mut send);
        assert_eq!(mapper.active.len(), 1);
        tick_at(&mut mapper, 31, &mut send);
        assert!(mapper.active.is_empty(), "pulse ends after 30 ms");
        tick_at(&mut mapper, 80, &mut send);
        assert!(mapper.active.is_empty());
        tick_at(&mut mapper, 100, &mut send);
        assert_eq!(mapper.active.len(), 1, "second pulse starts at 100 ms");
        tick_at(&mut mapper, 131, &mut send);
        assert!(mapper.active.is_empty());
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 42, 0, 150), &mut send)
            .unwrap();
        tick_at(&mut mapper, 600, &mut send);
        assert!(mapper.active.is_empty());
        let actions = events
            .lock()
            .unwrap()
            .iter()
            .map(|frame| frame.0)
            .collect::<Vec<_>>();
        assert_eq!(
            actions,
            vec![Action::Down, Action::Up, Action::Down, Action::Up]
        );
    }

    #[test]
    fn repeat_tap_toggle_and_rate_cap_behave_predictably() {
        let profile = v2_profile(serde_json::json!([{
            "id": "auto",
            "type": "repeat_tap",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 30},
            "activation": "toggle",
            "config": {"interval_ms": 20, "max_rate_hz": 10.0, "pulse_ms": 20}
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 30, 1, 0), &mut send)
            .unwrap();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 30, 0, 5), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 1);
        tick_at(&mut mapper, 21, &mut send);
        assert!(mapper.active.is_empty());
        tick_at(&mut mapper, 60, &mut send);
        assert!(
            mapper.active.is_empty(),
            "10 Hz cap spaces pulses 100 ms apart"
        );
        tick_at(&mut mapper, 100, &mut send);
        assert_eq!(mapper.active.len(), 1);
        // A second toggle press stops the repeater and releases the pointer.
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 30, 1, 110), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty());
        tick_at(&mut mapper, 400, &mut send);
        assert!(mapper.active.is_empty());
    }

    #[test]
    fn swipe_animates_from_start_to_end_and_releases() {
        let profile = v2_profile(serde_json::json!([{
            "id": "flick",
            "type": "swipe",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 33},
            "activation": "pulse",
            "config": {"start": [0.2, 0.5], "end": [0.8, 0.5], "duration_ms": 200}
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (events, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 33, 1, 1000), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 1);
        assert!((mapper.active[0].x / 1919.0 - 0.2).abs() < 0.01);
        tick_at(&mut mapper, 1100, &mut send);
        assert!((mapper.active[0].x / 1919.0 - 0.5).abs() < 0.02);
        tick_at(&mut mapper, 1201, &mut send);
        assert!(
            mapper.active.is_empty(),
            "one-shot swipe releases at the end"
        );
        let actions = events
            .lock()
            .unwrap()
            .iter()
            .map(|frame| frame.0)
            .collect::<Vec<_>>();
        assert_eq!(actions[0], Action::Down);
        assert!(actions.contains(&Action::Move));
        assert_eq!(*actions.last().unwrap(), Action::Up);
    }

    #[test]
    fn continuous_swipe_loops_until_toggle_release() {
        let profile = v2_profile(serde_json::json!([{
            "id": "loop",
            "type": "swipe",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 34},
            "activation": "toggle",
            "config": {
                "start": [0.3, 0.5],
                "end": [0.6, 0.5],
                "duration_ms": 100,
                "continuous": true
            }
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 34, 1, 0), &mut send)
            .unwrap();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 34, 0, 1), &mut send)
            .unwrap();
        tick_at(&mut mapper, 101, &mut send);
        assert_eq!(mapper.active.len(), 1, "continuous swipe restarts itself");
        assert!((mapper.active[0].x / 1919.0 - 0.3).abs() < 0.02);
        tick_at(&mut mapper, 151, &mut send);
        assert!((mapper.active[0].x / 1919.0 - 0.45).abs() < 0.02);
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 34, 1, 200), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty(), "toggle off stops the loop");
        tick_at(&mut mapper, 500, &mut send);
        assert!(mapper.active.is_empty());
    }

    #[test]
    fn zoom_pinch_uses_two_pointers_and_wheel_notches_start_it() {
        let profile = v2_profile(serde_json::json!([{
            "id": "pinch",
            "type": "zoom",
            "position": [0.5, 0.5],
            "config": {
                "center": [0.5, 0.5],
                "axis": "horizontal",
                "direction": "in",
                "half_gap": 0.05,
                "spread": 0.1,
                "duration_ms": 100,
                "wheel": true,
                "keys": null
            }
        }]));
        let mut mapper = TouchMapper::new(profile);
        assert!(mapper.consumes_mouse_wheel());
        let (_, mut send) = capture();
        let wheel = RawInputEvent {
            event_type: 2,
            code: 8,
            value: 1,
        };
        mapper
            .handle_raw_event(
                Path::new("/dev/input/event13"),
                ButtonSource::Mouse,
                &wheel,
                &mut send,
            )
            .unwrap();
        assert_eq!(mapper.active.len(), 2);
        let xs = mapper
            .active
            .iter()
            .map(|pointer| pointer.x / 1919.0)
            .collect::<Vec<_>>();
        assert!(
            (xs[0] - 0.55).abs() < 0.01 && (xs[1] - 0.45).abs() < 0.01,
            "{xs:?}"
        );
        tick_at(&mut mapper, 50, &mut send);
        let spread = (mapper.active[0].x - mapper.active[1].x).abs() / 1919.0;
        assert!(spread > 0.2, "fingers spread during pinch-out: {spread}");
        tick_at(&mut mapper, 101, &mut send);
        assert!(mapper.active.is_empty());
    }

    #[test]
    fn macro_runs_its_steps_in_sequence() {
        let profile = v2_profile(serde_json::json!([{
            "id": "combo",
            "type": "macro",
            "position": [0.4, 0.8],
            "binding": {"source": "key", "code": 50},
            "config": {"steps": [
                {"position": [0.1, 0.1], "duration_ms": 50, "delay_ms": 0},
                {"position": [0.2, 0.2], "duration_ms": 50, "delay_ms": 20}
            ]}
        }]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 50, 1, 0), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 1);
        assert!((mapper.active[0].x / 1919.0 - 0.1).abs() < 0.01);
        tick_at(&mut mapper, 51, &mut send);
        assert_eq!(mapper.active.len(), 1);
        assert!((mapper.active[0].x / 1919.0 - 0.2).abs() < 0.01);
        tick_at(&mut mapper, 102, &mut send);
        assert!(mapper.active.is_empty());
    }

    #[test]
    fn game_controls_master_switch_disables_mapped_touches_only() {
        let mut profile = profile();
        profile.game_controls.enabled = false;
        let mut mapper = TouchMapper::new(profile);
        let (events, mut send) = capture();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_W.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 1),
                &mut send,
            )
            .unwrap();
        assert!(mapper.active.is_empty());
        assert!(events.lock().unwrap().is_empty());
        assert!(!mapper.consumes_mouse_wheel());
    }

    #[test]
    fn disabled_controls_are_inert_and_device_loss_releases_gestures() {
        let profile = v2_profile(serde_json::json!([
            {
                "id": "crouch",
                "type": "tap",
                "position": [0.5, 0.5],
                "binding": {"source": "key", "code": 46},
                "activation": "toggle",
                "enabled": false
            },
            {
                "id": "pinch",
                "type": "zoom",
                "position": [0.5, 0.5],
                "config": {"center": [0.5, 0.5], "duration_ms": 1000, "wheel": true}
            }
        ]));
        let mut mapper = TouchMapper::new(profile);
        let (_, mut send) = capture();
        mapper
            .handle_frame(&key_frame_at("/dev/input/event2", 46, 1, 0), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty(), "disabled control must not fire");
        let wheel = RawInputEvent {
            event_type: 2,
            code: 8,
            value: 1,
        };
        mapper
            .handle_raw_event(
                Path::new("/dev/input/event13"),
                ButtonSource::Mouse,
                &wheel,
                &mut send,
            )
            .unwrap();
        assert_eq!(mapper.active.len(), 2);
        mapper
            .handle_message(
                DeviceMessage::Removed {
                    path: PathBuf::from("/dev/input/event13"),
                },
                &mut send,
            )
            .unwrap();
        assert!(
            mapper.active.is_empty(),
            "device loss must release the pinch"
        );
    }

    #[test]
    fn legacy_profiles_default_layout_revision_to_zero() {
        let mut value = serde_json::to_value(profile()).unwrap();
        value.as_object_mut().unwrap().remove("layout_revision");
        let loaded: Profile = serde_json::from_value(value).unwrap();
        assert_eq!(loaded.layout_revision, 0);
        assert_eq!(loaded.schema_version, PROFILE_SCHEMA_VERSION);
    }

    #[test]
    fn profiles_without_schema_version_default_to_the_current_schema() {
        let mut value = serde_json::to_value(profile()).unwrap();
        value.as_object_mut().unwrap().remove("schema_version");
        let loaded: Profile = serde_json::from_value(value).unwrap();
        assert_eq!(loaded.schema_version, PROFILE_SCHEMA_VERSION);
        assert!(loaded.validate().is_ok());
    }

    #[test]
    fn unknown_future_profile_fields_are_tolerated() {
        let mut value = serde_json::to_value(profile()).unwrap();
        let root = value.as_object_mut().unwrap();
        root.insert(
            "future_top_level_feature".into(),
            serde_json::json!({ "enabled": true }),
        );
        let loaded: Profile = serde_json::from_value(value).unwrap();
        assert!(loaded.validate().is_ok());
    }

    #[test]
    fn newer_profile_schema_versions_fail_with_an_update_hint() {
        let mut value = serde_json::to_value(profile()).unwrap();
        value["schema_version"] = serde_json::json!(PROFILE_SCHEMA_VERSION + 1);
        let path = std::env::temp_dir().join(format!(
            "waytouch-profile-{}-newer-schema.json",
            std::process::id()
        ));
        fs::write(&path, serde_json::to_vec(&value).unwrap()).unwrap();

        let error = Profile::load(&path).unwrap_err().to_string();
        assert!(
            error.contains("newer than this WayTouch host supports"),
            "{error}"
        );

        fs::remove_file(path).unwrap();
    }

    #[test]
    fn input_codes_accept_canonical_evdev_names() {
        let profile: Profile = serde_json::from_value(serde_json::json!({
            "schema_version": PROFILE_SCHEMA_VERSION,
            "display": { "width": 1920, "height": 1080 },
            "devices": {
                "keyboard": ["/dev/input/event2"],
                "mouse": ["/dev/input/event13"],
                "suppress": []
            },
            "movement": {
                "center": [0.16, 0.78],
                "radius": 0.07,
                "keys": {
                    "up": "KEY_I",
                    "left": "key_j",
                    "down": "KEY_K",
                    "right": "KEY_L"
                }
            },
            "buttons": [
                { "name": "jump", "source": "key", "code": "KEY_SPACE", "position": [0.83, 0.81] },
                { "name": "fire", "source": "mouse", "code": "BTN_LEFT", "position": [0.88, 0.56] }
            ]
        }))
        .unwrap();

        assert_eq!(profile.movement.keys.up, KeyCode::KEY_I.0);
        assert_eq!(profile.movement.keys.left, KeyCode::KEY_J.0);
        assert_eq!(profile.movement.keys.down, KeyCode::KEY_K.0);
        assert_eq!(profile.movement.keys.right, KeyCode::KEY_L.0);
        assert_eq!(profile.buttons[0].code, KeyCode::KEY_SPACE.0);
        assert_eq!(profile.buttons[1].code, 272);
        assert!(profile.validate().is_ok());
    }

    #[test]
    fn unknown_input_code_names_fail_with_format_guidance() {
        let result: Result<Profile, _> = serde_json::from_value(serde_json::json!({
            "schema_version": PROFILE_SCHEMA_VERSION,
            "display": { "width": 1920, "height": 1080 },
            "devices": {
                "keyboard": ["/dev/input/event2"],
                "mouse": ["/dev/input/event13"],
                "suppress": []
            },
            "movement": {
                "center": [0.16, 0.78],
                "radius": 0.07,
                "keys": {
                    "up": "KEY_SPCE",
                    "left": "KEY_J",
                    "down": "KEY_K",
                    "right": "KEY_L"
                }
            },
            "buttons": []
        }));
        let error = result.unwrap_err().to_string();
        assert!(
            error.contains("unknown input code name 'KEY_SPCE'"),
            "{error}"
        );
        assert!(error.contains("KEY_SPACE or BTN_LEFT"), "{error}");
    }

    #[test]
    fn profile_serialization_keeps_numeric_input_codes_on_the_wire() {
        let profile: Profile = serde_json::from_value(serde_json::json!({
            "schema_version": PROFILE_SCHEMA_VERSION,
            "display": { "width": 1920, "height": 1080 },
            "devices": {
                "keyboard": ["/dev/input/event2"],
                "mouse": ["/dev/input/event13"],
                "suppress": []
            },
            "movement": {
                "center": [0.16, 0.78],
                "radius": 0.07,
                "keys": {
                    "up": "KEY_I",
                    "left": "KEY_J",
                    "down": "KEY_K",
                    "right": "KEY_L"
                }
            },
            "buttons": [
                { "name": "jump", "source": "key", "code": "KEY_SPACE", "position": [0.83, 0.81] }
            ]
        }))
        .unwrap();

        let value = serde_json::to_value(&profile).unwrap();
        assert_eq!(
            value["movement"]["keys"]["up"],
            serde_json::json!(KeyCode::KEY_I.0)
        );
        assert_eq!(
            value["buttons"][0]["code"],
            serde_json::json!(KeyCode::KEY_SPACE.0)
        );
        assert_eq!(
            value["schema_version"],
            serde_json::json!(PROFILE_SCHEMA_VERSION)
        );
    }

    #[test]
    fn android_layout_snapshots_accept_named_codes_too() {
        let layout: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": {
                "center": [0.32, 0.38],
                "radius": 0.14,
                "keys": {
                    "up": "KEY_W",
                    "left": "KEY_A",
                    "down": "KEY_S",
                    "right": "KEY_D"
                }
            },
            "buttons": [
                {
                    "name": "jump",
                    "position": [0.75, 0.82],
                    "source": "key",
                    "code": "KEY_SPACE"
                }
            ]
        }))
        .unwrap();

        assert_eq!(layout.movement.keys.as_ref().unwrap().up, KeyCode::KEY_W.0);
        assert_eq!(layout.buttons[0].code, Some(KeyCode::KEY_SPACE.0));

        let value = serde_json::to_value(&layout).unwrap();
        assert_eq!(
            value["buttons"][0]["code"],
            serde_json::json!(KeyCode::KEY_SPACE.0)
        );
    }

    #[test]
    fn profile_persists_layout_revision_and_positions_atomically() {
        let mut original = profile();
        original.layout_revision = 42;
        original.movement.center = [0.23, 0.74];
        let path = std::env::temp_dir().join(format!(
            "waytouch-profile-{}-revision.json",
            std::process::id()
        ));
        let _ = fs::remove_file(&path);

        original.persist_atomic(&path).unwrap();
        let restored = Profile::load(&path).unwrap();
        assert_eq!(restored.layout_revision, 42);
        assert_eq!(restored.movement.center, [0.23, 0.74]);
        assert_eq!(restored.layout_snapshot(), original.layout_snapshot());

        fs::remove_file(path).unwrap();
    }

    #[test]
    fn android_layout_change_repositions_an_active_movement_pointer() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_W.0, 1),
                &mut send,
            )
            .unwrap();
        let before = mapper.active[0];

        let layout: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": { "center": [0.32, 0.38], "radius": 0.14 },
            "buttons": [
                { "name": "jump", "position": [0.75, 0.82] },
                { "name": "fire", "position": [0.91, 0.61] }
            ]
        }))
        .unwrap();
        mapper.apply_layout(layout, &mut send).unwrap();
        mapper.refresh_movement(&mut send).unwrap();

        let frames = events.lock().unwrap();
        assert_eq!(frames.len(), 2);
        assert_eq!(frames[1].0, Action::Move);
        assert_ne!([before.x, before.y], [frames[1].2[0].x, frames[1].2[0].y]);
    }

    #[test]
    fn camera_drag_shares_the_ordered_multitouch_set_with_game_controls() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();
        assert!(mapper.camera_drag_start([0.72, 0.48], &mut send).unwrap());
        assert_eq!(mapper.active.len(), 1);
        let camera_id = mapper.camera_pointer.unwrap();

        mapper.camera_drag_move([0.76, 0.52], &mut send).unwrap();
        assert_eq!(mapper.active[0].id, camera_id);
        assert!((mapper.active[0].x - 0.76 * 1919.0).abs() < 0.01);
        assert!((mapper.active[0].y - 0.52 * 1041.0).abs() < 0.01);

        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 1),
                &mut send,
            )
            .unwrap();
        assert_eq!(mapper.active.len(), 2);
        mapper.camera_drag_end(&mut send).unwrap();
        assert_eq!(mapper.active.len(), 1);
        assert_ne!(mapper.active[0].id, camera_id);
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 0),
                &mut send,
            )
            .unwrap();
        assert!(mapper.active.is_empty());
        assert!(mapper.camera_pointer.is_none());

        let frames = events.lock().unwrap();
        assert_eq!(frames[0].0, Action::Down);
        assert_eq!(frames[1].0, Action::Move);
        assert_eq!(frames[2].0, Action::PointerDown);
        assert_eq!(frames[3].0, Action::PointerUp);
        assert_eq!(frames[4].0, Action::Up);
    }

    #[test]
    fn android_layout_can_add_remove_and_rebind_controls_without_stuck_touches() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();

        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_W.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 1),
                &mut send,
            )
            .unwrap();
        assert_eq!(mapper.active.len(), 2);

        let layout: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": {
                "center": [0.21, 0.77],
                "radius": 0.08,
                "keys": { "up": 103, "left": 105, "down": 108, "right": 106 }
            },
            "buttons": [
                {
                    "name": "jump",
                    "position": [0.74, 0.82],
                    "source": "key",
                    "code": 18
                },
                {
                    "name": "aim",
                    "position": [0.92, 0.61],
                    "source": "mouse",
                    "code": 273
                }
            ]
        }))
        .unwrap();

        mapper.apply_layout(layout, &mut send).unwrap();
        assert!(mapper.active.is_empty());
        assert!(mapper.buttons_held.is_empty());
        assert!(mapper.movement_held.is_empty());
        assert_eq!(mapper.profile.movement.keys.up, 103);
        assert_eq!(mapper.profile.buttons.len(), 2);
        assert_eq!(mapper.profile.buttons[0].code, 18);
        assert_eq!(mapper.profile.buttons[1].name, "aim");

        mapper
            .handle_frame(&key_frame("/dev/input/event2", 18, 1), &mut send)
            .unwrap();
        mapper
            .handle_frame(&key_frame("/dev/input/event13", 273, 1), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 2);

        mapper
            .handle_frame(&key_frame("/dev/input/event2", 18, 0), &mut send)
            .unwrap();
        mapper
            .handle_frame(&key_frame("/dev/input/event13", 273, 0), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty());

        let frames = events.lock().unwrap();
        assert_eq!(frames[2].0, Action::PointerUp);
        assert_eq!(frames[3].0, Action::Up);
    }

    #[test]
    fn profile_and_android_layout_accept_more_than_nine_action_buttons() {
        let mut many = profile();
        many.buttons.clear();
        for index in 0..20u16 {
            many.buttons.push(ButtonConfig {
                name: format!("action_{index}"),
                source: ButtonSource::Key,
                code: 200 + index,
                position: [
                    0.1 + (index % 8) as f32 * 0.1,
                    0.1 + (index / 8) as f32 * 0.2,
                ],
            });
        }
        assert!(many.validate().is_ok());

        let mut mapper = TouchMapper::new(profile());
        let (_, mut send) = capture();
        let buttons = (0..20u16)
            .map(|index| {
                serde_json::json!({
                    "name": format!("action_{index}"),
                    "position": [0.1 + (index % 8) as f32 * 0.1, 0.1 + (index / 8) as f32 * 0.2],
                    "source": "key",
                    "code": 200 + index
                })
            })
            .collect::<Vec<_>>();
        let layout: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": { "center": [0.16, 0.78], "radius": 0.07 },
            "buttons": buttons
        }))
        .unwrap();

        mapper.apply_layout(layout, &mut send).unwrap();
        assert_eq!(mapper.profile.buttons.len(), 20);
        mapper
            .handle_frame(&key_frame("/dev/input/event2", 219, 1), &mut send)
            .unwrap();
        assert_eq!(mapper.buttons_held.len(), 1);
        assert_eq!(mapper.active.len(), 1);
    }

    #[test]
    fn android_layout_updates_positions_and_rejects_unknown_buttons_atomically() {
        let mut mapper = TouchMapper::new(profile());
        let layout: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": { "center": [0.22, 0.72], "radius": 0.09 },
            "buttons": [
                { "name": "jump", "position": [0.75, 0.82] },
                { "name": "fire", "position": [0.91, 0.61] }
            ]
        }))
        .unwrap();
        let (_, mut send) = capture();
        mapper.apply_layout(layout, &mut send).unwrap();
        assert_eq!(mapper.profile.movement.center, [0.22, 0.72]);
        assert_eq!(mapper.profile.movement.radius, 0.09);
        assert_eq!(mapper.profile.buttons[0].position, [0.75, 0.82]);
        assert_eq!(mapper.profile.buttons[1].position, [0.91, 0.61]);

        let invalid: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": { "center": [0.3, 0.7], "radius": 0.1 },
            "buttons": [
                { "name": "jump", "position": [0.1, 0.1] },
                { "name": "unknown", "position": [0.9, 0.9] }
            ]
        }))
        .unwrap();
        assert!(mapper.apply_layout(invalid, &mut send).is_err());
        assert_eq!(mapper.profile.movement.center, [0.22, 0.72]);
        assert_eq!(mapper.profile.buttons[0].position, [0.75, 0.82]);
    }

    #[test]
    fn android_layout_rejects_out_of_range_movement_keys_before_persisting() {
        // A movement key above 767 passes serde but is rejected by
        // Profile::validate(); accepting it here would poison the persisted
        // profile and make every later start fail.
        let mut mapper = TouchMapper::new(profile());
        let poisoned: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": {
                "center": [0.22, 0.72],
                "radius": 0.09,
                "keys": { "up": 60000, "left": 30, "down": 31, "right": 32 }
            },
            "buttons": []
        }))
        .unwrap();
        let (_, mut send) = capture();
        assert!(mapper.apply_layout(poisoned, &mut send).is_err());
        assert_eq!(
            mapper.profile.movement.keys.up,
            KeyCode::KEY_W.0,
            "rejected layout must not modify the movement keys"
        );

        // The same guard as Profile::validate for duplicates and reserved codes.
        let duplicated: LayoutSnapshot = serde_json::from_value(serde_json::json!({
            "movement": {
                "center": [0.22, 0.72],
                "radius": 0.09,
                "keys": { "up": 30, "left": 30, "down": 31, "right": 32 }
            },
            "buttons": []
        }))
        .unwrap();
        assert!(mapper.apply_layout(duplicated, &mut send).is_err());
    }

    #[test]
    fn wasd_uses_one_pointer_and_moves_diagonally() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_W.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_D.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_W.0, 0),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_D.0, 0),
                &mut send,
            )
            .unwrap();

        let events = events.lock().unwrap();
        assert_eq!(events.len(), 4);
        assert_eq!(events[0].0, Action::Down);
        assert_eq!(events[1].0, Action::Move);
        assert_eq!(events[2].0, Action::Move);
        assert_eq!(events[3].0, Action::Up);
        assert!(mapper.active.is_empty());
    }

    #[test]
    fn action_buttons_are_independent_simultaneous_pointers() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(&key_frame("/dev/input/event13", 272, 1), &mut send)
            .unwrap();
        assert_eq!(mapper.active.len(), 2);
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 0),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(&key_frame("/dev/input/event13", 272, 0), &mut send)
            .unwrap();
        assert!(mapper.active.is_empty());

        let events = events.lock().unwrap();
        assert_eq!(events[0].0, Action::Down);
        assert_eq!(events[1].0, Action::PointerDown);
        assert_eq!(events[2].0, Action::PointerUp);
        assert_eq!(events[3].0, Action::Up);
    }

    #[test]
    fn key_autorepeat_does_not_create_extra_fingers() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();
        mapper
            .handle_raw_event(
                Path::new("/dev/input/event2"),
                ButtonSource::Key,
                &RawInputEvent {
                    event_type: EV_KEY,
                    code: KeyCode::KEY_SPACE.0,
                    value: 1,
                },
                &mut send,
            )
            .unwrap();
        mapper
            .handle_raw_event(
                Path::new("/dev/input/event2"),
                ButtonSource::Key,
                &RawInputEvent {
                    event_type: EV_KEY,
                    code: KeyCode::KEY_SPACE.0,
                    value: 2,
                },
                &mut send,
            )
            .unwrap();
        assert_eq!(mapper.active.len(), 1);
        assert_eq!(events.lock().unwrap().len(), 1);
    }

    #[test]
    fn movement_and_action_buttons_share_one_ordered_pointer_set() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();

        for (path, code, value) in [
            ("/dev/input/event2", KeyCode::KEY_W.0, 1),
            ("/dev/input/event2", KeyCode::KEY_SPACE.0, 1),
            ("/dev/input/event13", 272, 1),
            ("/dev/input/event2", KeyCode::KEY_W.0, 0),
            ("/dev/input/event2", KeyCode::KEY_SPACE.0, 0),
            ("/dev/input/event13", 272, 0),
        ] {
            mapper
                .handle_frame(&key_frame(path, code, value), &mut send)
                .unwrap();
        }

        let events = events.lock().unwrap();
        let actions = events.iter().map(|event| event.0).collect::<Vec<_>>();
        assert_eq!(
            actions,
            vec![
                Action::Down,
                Action::PointerDown,
                Action::PointerDown,
                Action::PointerUp,
                Action::PointerUp,
                Action::Up
            ]
        );
        assert!(mapper.active.is_empty());
    }

    #[test]
    fn keyboard_and_mouse_bindings_do_not_cross_trigger() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();

        mapper
            .handle_frame(
                &key_frame("/dev/input/event13", KeyCode::KEY_SPACE.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(&key_frame("/dev/input/event2", 272, 1), &mut send)
            .unwrap();

        assert!(mapper.active.is_empty());
        assert!(events.lock().unwrap().is_empty());
    }

    #[test]
    fn profile_accepts_stable_udev_event_symlinks() {
        assert!(is_event_node(Path::new(
            "/dev/input/by-id/usb-15ca_USB_Optical_Mouse-event-mouse"
        )));
        assert!(is_event_node(Path::new(
            "/dev/input/by-path/platform-i8042-serio-0-event-kbd"
        )));
        assert!(is_event_node(Path::new(
            "/dev/input/by-path/platform-AMDI0010:03-event-mouse"
        )));
        assert!(!is_event_node(Path::new(
            "/dev/input/by-id/usb-15ca_USB_Optical_Mouse-mouse"
        )));
    }

    #[test]
    fn profile_button_name_limit_counts_unicode_characters() {
        let mut valid = profile();
        valid.buttons[0].name = "ی".repeat(MAX_BUTTON_NAME_LENGTH);
        assert!(valid.validate().is_ok());

        let mut invalid = profile();
        invalid.buttons[0].name = "ی".repeat(MAX_BUTTON_NAME_LENGTH + 1);
        assert!(invalid.validate().is_err());
    }

    #[test]
    fn profile_reserves_f1_f2_but_allows_f3_as_a_normal_binding() {
        let mut movement_profile = profile();
        movement_profile.movement.keys.up = KeyCode::KEY_F2.0;
        assert!(movement_profile.validate().is_err());

        let mut action_profile = profile();
        action_profile.buttons[0].source = ButtonSource::Key;
        action_profile.buttons[0].code = KeyCode::KEY_F2.0;
        assert!(action_profile.validate().is_err());
        let mut f1_movement = profile();
        f1_movement.movement.keys.up = KeyCode::KEY_F1.0;
        assert!(f1_movement.validate().is_err());

        let mut f1_action = profile();
        f1_action.buttons[0].source = ButtonSource::Key;
        f1_action.buttons[0].code = KeyCode::KEY_F1.0;
        assert!(f1_action.validate().is_err());

        let mut f3_movement = profile();
        f3_movement.movement.keys.up = KeyCode::KEY_F3.0;
        assert!(f3_movement.validate().is_ok());

        let mut f3_action = profile();
        f3_action.buttons[0].source = ButtonSource::Key;
        f3_action.buttons[0].code = KeyCode::KEY_F3.0;
        assert!(f3_action.validate().is_ok());
    }

    #[test]
    fn profile_rejects_out_of_range_touch_coordinates() {
        let mut configured = profile();
        configured.buttons[0].position = [1.01, 0.5];
        assert!(configured.validate().is_err());
    }

    #[test]
    fn disconnected_device_releases_its_held_controls() {
        let mut mapper = TouchMapper::new(profile());
        let (events, mut send) = capture();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_W.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_frame(
                &key_frame("/dev/input/event2", KeyCode::KEY_SPACE.0, 1),
                &mut send,
            )
            .unwrap();
        mapper
            .handle_message(
                DeviceMessage::Removed {
                    path: PathBuf::from("/dev/input/event2"),
                },
                &mut send,
            )
            .unwrap();
        assert!(mapper.active.is_empty());
        let events = events.lock().unwrap();
        assert_eq!(events.last().unwrap().0, Action::Up);
        assert!(events.iter().any(|event| event.0 == Action::PointerUp));
    }
    #[test]
    fn fresh_profile_template_can_be_validated_before_discovery_but_is_not_runnable() {
        let mut template = profile();
        template.devices.keyboard.clear();
        template.devices.mouse.clear();

        assert!(template.validate().is_ok());
        assert!(!template.has_required_devices());
        assert!(
            template
                .replace_device_paths(
                    vec![PathBuf::from("/dev/input/by-path/test-keyboard-event-kbd")],
                    vec![PathBuf::from("/dev/input/by-id/test-mouse-event-mouse")],
                    Vec::new(),
                )
                .is_ok()
        );
        assert!(template.has_required_devices());
    }
    #[test]
    fn live_display_resize_rescales_active_touch_points_without_releasing_them() {
        let mut mapper = TouchMapper::new(profile());
        let mut emitted = Vec::<(Action, Vec<Pointer>)>::new();
        mapper
            .camera_drag_start([0.75, 0.25], &mut |action, _index, pointers| {
                emitted.push((action, pointers));
                Ok(())
            })
            .unwrap();
        assert_eq!(mapper.active.len(), 1);
        let original = mapper.active[0];
        assert!((original.x / 1919.0 - 0.75).abs() < 0.0001);
        assert!((original.y / 1041.0 - 0.25).abs() < 0.0001);

        mapper
            .set_display_geometry(1042, 1920, 0, &mut |action, _index, pointers| {
                emitted.push((action, pointers));
                Ok(())
            })
            .unwrap();

        assert_eq!(mapper.active.len(), 1);
        let resized = mapper.active[0];
        assert!((resized.x / 1041.0 - 0.75).abs() < 0.0001);
        assert!((resized.y / 1919.0 - 0.25).abs() < 0.0001);
        assert_eq!(emitted.last().unwrap().0, Action::Move);
        assert_eq!(emitted.last().unwrap().1, mapper.active);
    }
    #[test]
    fn display_rotation_rotates_new_and_active_touch_points_clockwise() {
        let mut mapper = TouchMapper::new(profile());
        mapper.set_rotation_delta(0);
        let mut emitted = Vec::<(Action, Vec<Pointer>)>::new();
        mapper
            .camera_drag_start([0.2, 0.3], &mut |action, _index, pointers| {
                emitted.push((action, pointers));
                Ok(())
            })
            .unwrap();
        let before = mapper.active[0];
        assert!((before.x / 1919.0 - 0.2).abs() < 0.0001);
        assert!((before.y / 1041.0 - 0.3).abs() < 0.0001);

        mapper
            .set_display_geometry(1080, 1920, 1, &mut |action, _index, pointers| {
                emitted.push((action, pointers));
                Ok(())
            })
            .unwrap();
        let rotated = mapper.active[0];
        assert!((rotated.x / 1079.0 - 0.7).abs() < 0.0001);
        assert!((rotated.y / 1919.0 - 0.2).abs() < 0.0001);

        mapper
            .camera_drag_end(&mut |action, _index, pointers| {
                emitted.push((action, pointers));
                Ok(())
            })
            .unwrap();
        mapper
            .camera_drag_start([0.2, 0.3], &mut |action, _index, pointers| {
                emitted.push((action, pointers));
                Ok(())
            })
            .unwrap();
        let next = mapper.active.last().unwrap();
        assert!((next.x / 1079.0 - 0.7).abs() < 0.0001);
        assert!((next.y / 1919.0 - 0.2).abs() < 0.0001);
    }
}
