#!/usr/bin/env bash
set -euo pipefail

REPOSITORY="IcyPerson/WayTouch"
ASSET_BASE="https://github.com/$REPOSITORY/releases/latest/download"
BUNDLE_NAME="waytouch-linux-x86_64.tar.gz"

for tool in curl tar sha256sum awk; do
  command -v "$tool" >/dev/null 2>&1 || {
    echo "Required command not found: $tool" >&2
    exit 1
  }
done

[[ "$(uname -s)" == "Linux" && "$(uname -m)" == "x86_64" ]] || {
  echo "The current public release installer supports Linux x86_64 only." >&2
  exit 1
}

TEMP_DIR="$(mktemp -d)"
cleanup() {
  rm -rf -- "$TEMP_DIR"
}
trap cleanup EXIT

echo "Downloading the latest WayTouch release..."
curl --fail --location --retry 3 --silent --show-error \
  "$ASSET_BASE/$BUNDLE_NAME" --output "$TEMP_DIR/$BUNDLE_NAME"
curl --fail --location --retry 3 --silent --show-error \
  "$ASSET_BASE/SHA256SUMS" --output "$TEMP_DIR/SHA256SUMS"

expected="$(awk -v name="$BUNDLE_NAME" '$2 == name { print $1; exit }' "$TEMP_DIR/SHA256SUMS")"
[[ "$expected" =~ ^[[:xdigit:]]{64}$ ]] || {
  echo "No valid SHA-256 entry for $BUNDLE_NAME was found in the release." >&2
  exit 1
}
printf '%s  %s\n' "$expected" "$TEMP_DIR/$BUNDLE_NAME" | sha256sum --check -

tar -xzf "$TEMP_DIR/$BUNDLE_NAME" -C "$TEMP_DIR"
[[ -x "$TEMP_DIR/waytouch/scripts/install-release.sh" ]] || {
  echo "The downloaded release archive does not contain its installer." >&2
  exit 1
}
exec "$TEMP_DIR/waytouch/scripts/install-release.sh" "$@"
