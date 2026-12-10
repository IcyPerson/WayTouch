#!/usr/bin/env bash
set -euo pipefail

# One-command WayTouch input permission setup.
#
# Installs the WayTouch udev rule (packaging/udev/99-waytouch-input.rules, or
# an embedded copy when the repository is not available, e.g. AppImage users)
# and adds the invoking user to the 'input' group. Both steps need root; the
# script elevates through pkexec when available and falls back to sudo.
#
# After running it, LOG OUT AND BACK IN so the new group membership applies.
# Run scripts/doctor.sh --runtime to verify.

ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
RULE_NAME="99-waytouch-input.rules"
SYSTEM_RULE="/etc/udev/rules.d/$RULE_NAME"
EMBEDDED_RULE='KERNEL=="uinput", MODE="0660", GROUP="input", OPTIONS+="static_node=uinput"'
REPO_RULE="$ROOT/packaging/udev/$RULE_NAME"

[[ "$(uname -s)" == "Linux" ]] || { echo "This setup is Linux only." >&2; exit 1; }

if [[ "$(id -u)" != "0" ]]; then
  echo "Root rights are required; authorizing..."
  if command -v pkexec >/dev/null 2>&1; then
    exec pkexec bash "$0" "$@"
  elif command -v sudo >/dev/null 2>&1; then
    exec sudo bash "$0" "$@"
  else
    echo "Neither pkexec nor sudo is available. Run this script as root:" >&2
    echo "  $0" >&2
    exit 1
  fi
fi

invoking_user() {
  if [[ -n "${SUDO_USER:-}" ]]; then
    printf '%s' "$SUDO_USER"
  elif [[ -n "${PKEXEC_UID:-}" ]] && getent passwd "$PKEXEC_UID" >/dev/null 2>&1; then
    getent passwd "$PKEXEC_UID" | cut -d: -f1
  else
    id -un
  fi
}

echo "[1/3] Installing the WayTouch udev rule as $SYSTEM_RULE"
if [[ -f "$REPO_RULE" ]]; then
  install -m 0644 "$REPO_RULE" "$SYSTEM_RULE"
else
  # Standalone use (AppImage or a copied script): install the embedded rule.
  printf '%s\n' "$EMBEDDED_RULE" > "$SYSTEM_RULE"
  chmod 0644 "$SYSTEM_RULE"
fi

echo "[2/3] Reloading udev rules"
udevadm control --reload-rules 2>/dev/null || true
udevadm trigger --name-match=uinput 2>/dev/null || udevadm trigger 2>/dev/null || true

TARGET_USER="$(invoking_user)"
echo "[3/3] Adding user '$TARGET_USER' to the 'input' group"
if id -nG "$TARGET_USER" | tr ' ' '\n' | grep -qx input; then
  echo "  '$TARGET_USER' is already a member of the input group."
else
  usermod -aG input "$TARGET_USER"
fi

cat <<'NEXT'

Input permissions configured.

IMPORTANT: log out and back in (or reboot) so the new input group membership
takes effect. WayTouch reads /dev/input/* and opens /dev/uinput for its
virtual mouse; both require the group.

Verify afterwards with:
  scripts/doctor.sh --runtime
NEXT
