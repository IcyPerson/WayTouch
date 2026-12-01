# Changelog

All notable user-facing and reliability changes will be recorded here.

## Unreleased

### Android experience
- Reworked the Android launcher into a dark, responsive dashboard with consistent status surfaces and localized dashboard text.
- Added authenticated health visibility for layout, cursor and mouse endpoints without probing the exclusive touch stream.
- Added explicit notification-settings recovery and disabled service startup when persistent notifications are unavailable.
- Added a user-triggered diagnostic report. It deliberately omits the IPC token and game-control profile contents.
- Removed the hard-coded Android version fallback; the dashboard now reports the installed package version or Unknown.

### Input reliability
- Cache Android input-device ids between bounded refreshes instead of scanning device ids for every injected pointer event.
- Clear reused horizontal and vertical scroll axes on non-scroll mouse events.
- Reuse the mouse ACK magic bytes rather than allocating a new array for every frame.
- Send an acknowledged mouse position-query heartbeat while idle so stale controller sockets can be detected and released.
- Clamp non-finite and out-of-range mouse axes at the host wire-encoding boundary.

### Build and verification
- Include the generated Android resource symbol class in the editor DEX set.
- Extend Android regression checks for onboarding, diagnostic redaction, adaptive UI and transport heartbeat contracts.

### Compatibility
- No changes to the WTCH touch-frame, WTM3 mouse-frame, layout JSON or IPC authentication wire formats.
