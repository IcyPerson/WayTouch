#!/usr/bin/env bash
set -euo pipefail
# Install or upgrade the Android Editor APK belonging to the active release
# (or the local development build). The release manager compares versions,
# verifies the package after deployment and refuses to uninstall user data on
# signing-key conflicts. Use --defer to succeed with status=deferred when no
# ADB device is connected.
ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
HELPER="$ROOT/scripts/waytouch-python"
[[ -x "$HELPER" ]] || { echo "WayTouch runtime helper is missing: $HELPER" >&2; exit 1; }
exec "$HELPER" install-apk "$@"
