#!/usr/bin/env bash
set -Eeuo pipefail

# Per-user installer/updater for the official WayTouch Linux x86_64 AppImage.
REPOSITORY="${WAYTOUCH_REPOSITORY:-IcyPerson/WayTouch}"
APPIMAGE_NAME='WayTouch-x86_64.AppImage'
ICON_NAME='waytouch.svg'
INSTALLER_NAME='waytouch-installer.sh'
APP_DIR="${XDG_DATA_HOME:-${HOME:?HOME is not set}/.local/share}/waytouch"
BIN_DIR="${WAYTOUCH_BIN_DIR:-${HOME:?HOME is not set}/.local/bin}"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
APPLICATIONS_DIR="$DATA_HOME/applications"
CONFIG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/waytouch"
STATE_DIR="${XDG_STATE_HOME:-$HOME/.local/state}/waytouch"
COMMAND=install VERSION='' LOCAL_APPIMAGE='' LOCAL_CHECKSUMS='' LOCAL_ICON='' LOCAL_INSTALLER=''
WITH_DEPS=0 NO_DESKTOP=0 LAUNCH=0 PURGE_DATA=0 WORK_DIR=''

fail() { printf 'WayTouch installer: ERROR: %s\n' "$*" >&2; exit 1; }
note() { printf 'WayTouch installer: %s\n' "$*"; }
log() { printf '\n==> %s\n' "$*"; }
cleanup() { [[ -z "$WORK_DIR" || ! -d "$WORK_DIR" ]] || rm -rf -- "$WORK_DIR"; }
trap cleanup EXIT INT TERM

usage() {
  cat <<'HELP'
WayTouch Linux x86_64 AppImage installer

Usage: waytouch-installer.sh [install|update|uninstall|status|check] [options]

Commands:
  install       Download and install the latest stable release (default)
  update        Update to latest; keeps user profiles and state
  uninstall     Remove app and desktop integration; keeps data by default
  status        Show installed version and paths
  check         Check adb, Python, OpenSSL, Waydroid and AppImage/FUSE status

Options:
  --version X.Y.Z       Install a specific stable release
  --prefix DIR          App directory (default: ~/.local/share/waytouch)
  --appimage FILE       Local AppImage (maintainer/CI mode)
  --checksums FILE      Matching SHA256SUMS (required with local files)
  --icon FILE           Local SVG icon (required with local files)
  --installer FILE      Local installer script (required with local files)
  --with-deps           Install adb, Python and OpenSSL via detected package manager
  --no-desktop          Skip application-menu entry
  --launch              Launch after install
  --purge-data          With uninstall, also delete profiles and app state
  -h, --help            Show help

Quick install:
  curl -fsSL https://github.com/IcyPerson/WayTouch/releases/latest/download/waytouch-installer.sh | bash

Update / remove:
  waytouch-update
  waytouch-uninstall

Waydroid itself is not installed automatically; its setup is distribution/kernel-specific.
HELP
}

while (($#)); do
  case "$1" in
    install|update|uninstall|status|check) COMMAND=$1; shift ;;
    --version) (($# >= 2)) || fail '--version needs X.Y.Z'; VERSION=${2#v}; shift 2 ;;
    --prefix) (($# >= 2)) || fail '--prefix needs a directory'; APP_DIR=$2; shift 2 ;;
    --appimage) (($# >= 2)) || fail '--appimage needs a file'; LOCAL_APPIMAGE=$2; shift 2 ;;
    --checksums) (($# >= 2)) || fail '--checksums needs a file'; LOCAL_CHECKSUMS=$2; shift 2 ;;
    --icon) (($# >= 2)) || fail '--icon needs a file'; LOCAL_ICON=$2; shift 2 ;;
    --installer) (($# >= 2)) || fail '--installer needs a file'; LOCAL_INSTALLER=$2; shift 2 ;;
    --with-deps) WITH_DEPS=1; shift ;;
    --no-desktop) NO_DESKTOP=1; shift ;;
    --launch) LAUNCH=1; shift ;;
    --purge-data) PURGE_DATA=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) fail "unknown argument: $1" ;;
  esac
done

# Normalize custom paths so generated launchers and wrappers work from any
# current working directory, including prefixes that contain spaces.
[[ "$APP_DIR" == /* ]] || APP_DIR="$PWD/$APP_DIR"
[[ "$BIN_DIR" == /* ]] || BIN_DIR="$PWD/$BIN_DIR"

shell_quote() { local q=$1; q=${q//\'/\'\\\'\'}; printf "'%s'" "$q"; }
desktop_quote() { local q=$1; q=${q//\\/\\\\}; q=${q//\"/\\\"}; printf '"%s"' "$q"; }

runtime_check() {
  local missing=0 tool
  printf 'WayTouch runtime dependency check\n'
  for tool in adb python3 openssl; do
    if command -v "$tool" >/dev/null 2>&1; then printf '  [OK]   %s\n' "$tool"; else printf '  [MISS] %s\n' "$tool"; missing=1; fi
  done
  if command -v waydroid >/dev/null 2>&1; then printf '  [OK]   waydroid\n'; else printf '  [WARN] Waydroid is not installed.\n'; fi
  if [[ -e /dev/fuse ]]; then printf '  [OK]   /dev/fuse\n'; else printf '  [WARN] No /dev/fuse; launcher will use extract-and-run mode.\n'; fi
  (( missing == 0 )) || { printf 'Install helpers with: waytouch-installer.sh install --with-deps\n' >&2; return 1; }
  printf 'Runtime helpers are present. Waydroid must be installed and initialized separately.\n'
}

installed_version() {
  if [[ -s "$APP_DIR/.installed-version" ]]; then IFS= read -r REPLY < "$APP_DIR/.installed-version" || true; printf '%s' "$REPLY"
  elif [[ -x "$APP_DIR/$APPIMAGE_NAME" ]]; then printf 'unknown (legacy install)'
  else printf 'not installed'; fi
}

case "$COMMAND" in
  status)
    printf 'Version:   %s\nAppImage:  %s\nLauncher:  %s\nDesktop:   %s\n' \
      "$(installed_version)" "$APP_DIR/$APPIMAGE_NAME" "$BIN_DIR/waytouch" "$APPLICATIONS_DIR/waytouch.desktop"
    [[ -x "$APP_DIR/$APPIMAGE_NAME" ]] && printf 'State:     installed\n' || printf 'State:     not installed\n'
    exit 0 ;;
  check) runtime_check; exit $? ;;
  uninstall)
    launcher="$BIN_DIR/waytouch"
    if [[ -L "$launcher" && "$(readlink -- "$launcher")" == "$APP_DIR/$APPIMAGE_NAME" ]]; then
      rm -f -- "$launcher"
    elif [[ -f "$launcher" ]] && grep -Fq "# WAYTOUCH_MANAGED_LAUNCHER: $APP_DIR/$APPIMAGE_NAME" "$launcher"; then
      rm -f -- "$launcher"
    fi
    for tool in waytouch-update waytouch-uninstall; do
      path="$BIN_DIR/$tool"
      if [[ -f "$path" ]] && grep -q '^# WAYTOUCH_MANAGED_WRAPPER$' "$path" && grep -Fq "$APP_DIR/$INSTALLER_NAME" "$path"; then rm -f -- "$path"; fi
    done
    desktop="$APPLICATIONS_DIR/waytouch.desktop"
    if [[ -f "$desktop" ]] && grep -q '^X-WayTouch-Managed=true$' "$desktop" && grep -Fq "Icon=$APP_DIR/$ICON_NAME" "$desktop"; then
      rm -f -- "$desktop"
      if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true; fi
    fi
    rmdir -- "$APP_DIR" 2>/dev/null || true
    if (( PURGE_DATA )); then rm -rf -- "$CONFIG_DIR" "$STATE_DIR"; note 'Profiles and application state were removed.'
    else note 'Profiles and application state were preserved.'; fi
    note 'WayTouch application and managed integration removed.'
    exit 0 ;;
esac

[[ "$(uname -s)" == Linux ]] || fail 'Linux is required.'
[[ "$(uname -m)" == x86_64 ]] || fail 'This release targets Linux x86_64.'
for tool in curl sha256sum od tr awk sed grep bash mktemp; do command -v "$tool" >/dev/null 2>&1 || fail "required command missing: $tool"; done

if (( WITH_DEPS )); then
  command -v sudo >/dev/null 2>&1 || fail '--with-deps requires sudo.'
  if command -v pacman >/dev/null 2>&1; then sudo pacman -S --needed android-tools openssl python
  elif command -v apt-get >/dev/null 2>&1; then sudo apt-get update && sudo apt-get install -y adb openssl python3
  elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y android-tools openssl python3
  elif command -v zypper >/dev/null 2>&1; then sudo zypper --non-interactive install android-tools openssl python3
  else fail 'Unsupported package manager; install adb, openssl and python3 manually.'; fi
fi

if [[ -n "$VERSION" ]]; then
  [[ "$VERSION" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail "invalid version: $VERSION"
  RELEASE_BASE="https://github.com/$REPOSITORY/releases/download/v$VERSION"; RELEASE_LABEL="v$VERSION"
else RELEASE_BASE="https://github.com/$REPOSITORY/releases/latest/download"; RELEASE_LABEL=latest; fi

mkdir -p -- "$APP_DIR" "$BIN_DIR"
[[ -w "$APP_DIR" && -w "$BIN_DIR" ]] || fail 'install directories are not writable.'
WORK_DIR="$(mktemp -d "$APP_DIR/.install.XXXXXXXX")" || fail 'cannot create staging directory.'
fetch_asset() { curl --fail --location --retry 3 --retry-delay 1 --silent --show-error "$RELEASE_BASE/$1" --output "$2" || fail "download failed: $1"; [[ -s "$2" ]] || fail "empty release asset: $1"; }

log "Downloading WayTouch ($RELEASE_LABEL)"
if [[ -n "$LOCAL_APPIMAGE$LOCAL_CHECKSUMS$LOCAL_ICON$LOCAL_INSTALLER" ]]; then
  [[ -n "$LOCAL_APPIMAGE" && -n "$LOCAL_CHECKSUMS" && -n "$LOCAL_ICON" && -n "$LOCAL_INSTALLER" ]] || fail 'local mode requires --appimage, --checksums, --icon and --installer.'
  for source in "$LOCAL_APPIMAGE" "$LOCAL_CHECKSUMS" "$LOCAL_ICON" "$LOCAL_INSTALLER"; do [[ -r "$source" && -f "$source" ]] || fail "cannot read local input: $source"; done
  cp -- "$LOCAL_APPIMAGE" "$WORK_DIR/$APPIMAGE_NAME"; cp -- "$LOCAL_CHECKSUMS" "$WORK_DIR/SHA256SUMS"
  cp -- "$LOCAL_ICON" "$WORK_DIR/$ICON_NAME"; cp -- "$LOCAL_INSTALLER" "$WORK_DIR/$INSTALLER_NAME"
else
  fetch_asset "$APPIMAGE_NAME" "$WORK_DIR/$APPIMAGE_NAME"
  fetch_asset SHA256SUMS "$WORK_DIR/SHA256SUMS"
  fetch_asset "$ICON_NAME" "$WORK_DIR/$ICON_NAME"
  fetch_asset "$INSTALLER_NAME" "$WORK_DIR/$INSTALLER_NAME"
fi

verify_asset() {
  local name=$1 digest
  digest="$(awk -v wanted="$name" '$2 == wanted || $2 == "*" wanted { n++; value=$1 } END { if (n == 1) print value; else exit 1 }' "$WORK_DIR/SHA256SUMS")" || fail "missing/duplicate SHA256SUMS entry for $name"
  [[ "$digest" =~ ^[[:xdigit:]]{64}$ ]] || fail "invalid checksum for $name"
  printf '%s  %s\n' "$digest" "$WORK_DIR/$name" | sha256sum --check --status || fail "checksum mismatch: $name"
  note "SHA-256 verified: $name"
}
verify_asset "$APPIMAGE_NAME"; verify_asset "$ICON_NAME"; verify_asset "$INSTALLER_NAME"
MAGIC="$(od -An -N4 -tx1 "$WORK_DIR/$APPIMAGE_NAME" | tr -d ' \n')"
MACHINE="$(od -An -j18 -N2 -tx1 "$WORK_DIR/$APPIMAGE_NAME" | tr -d ' \n')"
[[ "$MAGIC" == 7f454c46 && "$MACHINE" == 3e00 ]] || fail 'asset is not a Linux x86_64 ELF/AppImage executable.'
grep -q '<svg\|<\?xml' "$WORK_DIR/$ICON_NAME" || fail 'icon is not an SVG file.'
bash -n "$WORK_DIR/$INSTALLER_NAME" || fail 'installer asset failed bash -n.'

if [[ "$RELEASE_LABEL" == latest ]]; then
  if curl --fail --location --silent "https://api.github.com/repos/$REPOSITORY/releases/latest" --output "$WORK_DIR/release.json" 2>/dev/null; then
    tag="$(sed -n 's/^[[:space:]]*"tag_name":[[:space:]]*"\([^"]*\)".*/\1/p' "$WORK_DIR/release.json" | head -n 1)"
    [[ -z "$tag" ]] || RELEASE_LABEL="$tag"
  fi
fi

# Refuse conflicts before replacing any installed payload.
launcher="$BIN_DIR/waytouch"
if [[ -e "$launcher" && ! -L "$launcher" ]] && ! grep -Fq "# WAYTOUCH_MANAGED_LAUNCHER: $APP_DIR/$APPIMAGE_NAME" "$launcher" 2>/dev/null; then
  fail "refusing to overwrite an existing launcher file: $launcher"
fi
if [[ -L "$launcher" && "$(readlink -- "$launcher")" != "$APP_DIR/$APPIMAGE_NAME" ]]; then
  fail "launcher belongs to another installation: $launcher"
fi
for tool in waytouch-update waytouch-uninstall; do
  path="$BIN_DIR/$tool"
  if [[ -e "$path" ]] && { ! grep -q '^# WAYTOUCH_MANAGED_WRAPPER$' "$path" 2>/dev/null || ! grep -Fq "$APP_DIR/$INSTALLER_NAME" "$path"; }; then
    fail "refusing to overwrite an existing command: $path"
  fi
done
if (( ! NO_DESKTOP )); then
  desktop="$APPLICATIONS_DIR/waytouch.desktop"
  if [[ -e "$desktop" ]] && { ! grep -q '^X-WayTouch-Managed=true$' "$desktop" 2>/dev/null || ! grep -Fq "Icon=$APP_DIR/$ICON_NAME" "$desktop"; }; then
    fail "desktop entry already exists and is not owned by this installation: $desktop (use --no-desktop or remove the old entry)"
  fi
fi

chmod 0755 "$WORK_DIR/$APPIMAGE_NAME"
chmod 0644 "$WORK_DIR/$ICON_NAME" "$WORK_DIR/$INSTALLER_NAME"
printf '%s\n' "$RELEASE_LABEL" > "$WORK_DIR/.installed-version"
chmod 0644 "$WORK_DIR/.installed-version"
# Stage all remote files first; publish the executable last so a failed download
# or integrity check can never replace a working installation.
mv -f -- "$WORK_DIR/$ICON_NAME" "$APP_DIR/$ICON_NAME"
mv -f -- "$WORK_DIR/$INSTALLER_NAME" "$APP_DIR/$INSTALLER_NAME"
mv -f -- "$WORK_DIR/.installed-version" "$APP_DIR/.installed-version"
mv -f -- "$WORK_DIR/$APPIMAGE_NAME" "$APP_DIR/$APPIMAGE_NAME"

# The launcher transparently falls back to AppImage's extraction mode on hosts
# without FUSE, so installation does not require /dev/fuse.
launcher_tmp="$BIN_DIR/.waytouch.tmp.$$"
appimage_q="$(printf '%q' "$APP_DIR/$APPIMAGE_NAME")"
cat > "$launcher_tmp" <<LAUNCHER
#!/usr/bin/env bash
# WAYTOUCH_MANAGED_LAUNCHER: $APP_DIR/$APPIMAGE_NAME
APPIMAGE=$appimage_q
if [[ -e /dev/fuse ]] && { command -v fusermount3 >/dev/null 2>&1 || command -v fusermount >/dev/null 2>&1; }; then
  exec "\$APPIMAGE" "\$@"
fi
exec env APPIMAGE_EXTRACT_AND_RUN=1 "\$APPIMAGE" "\$@"
LAUNCHER
chmod 0755 "$launcher_tmp"
if [[ -L "$launcher" ]]; then rm -f -- "$launcher"; fi
mv -f -- "$launcher_tmp" "$launcher"

write_wrapper() {
  local name=$1 action=$2 path="$BIN_DIR/$1" temporary="$BIN_DIR/.$1.tmp.$$"
  local installer_q prefix_q
  installer_q="$(shell_quote "$APP_DIR/$INSTALLER_NAME")"
  prefix_q="$(shell_quote "$APP_DIR")"
  cat > "$temporary" <<WRAPPER
#!/usr/bin/env bash
# WAYTOUCH_MANAGED_WRAPPER
exec bash $installer_q $action --prefix $prefix_q "\$@"
WRAPPER
  chmod 0755 "$temporary"
  mv -f -- "$temporary" "$path"
}
write_wrapper waytouch-update update
write_wrapper waytouch-uninstall uninstall

if (( ! NO_DESKTOP )); then
  mkdir -p -- "$APPLICATIONS_DIR"
  desktop="$APPLICATIONS_DIR/waytouch.desktop"
  desktop_tmp="$APPLICATIONS_DIR/.waytouch.desktop.tmp.$$"
  cat > "$desktop_tmp" <<DESKTOP
[Desktop Entry]
Type=Application
Name=WayTouch
GenericName=Waydroid Input Controller
Comment=Configure keyboard, touch and mouse controls for Waydroid
Exec=$(desktop_quote "$launcher") %U
Icon=$APP_DIR/$ICON_NAME
Terminal=false
StartupNotify=true
Categories=Utility;Game;
Keywords=Waydroid;Mouse;Controller;Input;Touch;
X-WayTouch-Managed=true
DESKTOP
  chmod 0644 "$desktop_tmp"
  mv -f -- "$desktop_tmp" "$desktop"
  if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true; fi
fi

note "Installed $RELEASE_LABEL | $APP_DIR"
note "Launcher: $launcher"
(( NO_DESKTOP )) || note "Desktop entry: $APPLICATIONS_DIR/waytouch.desktop"
note 'Existing profiles and state were preserved.'
if (( LAUNCH )); then log 'Launching WayTouch'; "$launcher" >/dev/null 2>&1 & fi
if ! command -v adb >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1 || ! command -v openssl >/dev/null 2>&1; then
  note 'The GUI is installed. For Android control, run: bash '"$APP_DIR/$INSTALLER_NAME"' check'
fi
 "$desktop" && grep -Fq "Icon=$APP_DIR/$ICON_NAME" "$desktop"; then
      rm -f -- "$desktop"
      if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true; fi
    fi
    rm -f -- "$APP_DIR/$APPIMAGE_NAME" "$APP_DIR/$ICON_NAME" "$APP_DIR/$INSTALLER_NAME" "$APP_DIR/.installed-version"
    rmdir -- "$APP_DIR" 2>/dev/null || true
    if (( PURGE_DATA )); then rm -rf -- "$CONFIG_DIR" "$STATE_DIR"; note 'Profiles and application state were removed.'
    else note 'Profiles and application state were preserved.'; fi
    note 'WayTouch application and managed integration removed.'
    exit 0 ;;
esac

[[ "$(uname -s)" == Linux ]] || fail 'Linux is required.'
[[ "$(uname -m)" == x86_64 ]] || fail 'This release targets Linux x86_64.'
for tool in curl sha256sum od tr awk sed grep bash mktemp; do command -v "$tool" >/dev/null 2>&1 || fail "required command missing: $tool"; done

if (( WITH_DEPS )); then
  command -v sudo >/dev/null 2>&1 || fail '--with-deps requires sudo.'
  if command -v pacman >/dev/null 2>&1; then sudo pacman -S --needed android-tools openssl python
  elif command -v apt-get >/dev/null 2>&1; then sudo apt-get update && sudo apt-get install -y adb openssl python3
  elif command -v dnf >/dev/null 2>&1; then sudo dnf install -y android-tools openssl python3
  elif command -v zypper >/dev/null 2>&1; then sudo zypper --non-interactive install android-tools openssl python3
  else fail 'Unsupported package manager; install adb, openssl and python3 manually.'; fi
fi

if [[ -n "$VERSION" ]]; then
  [[ "$VERSION" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || fail "invalid version: $VERSION"
  RELEASE_BASE="https://github.com/$REPOSITORY/releases/download/v$VERSION"; RELEASE_LABEL="v$VERSION"
else RELEASE_BASE="https://github.com/$REPOSITORY/releases/latest/download"; RELEASE_LABEL=latest; fi

mkdir -p -- "$APP_DIR" "$BIN_DIR"
[[ -w "$APP_DIR" && -w "$BIN_DIR" ]] || fail 'install directories are not writable.'
WORK_DIR="$(mktemp -d "$APP_DIR/.install.XXXXXXXX")" || fail 'cannot create staging directory.'
fetch_asset() { curl --fail --location --retry 3 --retry-delay 1 --silent --show-error "$RELEASE_BASE/$1" --output "$2" || fail "download failed: $1"; [[ -s "$2" ]] || fail "empty release asset: $1"; }

log "Downloading WayTouch ($RELEASE_LABEL)"
if [[ -n "$LOCAL_APPIMAGE$LOCAL_CHECKSUMS$LOCAL_ICON$LOCAL_INSTALLER" ]]; then
  [[ -n "$LOCAL_APPIMAGE" && -n "$LOCAL_CHECKSUMS" && -n "$LOCAL_ICON" && -n "$LOCAL_INSTALLER" ]] || fail 'local mode requires --appimage, --checksums, --icon and --installer.'
  for source in "$LOCAL_APPIMAGE" "$LOCAL_CHECKSUMS" "$LOCAL_ICON" "$LOCAL_INSTALLER"; do [[ -r "$source" && -f "$source" ]] || fail "cannot read local input: $source"; done
  cp -- "$LOCAL_APPIMAGE" "$WORK_DIR/$APPIMAGE_NAME"; cp -- "$LOCAL_CHECKSUMS" "$WORK_DIR/SHA256SUMS"
  cp -- "$LOCAL_ICON" "$WORK_DIR/$ICON_NAME"; cp -- "$LOCAL_INSTALLER" "$WORK_DIR/$INSTALLER_NAME"
else
  fetch_asset "$APPIMAGE_NAME" "$WORK_DIR/$APPIMAGE_NAME"
  fetch_asset SHA256SUMS "$WORK_DIR/SHA256SUMS"
  fetch_asset "$ICON_NAME" "$WORK_DIR/$ICON_NAME"
  fetch_asset "$INSTALLER_NAME" "$WORK_DIR/$INSTALLER_NAME"
fi

verify_asset() {
  local name=$1 digest
  digest="$(awk -v wanted="$name" '$2 == wanted || $2 == "*" wanted { n++; value=$1 } END { if (n == 1) print value; else exit 1 }' "$WORK_DIR/SHA256SUMS")" || fail "missing/duplicate SHA256SUMS entry for $name"
  [[ "$digest" =~ ^[[:xdigit:]]{64}$ ]] || fail "invalid checksum for $name"
  printf '%s  %s\n' "$digest" "$WORK_DIR/$name" | sha256sum --check --status || fail "checksum mismatch: $name"
  note "SHA-256 verified: $name"
}
verify_asset "$APPIMAGE_NAME"; verify_asset "$ICON_NAME"; verify_asset "$INSTALLER_NAME"
MAGIC="$(od -An -N4 -tx1 "$WORK_DIR/$APPIMAGE_NAME" | tr -d ' \n')"
MACHINE="$(od -An -j18 -N2 -tx1 "$WORK_DIR/$APPIMAGE_NAME" | tr -d ' \n')"
[[ "$MAGIC" == 7f454c46 && "$MACHINE" == 3e00 ]] || fail 'asset is not a Linux x86_64 ELF/AppImage executable.'
grep -q '<svg\|<\?xml' "$WORK_DIR/$ICON_NAME" || fail 'icon is not an SVG file.'
bash -n "$WORK_DIR/$INSTALLER_NAME" || fail 'installer asset failed bash -n.'

if [[ "$RELEASE_LABEL" == latest ]]; then
  if curl --fail --location --silent "https://api.github.com/repos/$REPOSITORY/releases/latest" --output "$WORK_DIR/release.json" 2>/dev/null; then
    tag="$(sed -n 's/^[[:space:]]*"tag_name":[[:space:]]*"\([^"]*\)".*/\1/p' "$WORK_DIR/release.json" | head -n 1)"
    [[ -z "$tag" ]] || RELEASE_LABEL="$tag"
  fi
fi

# Refuse conflicts before replacing any installed payload.
launcher="$BIN_DIR/waytouch"
if [[ -e "$launcher" && ! -L "$launcher" ]] && ! grep -Fq "# WAYTOUCH_MANAGED_LAUNCHER: $APP_DIR/$APPIMAGE_NAME" "$launcher" 2>/dev/null; then
  fail "refusing to overwrite an existing launcher file: $launcher"
fi
if [[ -L "$launcher" && "$(readlink -- "$launcher")" != "$APP_DIR/$APPIMAGE_NAME" ]]; then
  fail "launcher belongs to another installation: $launcher"
fi
for tool in waytouch-update waytouch-uninstall; do
  path="$BIN_DIR/$tool"
  if [[ -e "$path" ]] && { ! grep -q '^# WAYTOUCH_MANAGED_WRAPPER$' "$path" 2>/dev/null || ! grep -Fq "$APP_DIR/$INSTALLER_NAME" "$path"; }; then
    fail "refusing to overwrite an existing command: $path"
  fi
done
if (( ! NO_DESKTOP )); then
  desktop="$APPLICATIONS_DIR/waytouch.desktop"
  if [[ -e "$desktop" ]] && { ! grep -q '^X-WayTouch-Managed=true$' "$desktop" 2>/dev/null || ! grep -Fq "Icon=$APP_DIR/$ICON_NAME" "$desktop"; }; then
    fail "desktop entry already exists and is not owned by this installation: $desktop (use --no-desktop or remove the old entry)"
  fi
fi

chmod 0755 "$WORK_DIR/$APPIMAGE_NAME"
chmod 0644 "$WORK_DIR/$ICON_NAME" "$WORK_DIR/$INSTALLER_NAME"
printf '%s\n' "$RELEASE_LABEL" > "$WORK_DIR/.installed-version"
chmod 0644 "$WORK_DIR/.installed-version"
# Stage all remote files first; publish the executable last so a failed download
# or integrity check can never replace a working installation.
mv -f -- "$WORK_DIR/$ICON_NAME" "$APP_DIR/$ICON_NAME"
mv -f -- "$WORK_DIR/$INSTALLER_NAME" "$APP_DIR/$INSTALLER_NAME"
mv -f -- "$WORK_DIR/.installed-version" "$APP_DIR/.installed-version"
mv -f -- "$WORK_DIR/$APPIMAGE_NAME" "$APP_DIR/$APPIMAGE_NAME"

# The launcher transparently falls back to AppImage's extraction mode on hosts
# without FUSE, so installation does not require /dev/fuse.
launcher_tmp="$BIN_DIR/.waytouch.tmp.$$"
appimage_q="$(printf '%q' "$APP_DIR/$APPIMAGE_NAME")"
cat > "$launcher_tmp" <<LAUNCHER
#!/usr/bin/env bash
# WAYTOUCH_MANAGED_LAUNCHER: $APP_DIR/$APPIMAGE_NAME
APPIMAGE=$appimage_q
if [[ -e /dev/fuse ]] && { command -v fusermount3 >/dev/null 2>&1 || command -v fusermount >/dev/null 2>&1; }; then
  exec "\$APPIMAGE" "\$@"
fi
exec env APPIMAGE_EXTRACT_AND_RUN=1 "\$APPIMAGE" "\$@"
LAUNCHER
chmod 0755 "$launcher_tmp"
if [[ -L "$launcher" ]]; then rm -f -- "$launcher"; fi
mv -f -- "$launcher_tmp" "$launcher"

write_wrapper() {
  local name=$1 action=$2 path="$BIN_DIR/$1" temporary="$BIN_DIR/.$1.tmp.$$"
  local installer_q prefix_q
  installer_q="$(shell_quote "$APP_DIR/$INSTALLER_NAME")"
  prefix_q="$(shell_quote "$APP_DIR")"
  cat > "$temporary" <<WRAPPER
#!/usr/bin/env bash
# WAYTOUCH_MANAGED_WRAPPER
exec bash $installer_q $action --prefix $prefix_q "\$@"
WRAPPER
  chmod 0755 "$temporary"
  mv -f -- "$temporary" "$path"
}
write_wrapper waytouch-update update
write_wrapper waytouch-uninstall uninstall

if (( ! NO_DESKTOP )); then
  mkdir -p -- "$APPLICATIONS_DIR"
  desktop="$APPLICATIONS_DIR/waytouch.desktop"
  desktop_tmp="$APPLICATIONS_DIR/.waytouch.desktop.tmp.$$"
  cat > "$desktop_tmp" <<DESKTOP
[Desktop Entry]
Type=Application
Name=WayTouch
GenericName=Waydroid Input Controller
Comment=Configure keyboard, touch and mouse controls for Waydroid
Exec=$(desktop_quote "$launcher") %U
Icon=$APP_DIR/$ICON_NAME
Terminal=false
StartupNotify=true
Categories=Utility;Game;
Keywords=Waydroid;Mouse;Controller;Input;Touch;
X-WayTouch-Managed=true
DESKTOP
  chmod 0644 "$desktop_tmp"
  mv -f -- "$desktop_tmp" "$desktop"
  if command -v update-desktop-database >/dev/null 2>&1; then update-desktop-database "$APPLICATIONS_DIR" >/dev/null 2>&1 || true; fi
fi

note "Installed $RELEASE_LABEL | $APP_DIR"
note "Launcher: $launcher"
(( NO_DESKTOP )) || note "Desktop entry: $APPLICATIONS_DIR/waytouch.desktop"
note 'Existing profiles and state were preserved.'
if (( LAUNCH )); then log 'Launching WayTouch'; "$launcher" >/dev/null 2>&1 & fi
if ! command -v adb >/dev/null 2>&1 || ! command -v python3 >/dev/null 2>&1 || ! command -v openssl >/dev/null 2>&1; then
  note 'The GUI is installed. For Android control, run: bash '"$APP_DIR/$INSTALLER_NAME"' check'
fi
