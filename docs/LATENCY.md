# End-to-end input latency methodology (2.4.0)

This document defines what WayTouch measures, how each stage is timed, which
clock domain it belongs to, and what is **not** covered without a real device.
Simulated scheduling benchmarks (`waytouch-host bench`) are **not** end-to-end
latency and are never presented as such.

## 1. Pipeline and timestamps

```text
kernel evdev event
  │ t0 = evdev event timestamp (CLOCK_REALTIME µs, attached by libevdev)
  ▼
Rust input reader threads → priority queue → control loop handler
  │ t1 = handler entry (unix_time_micros at the top of the handler closure)
  │      capture = t1 - t0   (event queued in reader/priority queue before handler)
  ▼
TouchMapper mapping (frame built, state advanced)
  │ t2 = enqueue into OutboundFrameQueue (unix_time_micros in Client::send)
  │      mapping = t2 - t1
  ▼
Outbound worker pops frame and writes WTCH v2 frame to the ADB-forwarded socket
  │ t3 = write start (unix_time_micros)
  │      queue = t3 - t2      (wait behind coalesced/bounded queue)
  ▼
Android service: read frame → validate → MotionEvent.obtain → InputManager.injectInputEvent
  → writeAck(WTOK + sequence)
  │ t4 = ACK received by host (unix_time_micros)
  │      transport = t4 - t3  (TCP + Android read/validate/inject + ACK)
  ▼
  total = t4 - t0
  evdev→ACK legacy metric = t4 - t0 (same as total; kept for backwards compatibility)
```

* Host stages (`capture`, `mapping`, `queue`, `transport`, `total`) all use
  `CLOCK_REALTIME` microseconds (`SystemTime::now()`), the same clock libevdev
  assigns to events, so subtraction is valid on the host.
* Android runs in its own clock domain (`SystemClock.uptimeMillis` for
  MotionEvent time). The host never subtracts Android timestamps; the only
  cross-device quantity is the **round trip write → ACK**, measured entirely
  with the host clock.
* **ACK semantics:** the Android service writes `WTOK` *after*
  `InputManager.injectInputEvent` returns. For DOWN/UP/POINTER_DOWN/UP it uses
  `INJECT_WAIT_FOR_RESULT` (InputDispatcher admitted the event); for MOVE it
  uses `INJECT_ASYNC`. The ACK therefore confirms dispatch into Android's input
  pipeline — **not** that the game rendered the frame or that the display
  scanned it out. Frame-to-photon latency is out of scope for this telemetry
  and would need an external high-speed camera or a game-side probe.
* `evdev` timestamps are reported by the kernel for the event; if a kernel
  configuration delivers `CLOCK_MONOTONIC` timestamps instead, `capture` would
  include an epoch offset. The host prints the system clock values only when
  debugging; the default Linux evdev clock is `CLOCK_REALTIME`.

## 2. Output format

Every 5 seconds the Rust host prints one `TOUCH_STATS` line (for example):

```text
TOUCH_STATS count=812 input_coalesced=12 input_dropped=0 tcp_coalesced=34 tcp_dropped=0
evdev_ack_p50_ms=6.10 evdev_ack_p95_ms=8.20 evdev_ack_p99_ms=9.30
stage_capture_p50_ms=1.00 stage_capture_p95_ms=1.20 stage_capture_p99_ms=1.30 stage_capture_max_ms=1.50
stage_mapping_p50_ms=0.20 ... stage_queue_p50_ms=0.05 ... stage_transport_p50_ms=4.85 ...
stage_total_p50_ms=6.10 stage_total_p95_ms=8.20 stage_total_p99_ms=9.30 stage_total_max_ms=9.50
```

(The real output is a single line; it is wrapped here for readability.) Each
stage reports p50, p95, p99 and max over the last window (up to 2048 samples).
The desktop `Diagnostics`/status bar shows the parsed stage summary
(`latencySummary`), and `scripts/latency-report.py <host.log>` produces a
per-scenario table/JSON. Mark scenarios in the log with lines such as
`# scenario: idle`, `# scenario: overlay_on`, `# scenario: keyboard_flood`.

Counters: `input_dropped` (input queue), `tcp_dropped` / `tcp_coalesced`
(outbound queue). `deadline_misses` belong to the scheduling benchmark
(`waytouch-host bench`), not to this network telemetry.

## 3. Required scenarios (to run on a real device)

These nine runs are scripted as manual steps in `scripts/validate-waydroid.sh`
and remain **Not Tested** in the sandbox where Waydroid/Free Fire were not
available:

1. Idle system (controller running, no input).
2. Normal gameplay (mouse look + a few keys, overlay on).
3. Keyboard flood (e.g. `python3 scripts/test-input-pipeline.py` or rapid key macro).
4. Mouse movement flood (continuous mouse motion).
5. Simultaneous keyboard + mouse.
6. Repeated Tap active.
7. Multi-touch (D-Pad + two action buttons).
8. Overlay enabled.
9. Overlay disabled.

For each, record: p50/p95/p99/max for every stage, dropped events, reconnection
time (gap between `CONTROL_SESSION_INTERRUPTED` and `Connected to Android WTCH
v2` lines in the host log), and deadline misses from `waytouch-host bench`.

## 4. What was measured in the sandbox (not physical latency)

* `waytouch-host bench 10000` — deterministic 1 ms logical clock scheduling
  benchmark (deadline misses, p50/p95/p99 scheduling error, pointer
  high-water mark, disconnect recovery). See the 2.4.0 development report.
* Unit test `stage_latency_tests` verifies the stage subtraction/percentile
  math; the loopback transport is covered by existing Client/Server tests.
* **No physical capture → MotionEvent numbers were measured in this
  environment.** They require the Waydroid device run described above.
