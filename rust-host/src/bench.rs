//! Built-in deterministic benchmarks for the input scheduling engine.
//!
//! `waytouch-host bench` drives `TouchMapper` with a synthetic 1 ms clock and
//! a continuous event flood, using the same deadline-based `TickScheduler` as
//! the real control loop. It reports deadline misses, timing-error
//! percentiles, pointer high-water marks and wall-clock throughput without
//! needing /dev/input or a running Waydroid instance.

use crate::input::{DeviceMessage, InputFrame, RawInputEvent, TickScheduler};
use crate::mapping::{Profile, TouchMapper};
use crate::protocol::Action;
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

const KEYBOARD_PATH: &str = "/dev/input/event2";
const MOUSE_PATH: &str = "/dev/input/event13";
const TICK_MS: u64 = 16;

struct Recorder {
    clock: Arc<Mutex<u64>>,
    events: Arc<Mutex<Vec<(u64, Action, usize)>>>,
}

impl Recorder {
    fn new() -> Self {
        Self {
            clock: Arc::new(Mutex::new(0)),
            events: Arc::new(Mutex::new(Vec::new())),
        }
    }

    fn at(&self, ms: u64) {
        *self.clock.lock().unwrap() = ms;
    }
}

fn make_sink(
    clock: Arc<Mutex<u64>>,
    events: Arc<Mutex<Vec<(u64, Action, usize)>>>,
) -> impl FnMut(Action, u8, Vec<crate::protocol::Pointer>) -> Result<(), String> {
    move |action, _index, pointers| {
        let ms = *clock.lock().unwrap();
        events.lock().unwrap().push((ms, action, pointers.len()));
        Ok(())
    }
}

fn base_profile(controls: serde_json::Value) -> Profile {
    let value = serde_json::json!({
        "schema_version": 2,
        "display": {"width": 1920, "height": 1080, "rotation": 0},
        "devices": {
            "keyboard": [KEYBOARD_PATH],
            "mouse": [MOUSE_PATH],
            "suppress": []
        },
        "movement": {
            "center": [0.17, 0.72],
            "radius": 0.12,
            "keys": {"up": 17, "left": 30, "down": 31, "right": 32}
        },
        "mouse": {"enabled": true, "look": {"enabled": false}},
        "buttons": [],
        "controls": controls
    });
    let mut profile: Profile = serde_json::from_value(value).unwrap();
    profile.ensure_controls().unwrap();
    profile.validate().unwrap();
    profile
}

fn key_frame(ms: u64, code: u16, value: i32) -> InputFrame {
    InputFrame {
        path: KEYBOARD_PATH.into(),
        device_name: "bench-keyboard".into(),
        timestamp_micros: u128::from(ms) * 1000,
        resynchronized: false,
        events: vec![RawInputEvent {
            event_type: 1,
            code,
            value,
        }],
    }
}

fn motion_frame(ms: u64) -> InputFrame {
    InputFrame {
        path: MOUSE_PATH.into(),
        device_name: "bench-mouse".into(),
        timestamp_micros: u128::from(ms) * 1000,
        resynchronized: false,
        events: vec![
            RawInputEvent {
                event_type: 2,
                code: 0,
                value: 4,
            },
            RawInputEvent {
                event_type: 2,
                code: 1,
                value: -3,
            },
        ],
    }
}

fn wheel_event() -> RawInputEvent {
    RawInputEvent {
        event_type: 2,
        code: 8,
        value: 1,
    }
}

fn percentile(sorted: &[f64], fraction: f64) -> f64 {
    if sorted.is_empty() {
        return 0.0;
    }
    let rank = (fraction * (sorted.len() - 1) as f64).round() as usize;
    sorted[rank.min(sorted.len() - 1)]
}

#[derive(Clone, Copy)]
enum Flood {
    Keyboard,
    MouseMotion,
    Simultaneous,
}

impl Flood {
    fn label(self) -> &'static str {
        match self {
            Flood::Keyboard => "keyboard",
            Flood::MouseMotion => "mouse_motion",
            Flood::Simultaneous => "simultaneous",
        }
    }
}

fn apply_flood(
    mapper: &mut TouchMapper,
    sink: &mut impl FnMut(Action, u8, Vec<crate::protocol::Pointer>) -> Result<(), String>,
    kind: Flood,
    ms: u64,
) {
    match kind {
        Flood::Keyboard => {
            let value = i32::from(ms.is_multiple_of(2));
            mapper
                .handle_frame(&key_frame(ms, 44, value), sink)
                .unwrap();
        }
        Flood::MouseMotion => {
            mapper.handle_frame(&motion_frame(ms), sink).unwrap();
        }
        Flood::Simultaneous => {
            let value = i32::from(ms.is_multiple_of(2));
            mapper
                .handle_frame(&key_frame(ms, 44, value), sink)
                .unwrap();
            mapper.handle_frame(&motion_frame(ms), sink).unwrap();
        }
    }
}

struct Run {
    recorder: Recorder,
    run_start: Instant,
    frames: u64,
    max_pointers: usize,
}

fn drive(
    mapper: &mut TouchMapper,
    flood: Flood,
    duration_ms: u64,
    setup: impl Fn(
        &mut TouchMapper,
        u64,
        &mut dyn FnMut(Action, u8, Vec<crate::protocol::Pointer>) -> Result<(), String>,
    ),
    mut observe: impl FnMut(&TouchMapper, u64),
) -> Run {
    let recorder = Recorder::new();
    let mut sink = make_sink(Arc::clone(&recorder.clock), Arc::clone(&recorder.events));
    let start = Instant::now();
    let start_instant = Instant::now();
    let mut ticks = TickScheduler::new(Duration::from_millis(TICK_MS), start_instant);
    let mut frames = 0u64;
    let mut max_pointers = 0usize;
    for ms in 0..=duration_ms {
        recorder.at(ms);
        setup(mapper, ms, &mut |action, index, pointers| {
            // Setup events are routed through the recorder inside callers via
            // a dedicated sink; this closure is replaced below.
            sink(action, index, pointers)
        });
        apply_flood(mapper, &mut sink, flood, ms);
        frames += 1;
        if ticks.poll(start_instant + Duration::from_millis(ms)) {
            mapper
                .handle_message(
                    DeviceMessage::Tick {
                        timestamp_micros: u128::from(ms) * 1000,
                    },
                    &mut sink,
                )
                .unwrap();
            frames += 1;
        }
        max_pointers = max_pointers.max(mapper.active_pointer_count());
        observe(mapper, ms);
    }
    Run {
        recorder,
        run_start: start,
        frames,
        max_pointers,
    }
}

struct Metrics {
    name: String,
    flood: &'static str,
    frames: u64,
    wall_ms: f64,
    frames_per_second: f64,
    scheduled_events: usize,
    deadline_misses: usize,
    max_abs_error_ms: f64,
    p50_ms: f64,
    p95_ms: f64,
    p99_ms: f64,
    max_pointers: usize,
    recovery_ms: Option<f64>,
    completed: bool,
}

fn metrics(
    name: &str,
    flood: Flood,
    run: &Run,
    scheduled: &[f64],
    actual: &[f64],
    recovery_ms: Option<f64>,
    completed: bool,
) -> Metrics {
    let mut errors = actual
        .iter()
        .zip(scheduled.iter())
        .map(|(actual, scheduled)| (actual - scheduled).abs())
        .collect::<Vec<_>>();
    errors.sort_by(|a, b| a.partial_cmp(b).unwrap());
    let deadline_misses = errors
        .iter()
        .filter(|error| **error > TICK_MS as f64)
        .count();
    let wall = run.run_start.elapsed().as_secs_f64() * 1000.0;
    Metrics {
        name: name.to_string(),
        flood: flood.label(),
        frames: run.frames,
        wall_ms: wall,
        frames_per_second: run.frames as f64 / (wall / 1000.0).max(1e-9),
        scheduled_events: scheduled.len(),
        deadline_misses,
        max_abs_error_ms: errors.last().copied().unwrap_or(0.0),
        p50_ms: percentile(&errors, 0.50),
        p95_ms: percentile(&errors, 0.95),
        p99_ms: percentile(&errors, 0.99),
        max_pointers: run.max_pointers,
        recovery_ms,
        completed,
    }
}

fn bench_repeat(flood: Flood, interval_ms: u64, duration_ms: u64) -> Metrics {
    let profile = base_profile(serde_json::json!([{
        "id": "auto",
        "type": "repeat_tap",
        "position": [0.5, 0.5],
        "binding": {"source": "key", "code": 33},
        "activation": "hold",
        "config": {"interval_ms": interval_ms, "max_rate_hz": 50.0, "pulse_ms": 30}
    }]));
    let mut mapper = TouchMapper::new(profile);
    let run = drive(
        &mut mapper,
        flood,
        duration_ms,
        |mapper, ms, sink| {
            if ms == 0 {
                mapper.handle_frame(&key_frame(0, 33, 1), sink).unwrap();
            }
            if ms == duration_ms {
                mapper
                    .handle_frame(&key_frame(duration_ms, 33, 0), sink)
                    .unwrap();
            }
        },
        |_, _| {},
    );
    // Pulse starts are pointer-down transitions while previously released.
    let events = run.recorder.events.lock().unwrap().clone();
    let mut pulse_starts = Vec::new();
    let mut held = false;
    for (ms, action, _) in &events {
        match action {
            Action::Down | Action::PointerDown => {
                if !held {
                    pulse_starts.push(*ms as f64);
                    held = true;
                }
            }
            Action::Up | Action::PointerUp => held = false,
            _ => {}
        }
    }
    let scheduled = (0..pulse_starts.len())
        .map(|index| (index as u64 * interval_ms) as f64)
        .collect::<Vec<_>>();
    let completed = mapper.active_pointer_count() == 0
        && pulse_starts.len() as u64 >= duration_ms / interval_ms - 2;
    metrics(
        &format!("repeat_tap_{}ms_under_{}_flood", interval_ms, flood.label()),
        flood,
        &run,
        &scheduled,
        &pulse_starts,
        None,
        completed,
    )
}

fn bench_gesture(
    name: &str,
    controls: serde_json::Value,
    trigger_ms: u64,
    trigger: impl Fn(
        &mut TouchMapper,
        u64,
        &mut dyn FnMut(Action, u8, Vec<crate::protocol::Pointer>) -> Result<(), String>,
    ),
    expected_end_ms: f64,
    duration_ms: u64,
) -> Metrics {
    let profile = base_profile(controls);
    let mut mapper = TouchMapper::new(profile);
    let mut finished = None::<u64>;
    let run = drive(
        &mut mapper,
        Flood::Simultaneous,
        duration_ms,
        |mapper, ms, sink| {
            if ms == trigger_ms {
                trigger(mapper, ms, sink);
            }
        },
        |mapper, ms| {
            if (ms as f64) >= expected_end_ms
                && finished.is_none()
                && mapper.active_pointer_count() == 0
            {
                finished = Some(ms);
            }
        },
    );
    let finished = finished.map(|value| value as f64);
    let scheduled = vec![expected_end_ms];
    let actual = vec![finished.unwrap_or(f64::NAN)];
    let completed = finished.is_some_and(|end| end <= expected_end_ms + 2.0 * TICK_MS as f64);
    metrics(
        name,
        Flood::Simultaneous,
        &run,
        &scheduled,
        &actual,
        None,
        completed,
    )
}

fn bench_disconnect(duration_ms: u64) -> Metrics {
    let profile = base_profile(serde_json::json!([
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
    let recorder = Recorder::new();
    let mut sink = make_sink(Arc::clone(&recorder.clock), Arc::clone(&recorder.events));
    let start = Instant::now();
    let mut ticks = TickScheduler::new(Duration::from_millis(TICK_MS), start);
    let disconnect_ms = 500u64;
    let mut recovery_ms = None;
    let mut frames = 0u64;
    let mut max_pointers = 0usize;
    for ms in 0..=duration_ms {
        recorder.at(ms);
        if ms == 0 {
            mapper
                .handle_frame(&key_frame(0, 33, 1), &mut sink)
                .unwrap();
            mapper
                .handle_frame(&key_frame(1, 42, 1), &mut sink)
                .unwrap();
            mapper
                .handle_raw_event(
                    std::path::Path::new(MOUSE_PATH),
                    crate::mapping::ButtonSource::Mouse,
                    &wheel_event(),
                    &mut sink,
                )
                .unwrap();
        }
        if ms == disconnect_ms {
            mapper
                .handle_message(
                    DeviceMessage::Removed {
                        path: KEYBOARD_PATH.into(),
                    },
                    &mut sink,
                )
                .unwrap();
            mapper
                .handle_message(
                    DeviceMessage::Removed {
                        path: MOUSE_PATH.into(),
                    },
                    &mut sink,
                )
                .unwrap();
            frames += 2;
            if mapper.active_pointer_count() == 0 {
                recovery_ms = Some(0.0);
            }
        }
        apply_flood(&mut mapper, &mut sink, Flood::Keyboard, ms);
        frames += 1;
        if ticks.poll(start + Duration::from_millis(ms)) {
            mapper
                .handle_message(
                    DeviceMessage::Tick {
                        timestamp_micros: u128::from(ms) * 1000,
                    },
                    &mut sink,
                )
                .unwrap();
            frames += 1;
        }
        max_pointers = max_pointers.max(mapper.active_pointer_count());
    }
    let run = Run {
        recorder,
        run_start: start,
        frames,
        max_pointers,
    };
    let completed = mapper.active_pointer_count() == 0 && recovery_ms.is_some();
    let scheduled = vec![f64::from(disconnect_ms as u32)];
    let actual = vec![match recovery_ms {
        Some(value) => f64::from(disconnect_ms as u32) + value,
        None => f64::NAN,
    }];
    metrics(
        "device_disconnect_during_timed_actions",
        Flood::Simultaneous,
        &run,
        &scheduled,
        &actual,
        recovery_ms,
        completed,
    )
}

fn print_table(results: &[Metrics]) {
    println!(
        "{:<46} {:>7} {:>10} {:>6} {:>6} {:>7} {:>7} {:>7} {:>5} {:>6}",
        "scenario",
        "frames",
        "frames/s",
        "sched",
        "miss",
        "p50 ms",
        "p95 ms",
        "p99 ms",
        "maxP",
        "ok"
    );
    for result in results {
        println!(
            "{:<46} {:>7} {:>10.0} {:>6} {:>6} {:>7.2} {:>7.2} {:>7.2} {:>5} {:>6}",
            result.name,
            result.frames,
            result.frames_per_second,
            result.scheduled_events,
            result.deadline_misses,
            result.p50_ms,
            result.p95_ms,
            result.p99_ms,
            result.max_pointers,
            if result.completed { "yes" } else { "NO" }
        );
    }
}

pub(crate) fn run(duration_ms: u64) -> Result<(), Box<dyn std::error::Error>> {
    let duration_ms = duration_ms.clamp(1_000, 60_000);
    let mut results = Vec::new();
    results.push(bench_repeat(Flood::Keyboard, 100, duration_ms));
    results.push(bench_repeat(Flood::MouseMotion, 100, duration_ms));
    results.push(bench_repeat(Flood::Simultaneous, 100, duration_ms));
    results.push(bench_repeat(Flood::Simultaneous, 50, duration_ms));

    results.push(bench_gesture(
        "swipe_200ms_under_simultaneous_flood",
        serde_json::json!([{
            "id": "flick",
            "type": "swipe",
            "position": [0.5, 0.5],
            "binding": {"source": "key", "code": 33},
            "activation": "pulse",
            "config": {"start": [0.2, 0.5], "end": [0.8, 0.5], "duration_ms": 200}
        }]),
        0,
        |mapper, _ms, sink| {
            mapper.handle_frame(&key_frame(0, 33, 1), sink).unwrap();
        },
        200.0,
        duration_ms.min(1_500),
    ));
    results.push(bench_gesture(
        "zoom_200ms_under_simultaneous_flood",
        serde_json::json!([{
            "id": "pinch",
            "type": "zoom",
            "position": [0.5, 0.5],
            "config": {"center": [0.5, 0.5], "half_gap": 0.05, "spread": 0.1,
                       "duration_ms": 200, "wheel": true}
        }]),
        100,
        |mapper, _ms, sink| {
            mapper
                .handle_raw_event(
                    std::path::Path::new(MOUSE_PATH),
                    crate::mapping::ButtonSource::Mouse,
                    &wheel_event(),
                    sink,
                )
                .unwrap();
        },
        300.0,
        duration_ms.min(1_500),
    ));
    results.push(bench_gesture(
        "macro_2x150ms_under_simultaneous_flood",
        serde_json::json!([{
            "id": "combo",
            "type": "macro",
            "position": [0.4, 0.8],
            "binding": {"source": "key", "code": 50},
            "config": {"steps": [
                {"position": [0.1, 0.1], "duration_ms": 150, "delay_ms": 20},
                {"position": [0.2, 0.2], "duration_ms": 150, "delay_ms": 20}
            ]}
        }]),
        0,
        |mapper, _ms, sink| {
            mapper.handle_frame(&key_frame(0, 50, 1), sink).unwrap();
        },
        340.0,
        duration_ms.min(1_500),
    ));
    results.push(bench_disconnect(duration_ms.min(2_000)));

    println!(
        "WayTouch input scheduling benchmark (logical 1 ms clock, {TICK_MS} ms tick deadline)"
    );
    print_table(&results);

    let json = results
        .iter()
        .map(|result| {
            format!(
                "{{\"name\":\"{}\",\"flood\":\"{}\",\"frames\":{},\"wall_ms\":{:.2},\"frames_per_second\":{:.0},\"scheduled_events\":{},\"deadline_misses\":{},\"max_abs_error_ms\":{:.2},\"p50_ms\":{:.2},\"p95_ms\":{:.2},\"p99_ms\":{:.2},\"max_pointers\":{},\"recovery_ms\":{},\"completed\":{}}}",
                result.name,
                result.flood,
                result.frames,
                result.wall_ms,
                result.frames_per_second,
                result.scheduled_events,
                result.deadline_misses,
                result.max_abs_error_ms,
                result.p50_ms,
                result.p95_ms,
                result.p99_ms,
                result.max_pointers,
                result
                    .recovery_ms
                    .map(|value| format!("{value:.2}"))
                    .unwrap_or_else(|| "null".into()),
                result.completed
            )
        })
        .collect::<Vec<_>>()
        .join(",");
    println!("BENCH_JSON [{}]", json);
    Ok(())
}
