#!/usr/bin/env bash
set -Eeuo pipefail

# WayTouch one-command release publisher.
# Creates a version bump commit (AndroidManifest.xml + Cargo.toml + Cargo.lock +
# gui/release_manager.py),
# an annotated vX.Y.Z tag, atomically pushes both, then watches
# .github/workflows/release.yml until the public GitHub Release exists.

REPOSITORY="${WAYTOUCH_REPOSITORY:-IcyPerson/WayTouch}"
REMOTE="${WAYTOUCH_REMOTE:-origin}"
BRANCH="${WAYTOUCH_RELEASE_BRANCH:-main}"
BUMP="patch"
REQUESTED_VERSION=""
SKIP_BUILD=0
DRY_RUN=0
WAIT_FOR_RELEASE=1

usage() {
  cat <<'USAGE'
WayTouch automatic release publisher

Usage:
  bash scripts/release.sh [patch|minor|major|--version X.Y.Z] [options]

Version selection (default: patch):
  patch                  Increment patch: 2.1.1 -> 2.1.2
  minor                  Increment minor: 2.1.1 -> 2.2.0
  major                  Increment major: 2.1.1 -> 3.0.0
  --version X.Y.Z        Publish an explicit stable version (must be newer)

Options:
  --skip-build           Skip local `make build`; GitHub Actions still builds/tests
  --no-wait              Push tag and return without waiting for GitHub Actions
  --dry-run              Show the planned version and actions without changing files
  --remote NAME          Git remote to push (default: origin)
  --branch NAME          Release branch (default: main)
  -h, --help             Show this help

Requirements:
  git, gh (GitHub CLI, authenticated), python3; make and the WayTouch build
  toolchain are required unless --skip-build is used.

The script never stores credentials. The tag push triggers the repository's
GitHub Actions Release workflow, which builds and publishes the release assets.
USAGE
}

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
log() { printf '\n==> %s\n' "$*"; }

while (($#)); do
  case "$1" in
    patch|minor|major)
      [[ -z "$REQUESTED_VERSION" ]] || fail 'Do not combine a bump type with --version.'
      BUMP="$1"
      shift
      ;;
    --version)
      (($# >= 2)) || fail '--version requires X.Y.Z.'
      [[ "$BUMP" == patch && -z "$REQUESTED_VERSION" ]] || fail 'Specify only one version-selection option.'
      REQUESTED_VERSION="$2"
      shift 2
      ;;
    --skip-build) SKIP_BUILD=1; shift ;;
    --no-wait) WAIT_FOR_RELEASE=0; shift ;;
    --dry-run) DRY_RUN=1; shift ;;
    --remote)
      (($# >= 2)) || fail '--remote requires a remote name.'
      REMOTE="$2"; shift 2
      ;;
    --branch)
      (($# >= 2)) || fail '--branch requires a branch name.'
      BRANCH="$2"; shift 2
      ;;
    -h|--help) usage; exit 0 ;;
    *) fail "Unknown argument: $1" ;;
  esac
done

for tool in git gh python3; do
  command -v "$tool" >/dev/null 2>&1 || fail "Required command not found: $tool"
done

ROOT="$(git rev-parse --show-toplevel 2>/dev/null)" || fail 'Run this script from inside a WayTouch Git checkout.'
cd "$ROOT"
MANIFEST='android-editor/src/main/AndroidManifest.xml'
CARGO_MANIFEST='rust-host/Cargo.toml'
CARGO_LOCK='rust-host/Cargo.lock'
RELEASE_MANAGER='gui/release_manager.py'
RELEASE_WORKFLOW='.github/workflows/release.yml'

[[ -f "$MANIFEST" ]] || fail "Android manifest not found: $MANIFEST"
[[ -f "$CARGO_MANIFEST" ]] || fail "Cargo manifest not found: $CARGO_MANIFEST"
[[ -f "$CARGO_LOCK" ]] || fail "Cargo lockfile not found: $CARGO_LOCK"
[[ -f "$RELEASE_MANAGER" ]] || fail "Release manager not found: $RELEASE_MANAGER"
[[ -f "$RELEASE_WORKFLOW" ]] || fail "Release workflow not found: $RELEASE_WORKFLOW"
grep -Eq "tags:[[:space:]]*$|-[[:space:]]+'v\*'" "$RELEASE_WORKFLOW" || \
  fail 'The Release workflow does not appear to have the v* tag trigger.'

git remote get-url "$REMOTE" >/dev/null 2>&1 || fail "Git remote '$REMOTE' does not exist."

log 'Checking GitHub CLI authentication and repository access'
gh auth status >/dev/null 2>&1 || fail 'GitHub CLI is not authenticated. Run: gh auth login'
REMOTE_REPO="$(gh repo view "$REPOSITORY" --json nameWithOwner --jq .nameWithOwner 2>/dev/null)" || \
  fail "Cannot access GitHub repository $REPOSITORY with the current gh account."
[[ "${REMOTE_REPO,,}" == "${REPOSITORY,,}" ]] || fail "Unexpected repository identity: $REMOTE_REPO"

if [[ -n "$(git status --porcelain --untracked-files=normal)" ]]; then
  fail 'Working tree is not clean. Commit, stash, or remove local changes before releasing.'
fi

log "Fetching $REMOTE/$BRANCH and all version tags"
git fetch --prune "$REMOTE" --tags
git show-ref --verify --quiet "refs/remotes/$REMOTE/$BRANCH" || \
  fail "Remote branch $REMOTE/$BRANCH was not found."

if git show-ref --verify --quiet "refs/heads/$BRANCH"; then
  git switch "$BRANCH" >/dev/null
else
  git switch --track -c "$BRANCH" "$REMOTE/$BRANCH" >/dev/null
fi
git merge --ff-only "$REMOTE/$BRANCH" >/dev/null
[[ "$(git rev-parse HEAD)" == "$(git rev-parse "$REMOTE/$BRANCH")" ]] || \
  fail "Local $BRANCH is not exactly synchronized with $REMOTE/$BRANCH. Resolve divergent commits first."
[[ -z "$(git status --porcelain --untracked-files=normal)" ]] || \
  fail 'Working tree became dirty after synchronizing the release branch.'
git var GIT_AUTHOR_IDENT >/dev/null 2>&1 || fail 'Git author identity is not configured. Set git config --global user.name and user.email first.'
git var GIT_COMMITTER_IDENT >/dev/null 2>&1 || fail 'Git committer identity is not configured. Set git config --global user.name and user.email first.'

LATEST_TAG="$(git tag --list 'v[0-9]*' --sort=-v:refname | grep -E '^v[0-9]+\.[0-9]+\.[0-9]+$' | head -n 1 || true)"
MANIFEST_VERSION="$(python3 - "$MANIFEST" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding='utf-8')
match = re.search(r'android:versionName="([0-9]+\.[0-9]+\.[0-9]+)"', text)
if not match:
    raise SystemExit('Could not read stable android:versionName from AndroidManifest.xml')
print(match.group(1))
PY
)" || fail 'Could not read the current Android application version.'

# All shipped components must agree on one product version before a release.
CARGO_CURRENT_VERSION="$(python3 - "$CARGO_MANIFEST" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding='utf-8')
match = re.search(r'^version\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', text, re.MULTILINE)
if not match:
    raise SystemExit('Could not read the Cargo package version')
print(match.group(1))
PY
)" || fail 'Could not read the current Cargo package version.'
[[ "$CARGO_CURRENT_VERSION" == "$MANIFEST_VERSION" ]] || \
  fail "Version drift: AndroidManifest.xml says $MANIFEST_VERSION but $CARGO_MANIFEST says $CARGO_CURRENT_VERSION. Align them first (scripts/doctor.sh reports this too)."
MANAGER_VERSION="$(python3 - "$RELEASE_MANAGER" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding='utf-8')
match = re.search(r'^__version__\s*=\s*"([0-9]+\.[0-9]+\.[0-9]+)"', text, re.MULTILINE)
if not match:
    raise SystemExit('Could not read __version__ from the release manager')
print(match.group(1))
PY
)" || fail 'Could not read the current release manager version.'
[[ "$MANAGER_VERSION" == "$MANIFEST_VERSION" ]] || \
  fail "Version drift: AndroidManifest.xml says $MANIFEST_VERSION but $RELEASE_MANAGER says $MANAGER_VERSION. Align them first."

BASE_VERSION="$MANIFEST_VERSION"
if [[ -n "$LATEST_TAG" ]]; then
  TAG_VERSION="${LATEST_TAG#v}"
  BASE_VERSION="$(python3 - "$BASE_VERSION" "$TAG_VERSION" <<'PY'
import sys
parse = lambda s: tuple(int(p) for p in s.split('.'))
a, b = map(parse, sys.argv[1:3])
print('.'.join(map(str, max(a, b))))
PY
)"
fi

if [[ -n "$REQUESTED_VERSION" ]]; then
  VERSION="$REQUESTED_VERSION"
else
  VERSION="$(python3 - "$BASE_VERSION" "$BUMP" <<'PY'
import sys
major, minor, patch = map(int, sys.argv[1].split('.'))
kind = sys.argv[2]
if kind == 'major': major, minor, patch = major + 1, 0, 0
elif kind == 'minor': minor, patch = minor + 1, 0
else: patch += 1
print(f'{major}.{minor}.{patch}')
PY
)"
fi
[[ "$VERSION" =~ ^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$ ]] || \
  fail "Version '$VERSION' is invalid. Use stable semantic version X.Y.Z."

NEWER="$(python3 - "$VERSION" "$BASE_VERSION" <<'PY'
import sys
new = tuple(map(int, sys.argv[1].split('.')))
old = tuple(map(int, sys.argv[2].split('.')))
print('yes' if new > old else 'no')
PY
)"
[[ "$NEWER" == yes ]] || fail "Version $VERSION must be newer than the current baseline $BASE_VERSION."
TAG="v$VERSION"
if git show-ref --verify --quiet "refs/tags/$TAG"; then
  fail "Tag $TAG already exists locally."
fi
if git ls-remote --exit-code --tags "$REMOTE" "refs/tags/$TAG" >/dev/null 2>&1; then
  fail "Tag $TAG already exists on $REMOTE."
fi

CURRENT_CODE="$(python3 - "$MANIFEST" <<'PY'
import re, sys
from pathlib import Path
text = Path(sys.argv[1]).read_text(encoding='utf-8')
m = re.search(r'android:versionCode="([0-9]+)"', text)
if not m: raise SystemExit('Could not read android:versionCode')
print(m.group(1))
PY
)" || fail 'Could not read Android versionCode.'
NEXT_CODE=$((CURRENT_CODE + 1))

printf '\nPlanned release\n'
printf '  Repository:      %s\n' "$REPOSITORY"
printf '  Branch:          %s\n' "$BRANCH"
printf '  Previous tag:    %s\n' "${LATEST_TAG:-none (first tagged release)}"
printf '  New tag:         %s\n' "$TAG"
printf '  Android version: %s -> %s (versionCode %s -> %s)\n' "$MANIFEST_VERSION" "$VERSION" "$CURRENT_CODE" "$NEXT_CODE"
printf '  Updated files:   %s, %s, %s, %s\n' "$MANIFEST" "$CARGO_MANIFEST" "$CARGO_LOCK" "$RELEASE_MANAGER"
printf '  Local build:     %s\n' "$( [[ "$SKIP_BUILD" -eq 1 ]] && echo skipped || echo enabled)"
printf '  Wait for release:%s\n' "$( [[ "$WAIT_FOR_RELEASE" -eq 1 ]] && echo ' yes' || echo ' no')"

if [[ "$DRY_RUN" -eq 1 ]]; then
  printf '\nDry run only; no files, commits, branches, tags, or remotes were changed.\n'
  exit 0
fi

log "Updating the product version to $VERSION (manifest + Cargo.toml + Cargo.lock + release manager)"
python3 - "$MANIFEST" "$CARGO_MANIFEST" "$CARGO_LOCK" "$VERSION" "$NEXT_CODE" "$RELEASE_MANAGER" <<'PY'
import re
import sys
from pathlib import Path

manifest, cargo_manifest, cargo_lock = (Path(argument) for argument in sys.argv[1:4])
version, code = sys.argv[4], sys.argv[5]
release_manager = Path(sys.argv[6])

# Android manifest: exactly one versionCode and one stable versionName.
text = manifest.read_text(encoding='utf-8')
text, count_code = re.subn(r'(android:versionCode=")[0-9]+(")', rf'\g<1>{code}\2', text, count=1)
text, count_name = re.subn(r'(android:versionName=")[0-9]+\.[0-9]+\.[0-9]+(")', rf'\g<1>{version}\2', text, count=1)
if count_code != 1 or count_name != 1:
    raise SystemExit('Expected exactly one versionCode and one stable versionName in AndroidManifest.xml')
manifest.write_text(text, encoding='utf-8')

# Cargo package manifest: the single [package] version line.
text = cargo_manifest.read_text(encoding='utf-8')
text, count_cargo = re.subn(
    r'(^version\s*=\s*")[0-9]+\.[0-9]+\.[0-9]+(")',
    rf'\g<1>{version}\2', text, count=1, flags=re.MULTILINE,
)
if count_cargo != 1:
    raise SystemExit('Expected exactly one package version line in Cargo.toml')
cargo_manifest.write_text(text, encoding='utf-8')

# Cargo.lock: only the waytouch-host package entry.
text = cargo_lock.read_text(encoding='utf-8')
lock_pattern = re.compile(
    r'(\[\[package\]\]\s*name\s*=\s*"waytouch-host"\s*version\s*=\s*")[0-9]+\.[0-9]+\.[0-9]+(")'
)
text, count_lock = lock_pattern.subn(rf'\g<1>{version}\g<2>', text, count=1)
if count_lock != 1:
    raise SystemExit('Expected exactly one waytouch-host entry in Cargo.lock')
cargo_lock.write_text(text, encoding='utf-8')

# AppImage bootstrapper: the module-level __version__ constant only.
# MINIMUM_APPIMAGE_VERSION is a compatibility floor and must not follow releases.
text = release_manager.read_text(encoding='utf-8')
text, count_manager = re.subn(
    r'(^__version__\s*=\s*")[0-9]+\.[0-9]+\.[0-9]+(")',
    rf'\g<1>{version}\g<2>', text, count=1, flags=re.MULTILINE,
)
if count_manager != 1:
    raise SystemExit('Expected exactly one __version__ line in the release manager')
release_manager.write_text(text, encoding='utf-8')
PY

VERSION_FILES=("$MANIFEST" "$CARGO_MANIFEST" "$CARGO_LOCK" "$RELEASE_MANAGER")

log "Validating version synchronization (Cargo.toml == Cargo.lock == AndroidManifest.xml == gui/release_manager.py == $TAG)"
if ! python3 "$ROOT/scripts/check-version-sync.py" --tag "$TAG"; then
  git restore --worktree -- "${VERSION_FILES[@]}"
  fail 'Version synchronization failed. Version changes were reverted; no commit or tag was created.'
fi

if [[ "$SKIP_BUILD" -eq 0 ]]; then
  command -v make >/dev/null 2>&1 || {
    git restore --worktree -- "${VERSION_FILES[@]}"
    fail 'make is required for the local build. Install build tools or pass --skip-build.'
  }
  log 'Running complete local build and regression checks (make build)'
  if ! make build; then
    git restore --worktree -- "${VERSION_FILES[@]}"
    fail 'Local build failed. Version changes were reverted; no commit or tag was created.'
  fi
fi

git diff --check || {
  git restore --worktree -- "${VERSION_FILES[@]}"
  fail 'git diff --check failed; version change was reverted.'
}
version_file_filters=()
for version_file in "${VERSION_FILES[@]}"; do
  version_file_filters+=(-e " $version_file")
done
UNEXPECTED="$(git status --porcelain --untracked-files=normal | grep -Fv "${version_file_filters[@]}" || true)"
if [[ -n "$UNEXPECTED" ]]; then
  git restore --worktree -- "${VERSION_FILES[@]}"
  fail "Build changed files other than the version files. Review these paths before releasing:\n$UNEXPECTED"
fi

git add -- "${VERSION_FILES[@]}"
if ! git commit -m "release: $TAG"; then
  git restore --worktree --staged -- "${VERSION_FILES[@]}" || true
  fail 'Could not create the release commit. No tag was created.'
fi
COMMIT="$(git rev-parse HEAD)"
if ! git tag -a "$TAG" -m "WayTouch $TAG"; then
  git reset --mixed HEAD^ >/dev/null 2>&1 || true
  git restore --worktree -- "${VERSION_FILES[@]}" || true
  fail "Could not create tag $TAG. Release commit was rolled back locally."
fi

log "Atomically pushing release commit and tag to $REMOTE"
if ! git push --atomic "$REMOTE" "HEAD:refs/heads/$BRANCH" "refs/tags/$TAG"; then
  printf '\nThe push was rejected. The release commit and tag remain local.\n' >&2
  printf 'Check branch protection/permissions before retrying. Do not create a second tag.\n' >&2
  exit 1
fi

ACTIONS_URL="https://github.com/$REPOSITORY/actions/workflows/release.yml"
RELEASE_URL="https://github.com/$REPOSITORY/releases/tag/$TAG"
printf '\nTag published: %s\nCommit: %s\n' "$TAG" "$COMMIT"
printf 'Release workflow: %s\n' "$ACTIONS_URL"
printf 'Expected release page: %s\n' "$RELEASE_URL"

if [[ "$WAIT_FOR_RELEASE" -eq 0 ]]; then
  printf 'Not waiting (--no-wait). GitHub Actions will publish the Release after its build succeeds.\n'
  exit 0
fi

log 'Waiting for the tag-triggered Release workflow to start'
RUN_ID=''
for _ in $(seq 1 60); do
  RUN_ID="$(gh run list --repo "$REPOSITORY" --workflow release.yml --branch "$TAG" --event push --limit 10 --json databaseId,headBranch,headSha,event --jq ".[] | select(.headBranch == \"$TAG\" and .headSha == \"$COMMIT\" and .event == \"push\") | .databaseId" 2>/dev/null | head -n 1 || true)"
  [[ -n "$RUN_ID" ]] && break
  sleep 5
done

if [[ -z "$RUN_ID" ]]; then
  printf 'Tag was pushed, but the Release run was not found yet. Check: %s\n' "$ACTIONS_URL"
  exit 0
fi

log "Watching Release workflow run $RUN_ID"
if ! gh run watch "$RUN_ID" --repo "$REPOSITORY" --compact --exit-status; then
  printf '\nRelease workflow failed. Inspect logs: gh run view %s --repo %s --log-failed\n' "$RUN_ID" "$REPOSITORY" >&2
  exit 1
fi

if gh release view "$TAG" --repo "$REPOSITORY" --json url,name,isDraft,isPrerelease,assets --jq '{name,url,isDraft,isPrerelease,assets:[.assets[].name]}'; then
  printf '\nRelease published successfully: %s\n' "$RELEASE_URL"
else
  printf 'Workflow succeeded, but release metadata could not be read. Check: %s\n' "$RELEASE_URL"
  exit 1
fi
