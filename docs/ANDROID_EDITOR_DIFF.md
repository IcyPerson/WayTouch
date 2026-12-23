# Android Editor vs Desktop Controls Editor (2.4.0)

| Capability | Desktop Controls Editor | Android Editor |
|---|---|---|
| Tap | Full CRUD, bindings, activation, opacity, size | Full CRUD for Tap |
| D-Pad | Full CRUD, keys, radius, diagonal normalisation | Full CRUD for D-Pad |
| Aim / Camera | Region + all `mouse.look` tuning | Not editable (shown in passive overlay) |
| Repeated Tap | Full CRUD | Not editable (shown in overlay) |
| Swipe | Full CRUD | Not editable (shown in overlay) |
| Zoom | Full CRUD | Not editable (shown in overlay) |
| Macro / Multi-action | Full CRUD | Not editable (shown in overlay) |
| Control schemes | Create/switch/rename/delete | Scheme of the active profile only |
| Display calibration | `Sync display from Android` + manual | Uses live display size automatically |
| Undo/Redo | Backend snapshot history | Local undo/redo (Tap/D-Pad edits) |
| Live preview of gestures | Yes | No |
| Live game screen | Snapshot + non-blocking live preview | Canvas is the transparent overlay itself |

## Data flow and why this split is safe

* The revisioned layout channel (27184, schema-1 JSON `movement` + `buttons`)
  is unchanged and remains the Android editor's storage. It never carried the
  schema-2-only control types, so saving from Android cannot delete them:
  `TouchMapper::apply_layout` and the Python `apply_android_layout` update only
  D-Pad and Tap controls and preserve Repeated Tap, Swipe, Zoom, Macro and Aim
  controls (covered by Rust test
  `android_layout_preserves_v2_only_controls_and_rejects_trigger_conflicts`).
* Tap control ids are the wire button names; if Android adds a button named
  like the camera control id, the camera control yields with a new id.
* The passive overlay (`OVERLAY` channel) carries **display data for every
  implemented schema-2 control type**, so Android players see all controls with
  their keys/labels even though they can only edit Tap/D-Pad on-device.
* Full schema-2 editing on Android would require a new versioned control
  channel plus a new editor UI. That was evaluated and deliberately not
  introduced in 2.4.0 without device validation: it would duplicate the
  desktop editor while the layout channel's backward compatibility is a
  release requirement.
