//! Generic, extensible game-control model (profile schema v2).
//!
//! Profile schema v1 described a fixed set of controls: a movement joystick,
//! a list of tap buttons and the mouse-look camera. Schema v2 keeps those
//! fields as the wire/Android projection and adds a `controls` array where
//! every on-screen control is one typed, normalised definition:
//!
//! ```json
//! {
//!   "id": "crouch",
//!   "type": "tap",
//!   "label": "Crouch",
//!   "position": [0.85, 0.92],
//!   "size": [0.07, 0.07],
//!   "binding": {"source": "key", "code": 46},
//!   "activation": "hold",
//!   "visible": true,
//!   "enabled": true,
//!   "opacity": 0.6,
//!   "config": {"touch_duration_ms": 60}
//! }
//! ```
//!
//! `tap` and `dpad` controls are projected to the legacy `buttons` and
//! `movement` fields so the Android service, the Android editor and the
//! WTCH v2 wire protocol keep working unchanged. `aim` mirrors the existing
//! `mouse.look` camera engine (which remains authoritative for its tuning).

use crate::mapping::{ButtonSource, MovementKeys};
use serde::{Deserialize, Serialize};
use std::collections::HashSet;

pub(crate) const MAX_CONTROLS: usize = 64;
pub(crate) const MAX_CONTROL_ID_LENGTH: usize = 40;
pub(crate) const MAX_MACRO_STEPS: usize = 16;

/// Linux `EV_KEY` codes used by the controller for global hotkeys.
pub(crate) const RESERVED_GLOBAL_KEY_CODES: [u16; 7] = [
    1,   // KEY_ESC
    29,  // KEY_LEFTCTRL
    56,  // KEY_LEFTALT
    59,  // KEY_F1 (mouse capture)
    60,  // KEY_F2 (camera Aim lock)
    97,  // KEY_RIGHTCTRL
    100, // KEY_RIGHTALT
];

pub(crate) const MAX_KEY_CODE: u16 = 767;
pub(crate) const MIN_MOUSE_BUTTON_CODE: u16 = 272;
pub(crate) const MAX_MOUSE_BUTTON_CODE: u16 = 287;

pub(crate) fn default_control_size() -> [f32; 2] {
    [0.07, 0.07]
}

pub(crate) fn default_true() -> bool {
    true
}

pub(crate) fn default_opacity() -> f32 {
    0.6
}

/// Every control family the profile schema knows about. Types whose engine
/// implementation is not shipped yet stay parseable so a future profile fails
/// with a clear validation message instead of an opaque serde error.
#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq, Hash)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ControlType {
    Tap,
    RepeatTap,
    Dpad,
    Aim,
    Swipe,
    Zoom,
    Macro,
    MultiAction,
    FreeLook,
    MobaDpad,
    MobaSkill,
    Tilt,
    GamepadButton,
}

impl ControlType {
    /// Types executed by the Rust input engine and exposed by both editors.
    pub(crate) fn is_implemented(self) -> bool {
        matches!(
            self,
            Self::Tap
                | Self::RepeatTap
                | Self::Dpad
                | Self::Aim
                | Self::Swipe
                | Self::Zoom
                | Self::Macro
                | Self::MultiAction
        )
    }

    pub(crate) fn as_str(self) -> &'static str {
        match self {
            Self::Tap => "tap",
            Self::RepeatTap => "repeat_tap",
            Self::Dpad => "dpad",
            Self::Aim => "aim",
            Self::Swipe => "swipe",
            Self::Zoom => "zoom",
            Self::Macro => "macro",
            Self::MultiAction => "multi_action",
            Self::FreeLook => "free_look",
            Self::MobaDpad => "moba_dpad",
            Self::MobaSkill => "moba_skill",
            Self::Tilt => "tilt",
            Self::GamepadButton => "gamepad_button",
        }
    }
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ControlActivation {
    /// Active while the physical input is held (down on press, up on release).
    #[default]
    Hold,
    /// Each press flips the control between active and inactive.
    Toggle,
    /// A fixed-duration pulse on press; the release edge is ignored.
    Pulse,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ZoomAxis {
    #[default]
    Horizontal,
    Vertical,
}

#[derive(Clone, Copy, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub(crate) enum ZoomDirection {
    /// Fingers spread apart: pinch-out (zoom in).
    #[default]
    In,
    /// Fingers move together: pinch-in (zoom out).
    Out,
}

#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq, Eq)]
#[serde(default)]
pub(crate) struct ControlBinding {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub(crate) source: Option<ButtonSource>,
    #[serde(
        default,
        skip_serializing_if = "Option::is_none",
        deserialize_with = "crate::mapping::deserialize_optional_input_code"
    )]
    pub(crate) code: Option<u16>,
}

impl ControlBinding {
    pub(crate) fn complete(&self) -> Option<(ButtonSource, u16)> {
        match (self.source, self.code) {
            (Some(source), Some(code)) => Some((source, code)),
            _ => None,
        }
    }

    pub(crate) fn matches(&self, source: ButtonSource, code: u16) -> bool {
        self.source == Some(source) && self.code == Some(code)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
pub(crate) struct MacroStep {
    pub(crate) position: [f32; 2],
    #[serde(default = "default_macro_step_duration")]
    pub(crate) duration_ms: u32,
    #[serde(default)]
    pub(crate) delay_ms: u32,
}

fn default_macro_step_duration() -> u32 {
    60
}

/// Type-specific options. Every field is optional and omitted from the saved
/// profile when unset, so the same flat object serves every control type and
/// unknown future fields keep round-tripping through serde's default map.
#[derive(Clone, Debug, Default, Deserialize, Serialize, PartialEq)]
#[serde(default)]
pub(crate) struct ControlOptions {
    /// Tap / repeated tap: how long one virtual touch stays down.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) touch_duration_ms: Option<u32>,
    /// Repeated tap: time between consecutive touch starts.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) interval_ms: Option<u32>,
    /// Repeated tap: hard upper bound on pulses per second.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) max_rate_hz: Option<f32>,
    /// Repeated tap: down-time of each pulse (must not exceed the interval).
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) pulse_ms: Option<u32>,
    /// Swipe: normalized start and end positions.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) start: Option<[f32; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) end: Option<[f32; 2]>,
    /// Swipe / zoom / macro timing.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) duration_ms: Option<u32>,
    /// Swipe: restart immediately after completion while active.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) continuous: Option<bool>,
    /// Zoom: pinch anchor, axis and finger spread.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) center: Option<[f32; 2]>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) axis: Option<ZoomAxis>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) direction: Option<ZoomDirection>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) half_gap: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) spread: Option<f32>,
    /// Zoom: convert physical mouse-wheel events into pinch steps.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) wheel: Option<bool>,
    /// D-Pad: direction keys, radius and diagonal normalization.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) keys: Option<MovementKeys>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) radius: Option<f32>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) diagonal_normalize: Option<bool>,
    /// Macro / multi-action: ordered tap steps.
    #[serde(skip_serializing_if = "Option::is_none")]
    pub(crate) steps: Option<Vec<MacroStep>>,
}

impl ControlOptions {
    pub(crate) fn touch_duration_ms(&self) -> u32 {
        self.touch_duration_ms.unwrap_or(60).clamp(1, 2000)
    }

    pub(crate) fn interval_ms(&self) -> u32 {
        self.interval_ms.unwrap_or(100).clamp(20, 5000)
    }

    pub(crate) fn max_rate_hz(&self) -> f32 {
        self.max_rate_hz.unwrap_or(25.0).clamp(1.0, 50.0)
    }

    /// Effective repeat interval after applying the maximum rate cap.
    pub(crate) fn effective_interval_ms(&self) -> u32 {
        let rate_floor = (1000.0 / self.max_rate_hz()).ceil() as u32;
        self.interval_ms().max(rate_floor)
    }

    pub(crate) fn pulse_ms(&self) -> u32 {
        let interval = self.effective_interval_ms();
        self.pulse_ms
            .unwrap_or_else(|| (interval / 2).clamp(5, 50))
            .min(interval)
    }

    pub(crate) fn duration_ms(&self) -> u32 {
        self.duration_ms.unwrap_or(300).clamp(20, 10_000)
    }

    pub(crate) fn continuous(&self) -> bool {
        self.continuous.unwrap_or(false)
    }

    pub(crate) fn center(&self) -> [f32; 2] {
        self.center.unwrap_or([0.5, 0.5])
    }

    pub(crate) fn axis(&self) -> ZoomAxis {
        self.axis.unwrap_or_default()
    }

    pub(crate) fn direction(&self) -> ZoomDirection {
        self.direction.unwrap_or_default()
    }

    pub(crate) fn half_gap(&self) -> f32 {
        self.half_gap.unwrap_or(0.06).clamp(0.005, 0.25)
    }

    pub(crate) fn spread(&self) -> f32 {
        self.spread.unwrap_or(0.12).clamp(0.01, 0.5)
    }

    pub(crate) fn wheel(&self) -> bool {
        self.wheel.unwrap_or(false)
    }

    pub(crate) fn diagonal_normalize(&self) -> bool {
        self.diagonal_normalize.unwrap_or(true)
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq)]
pub(crate) struct ControlConfig {
    pub(crate) id: String,
    #[serde(rename = "type")]
    pub(crate) kind: ControlType,
    #[serde(default)]
    pub(crate) label: String,
    pub(crate) position: [f32; 2],
    #[serde(default = "default_control_size")]
    pub(crate) size: [f32; 2],
    #[serde(default)]
    pub(crate) binding: ControlBinding,
    #[serde(default)]
    pub(crate) activation: ControlActivation,
    #[serde(default = "default_true")]
    pub(crate) visible: bool,
    #[serde(default = "default_true")]
    pub(crate) enabled: bool,
    #[serde(default = "default_opacity")]
    pub(crate) opacity: f32,
    #[serde(default)]
    pub(crate) config: ControlOptions,
}

fn valid_normalized(point: [f32; 2]) -> bool {
    point
        .iter()
        .all(|value| value.is_finite() && (0.0..=1.0).contains(value))
}

pub(crate) fn valid_key_code(code: u16) -> bool {
    code <= MAX_KEY_CODE && !RESERVED_GLOBAL_KEY_CODES.contains(&code)
}

pub(crate) fn valid_mouse_code(code: u16) -> bool {
    (MIN_MOUSE_BUTTON_CODE..=MAX_MOUSE_BUTTON_CODE).contains(&code)
}

impl ControlConfig {
    pub(crate) fn new(id: String, kind: ControlType, position: [f32; 2]) -> Self {
        Self {
            id,
            kind,
            label: String::new(),
            position,
            size: default_control_size(),
            binding: ControlBinding::default(),
            activation: ControlActivation::default(),
            visible: true,
            enabled: true,
            opacity: default_opacity(),
            config: ControlOptions::default(),
        }
    }

    fn validate_type_options(&self) -> Result<(), String> {
        let id = &self.id;
        match self.kind {
            ControlType::Tap => {
                if self.binding.complete().is_none() {
                    return Err(format!(
                        "tap control '{id}' must define both binding source and code"
                    ));
                }
                if let Some(duration) = self.config.touch_duration_ms
                    && !(1..=2000).contains(&duration)
                {
                    return Err(format!(
                        "tap control '{id}' touch_duration_ms must be in [1, 2000]"
                    ));
                }
            }
            ControlType::RepeatTap => {
                if self.binding.complete().is_none() {
                    return Err(format!(
                        "repeat_tap control '{id}' must define both binding source and code"
                    ));
                }
                if let Some(interval) = self.config.interval_ms
                    && !(20..=5000).contains(&interval)
                {
                    return Err(format!(
                        "repeat_tap control '{id}' interval_ms must be in [20, 5000]"
                    ));
                }
                if let Some(rate) = self.config.max_rate_hz
                    && (!rate.is_finite() || !(1.0..=50.0).contains(&rate))
                {
                    return Err(format!(
                        "repeat_tap control '{id}' max_rate_hz must be finite and in [1, 50]"
                    ));
                }
                if let Some(pulse) = self.config.pulse_ms
                    && (pulse < 5 || pulse > self.config.effective_interval_ms())
                {
                    return Err(format!(
                        "repeat_tap control '{id}' pulse_ms must be in [5, effective interval]"
                    ));
                }
            }
            ControlType::Dpad => {
                if self.config.keys.is_none() {
                    return Err(format!(
                        "dpad control '{id}' requires config.keys with up/left/down/right"
                    ));
                }
                if let Some(radius) = self.config.radius
                    && (!radius.is_finite() || !(0.001..=0.5).contains(&radius))
                {
                    return Err(format!(
                        "dpad control '{id}' radius must be finite and in [0.001, 0.5]"
                    ));
                }
            }
            ControlType::Aim => {
                // The aim control mirrors mouse.look; its binding/activation are
                // re-derived from the camera engine on load instead of being
                // validated as an independent trigger.
            }
            ControlType::Swipe => {
                let start = self.config.start;
                let end = self.config.end;
                if start.is_none_or(|value| !valid_normalized(value))
                    || end.is_none_or(|value| !valid_normalized(value))
                {
                    return Err(format!(
                        "swipe control '{id}' requires normalized config.start and config.end"
                    ));
                }
                if let Some(duration) = self.config.duration_ms
                    && !(20..=10_000).contains(&duration)
                {
                    return Err(format!(
                        "swipe control '{id}' duration_ms must be in [20, 10000]"
                    ));
                }
                if self.binding.complete().is_none() {
                    return Err(format!(
                        "swipe control '{id}' must define both binding source and code"
                    ));
                }
            }
            ControlType::Zoom => {
                let half_gap = self.config.half_gap();
                let spread = self.config.spread();
                if !valid_normalized(self.config.center()) {
                    return Err(format!(
                        "zoom control '{id}' center must be normalized to [0, 1]"
                    ));
                }
                if half_gap + spread > 0.5 {
                    return Err(format!(
                        "zoom control '{id}' half_gap + spread must not exceed 0.5"
                    ));
                }
                if let Some(duration) = self.config.duration_ms
                    && !(20..=2000).contains(&duration)
                {
                    return Err(format!(
                        "zoom control '{id}' duration_ms must be in [20, 2000]"
                    ));
                }
                if !self.config.wheel() && self.binding.complete().is_none() {
                    return Err(format!(
                        "zoom control '{id}' needs a binding or config.wheel=true"
                    ));
                }
            }
            ControlType::Macro | ControlType::MultiAction => {
                if self.binding.complete().is_none() {
                    return Err(format!(
                        "{} control '{id}' must define both binding source and code",
                        self.kind.as_str()
                    ));
                }
                let Some(steps) = self.config.steps.as_ref() else {
                    return Err(format!(
                        "{} control '{id}' requires config.steps",
                        self.kind.as_str()
                    ));
                };
                if steps.is_empty() || steps.len() > MAX_MACRO_STEPS {
                    return Err(format!(
                        "{} control '{id}' must have 1..={MAX_MACRO_STEPS} steps",
                        self.kind.as_str()
                    ));
                }
                let mut total = 0u32;
                for (index, step) in steps.iter().enumerate() {
                    if !valid_normalized(step.position) {
                        return Err(format!(
                            "{} control '{id}' step {index} position must be normalized",
                            self.kind.as_str()
                        ));
                    }
                    if !(10..=5000).contains(&step.duration_ms) {
                        return Err(format!(
                            "{} control '{id}' step {index} duration_ms must be in [10, 5000]",
                            self.kind.as_str()
                        ));
                    }
                    if step.delay_ms > 5000 {
                        return Err(format!(
                            "{} control '{id}' step {index} delay_ms must be at most 5000",
                            self.kind.as_str()
                        ));
                    }
                    total = total
                        .saturating_add(step.duration_ms)
                        .saturating_add(step.delay_ms);
                }
                if total > 60_000 {
                    return Err(format!(
                        "{} control '{id}' total runtime must not exceed 60 seconds",
                        self.kind.as_str()
                    ));
                }
            }
            other => {
                return Err(format!(
                    "control type '{}' is reserved in the WayTouch schema but is not implemented by this release",
                    other.as_str()
                ));
            }
        }
        Ok(())
    }

    /// Validate one control in isolation (identity, geometry and type options).
    pub(crate) fn validate_shape(&self) -> Result<(), String> {
        let id = &self.id;
        if id.trim().is_empty() || id.chars().count() > MAX_CONTROL_ID_LENGTH {
            return Err(format!(
                "control ids must be non-empty and at most {MAX_CONTROL_ID_LENGTH} characters"
            ));
        }
        if id != id.trim() {
            return Err(format!(
                "control id '{id}' must not start or end with whitespace"
            ));
        }
        if !self.kind.is_implemented() {
            return Err(format!(
                "control type '{}' is reserved in the WayTouch schema but is not implemented by this release",
                self.kind.as_str()
            ));
        }
        if !valid_normalized(self.position) {
            return Err(format!(
                "control '{id}' position must be normalized to [0, 1]"
            ));
        }
        if self
            .size
            .iter()
            .any(|value| !value.is_finite() || *value <= 0.0 || *value > 1.0)
        {
            return Err(format!(
                "control '{id}' size must be two finite values in (0, 1]"
            ));
        }
        if !self.opacity.is_finite() || !(0.0..=1.0).contains(&self.opacity) {
            return Err(format!("control '{id}' opacity must be in [0, 1]"));
        }
        match (self.binding.source, self.binding.code) {
            (Some(source), Some(code)) => {
                let valid = match source {
                    ButtonSource::Key => valid_key_code(code),
                    ButtonSource::Mouse => valid_mouse_code(code),
                };
                if !valid {
                    return Err(format!(
                        "control '{id}' has an invalid {:?} input code {code}",
                        source
                    ));
                }
            }
            (None, None) => {}
            _ => {
                return Err(format!(
                    "control '{id}' binding source and code must be supplied together"
                ));
            }
        }
        self.validate_type_options()
    }

    /// Physical triggers this control listens to. Aim controls are driven by
    /// the mouse-look engine and do not participate in trigger uniqueness.
    pub(crate) fn triggers(&self) -> Vec<(ButtonSource, u16)> {
        if self.kind == ControlType::Aim {
            return Vec::new();
        }
        match self.kind {
            ControlType::Dpad => {
                let keys = self.config.keys.as_ref();
                keys.map(|keys| {
                    [keys.up, keys.left, keys.down, keys.right]
                        .into_iter()
                        .map(|code| (ButtonSource::Key, code))
                        .collect()
                })
                .unwrap_or_default()
            }
            _ => self.binding.complete().into_iter().collect(),
        }
    }
}

/// Validate a full control list: unique ids, unique triggers, at most one aim
/// control, and each control's shape/type options. `legacy_movement_codes` is
/// empty for schema v2 profiles (the D-Pad keys live inside the controls).
pub(crate) fn validate_controls(
    controls: &[ControlConfig],
    legacy_movement_codes: &HashSet<u16>,
) -> Result<(), String> {
    if controls.len() > MAX_CONTROLS {
        return Err(format!(
            "a profile can define at most {MAX_CONTROLS} controls"
        ));
    }
    let mut ids = HashSet::new();
    let mut triggers = HashSet::new();
    let mut aim_count = 0usize;
    for control in controls {
        if !ids.insert(control.id.as_str()) {
            return Err(format!("duplicate control id '{}'", control.id));
        }
        control.validate_shape()?;
        if control.kind == ControlType::Aim {
            aim_count += 1;
            if aim_count > 1 {
                return Err("a profile can define at most one aim control".into());
            }
        }
        for (source, code) in control.triggers() {
            if source == ButtonSource::Key && legacy_movement_codes.contains(&code) {
                return Err(format!(
                    "control '{}' reuses a movement key; each key must have one role",
                    control.id
                ));
            }
            if !triggers.insert((source, code)) {
                return Err(format!(
                    "duplicate {:?} trigger code {code} on control '{}'",
                    source, control.id
                ));
            }
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn tap(id: &str, code: u16) -> ControlConfig {
        let mut control = ControlConfig::new(id.into(), ControlType::Tap, [0.5, 0.5]);
        control.binding = ControlBinding {
            source: Some(ButtonSource::Key),
            code: Some(code),
        };
        control
    }

    #[test]
    fn control_json_round_trips_with_type_specific_options() {
        let json = serde_json::json!({
            "id": "sprint",
            "type": "repeat_tap",
            "label": "Sprint",
            "position": [0.9, 0.1],
            "size": [0.08, 0.08],
            "binding": {"source": "key", "code": "KEY_LEFTSHIFT"},
            "activation": "toggle",
            "visible": true,
            "enabled": true,
            "opacity": 0.5,
            "config": {"interval_ms": 80, "max_rate_hz": 20, "pulse_ms": 30}
        });
        let control: ControlConfig = serde_json::from_value(json).unwrap();
        assert_eq!(control.kind, ControlType::RepeatTap);
        assert_eq!(control.binding.code, Some(42));
        assert_eq!(control.activation, ControlActivation::Toggle);
        assert_eq!(control.config.effective_interval_ms(), 80);
        assert!(control.validate_shape().is_ok());
        let saved = serde_json::to_value(&control).unwrap();
        assert_eq!(saved["binding"]["code"], 42);
        assert_eq!(saved["config"]["pulse_ms"], 30);
    }

    #[test]
    fn reserved_control_types_fail_with_a_clear_message() {
        for kind in [
            ControlType::FreeLook,
            ControlType::MobaDpad,
            ControlType::MobaSkill,
            ControlType::Tilt,
            ControlType::GamepadButton,
        ] {
            let control = ControlConfig::new("x".into(), kind, [0.5, 0.5]);
            assert!(control.validate_shape().is_err());
            let error = control.validate_shape().unwrap_err();
            assert!(error.contains("not implemented"), "{error}");
        }
    }

    #[test]
    fn duplicate_triggers_and_ids_are_rejected() {
        let controls = vec![tap("a", 30), tap("b", 30)];
        assert!(validate_controls(&controls, &HashSet::new()).is_err());
        let dup_ids = vec![tap("a", 30), tap("a", 31)];
        assert!(validate_controls(&dup_ids, &HashSet::new()).is_err());
    }

    #[test]
    fn reserved_hotkeys_cannot_be_bound_to_controls() {
        assert!(tap("a", 59).validate_shape().is_err());
        assert!(tap("a", 60).validate_shape().is_err());
        assert!(tap("a", 1).validate_shape().is_err());
        assert!(tap("a", 61).validate_shape().is_ok(), "F3 stays bindable");
    }

    #[test]
    fn repeat_rate_cap_raises_the_effective_interval() {
        let mut control = tap("rapid", 30);
        control.kind = ControlType::RepeatTap;
        control.config.interval_ms = Some(20);
        control.config.max_rate_hz = Some(10.0);
        control.config.pulse_ms = Some(20);
        // effective interval is 100 ms at 10 Hz, so pulse=20 is accepted.
        assert!(control.validate_shape().is_ok());
        assert_eq!(control.config.effective_interval_ms(), 100);
        control.config.pulse_ms = Some(120);
        assert!(control.validate_shape().is_err());
    }
}
