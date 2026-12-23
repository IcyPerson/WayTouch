# Stage 1 — Audit of WayTouch 2.2.0 (baseline for 2.3.0)

Date: 2026-12-23. Baseline: the 2.2.0 tree delivered in the previous milestone
(commit `23b06d1` + the 2.2.0 changes). All baseline checks were green before
changes: 133 Rust tests, `scripts/build.sh`, QML/i18n/profile-model tests,
DEX + APK build, AppImage smoke test.

## Findings (confirmed by reading code and, where possible, by a test)

1. **Tick starvation under continuous input (confirmed, P0).**
   `input::run_selected` only created `DeviceMessage::Tick` in the
   `RecvTimeoutError::Timeout` branch. While keyboard/mouse frames keep
   arriving (`Ok(WorkerMessage::Frame)`), the loop never times out, so
   Repeated Tap, Swipe, Zoom, Macro and pulse taps stall until input pauses.
   Fixed in 2.3.0 with `TickScheduler`; the new flood tests fail on the old
   logic (no ticks within 10 s of 1 ms frames) and pass after the change.

2. **Repeated-tap interval drift (confirmed, P0).**
   The 2.2.0 repeater scheduled `next_pulse = now + interval` from the late
   tick time, so ±16 ms tick jitter accumulated (a 100 ms repeat ran at
   ~112 ms). 2.3.0 schedules from the planned grid and only resyncs after a
   whole missed interval.

3. **No in-game overlay (confirmed, P0).**
   `game_controls.show_overlay`/`overlay_opacity` only affected editor hints;
   nothing was drawn over the game on Android. 2.3.0 adds the authenticated
   `OVERLAY` channel command and a `ControlOverlayView` window in
   `EditorService`.

4. **Snapshot-only screen capture (confirmed, P1).**
   `captureAndroidScreen` ran a blocking `subprocess.run` once. 2.3.0 adds a
   non-blocking live preview (`QProcess`, 1.2 s cadence, stale-frame drop,
   watchdog) that stops when the editor closes.

5. **Design-system gaps (confirmed, P1).**
   2.2.0 had tokens and basic button states but no toast notifications,
   confirmation dialogs, tooltips, icon system or explicit focus rings.
   Added in 2.3.0 (`Theme.icons`, `Toast`, `ConfirmDialog`, `ActionButton`
   tooltip/focus).

6. **No game detection / profile automation (confirmed, P1).**
   Profiles had no package association and nothing observed Waydroid's
   foreground app. 2.3.0 adds `game_package`, dumpsys parsing and safe
   auto-switching.

7. **Android editor only edits Tap + D-Pad (known limitation, P1).**
   Unchanged in 2.3.0: evolving `LayoutConfigServer.normalize` to accept
   schema 2 controls would invalidate the existing editor model and wire
   contract; the new overlay channel presents all implemented control types
   read-only instead, and desktop editing remains authoritative for the
   other types. Documented.

8. **Reserved control types (P2).** Free Look, MOBA D-Pad, MOBA Skill Pad,
   Tilt and Gamepad mapping still have schema definitions without engine
   implementations and are explicitly labelled "not implemented" in
   validation/UI. Not claimed as done in 2.3.0.

## Compatibility constraints verified

* WTCH v2 frame layout, WTM3 line format, IPC `AUTH` handshake and layout JSON
  (`movement` + `buttons`) are untouched by 2.3.0.
* Profile schema stays at version 2; `game_package` is an optional,
  unknown-field-tolerant addition.
* `rust-host/src/mouse.rs` (MouseLookEngine) was not modified.
