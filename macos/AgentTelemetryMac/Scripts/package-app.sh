#!/usr/bin/env bash
set -euo pipefail

AT_SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
AT_PACKAGE_DIR="$(cd "$AT_SCRIPT_DIR/.." && pwd)"
AT_REPO_ROOT="$(cd "$AT_PACKAGE_DIR/../.." && pwd)"
AT_OUTPUT_DIR="${AGENT_TELEMETRY_OUTPUT_DIR:-$AT_PACKAGE_DIR/build}"
# CPython 3.15 includes compression.zstd, so the app reads Codex's compressed rollouts itself.
AT_RELEASE="20261026"
AT_PYTHON_VERSION="3.15.2"
AT_SIGN_IDENTITY="${AGENT_TELEMETRY_SIGN_IDENTITY:--}"
AT_ARCH="$(uname -m)"

case "$AT_ARCH" in
  arm64)
    AT_PYTHON_TARGET="aarch64-apple-darwin"
    AT_PYTHON_SHA256="1b1b03fca8aa351698403f3d100ee83db7a5d99748fc7707681ac31a6a846ad9"
    ;;
  x86_64)
    AT_PYTHON_TARGET="x86_64-apple-darwin"
    AT_PYTHON_SHA256="6ec04346b578656b5d5597144cbe0f4773acea6af6048cb8fe0cac3e92c702ac"
    ;;
  *)
    echo "Unsupported build architecture: $AT_ARCH" >&2
    exit 2
    ;;
esac

AT_ARCHIVE_NAME="cpython-${AT_PYTHON_VERSION}+${AT_RELEASE}-${AT_PYTHON_TARGET}-install_only_stripped.tar.gz"
AT_ARCHIVE_URL="https://github.com/astral-sh/python-build-standalone/releases/download/${AT_RELEASE}/${AT_ARCHIVE_NAME/+/%2B}"
AT_TEMP_DIR="$(mktemp -d)"
trap 'rm -rf "$AT_TEMP_DIR"' EXIT

mkdir -p "$AT_OUTPUT_DIR"
AT_SDK_PATH="${AGENT_TELEMETRY_SDK_PATH:-$(xcrun --sdk macosx --show-sdk-path)}"
AT_EXECUTABLE="$AT_TEMP_DIR/AgentTelemetryMac"
AT_SWIFT_SOURCES=("$AT_PACKAGE_DIR"/Sources/AgentTelemetryMac/*.swift)
swiftc -sdk "$AT_SDK_PATH" -target "$AT_ARCH-apple-macosx13.0" \
  -framework SwiftUI -framework AppKit -framework WebKit -framework ServiceManagement \
  -o "$AT_EXECUTABLE" "${AT_SWIFT_SOURCES[@]}"

AT_APP_PATH="$AT_OUTPUT_DIR/AgentTelemetry.app"
rm -rf "$AT_APP_PATH"
mkdir -p "$AT_APP_PATH/Contents/MacOS" "$AT_APP_PATH/Contents/Resources"
cp "$AT_EXECUTABLE" "$AT_APP_PATH/Contents/MacOS/AgentTelemetryMac"
cp "$AT_PACKAGE_DIR/Resources/Info.plist" "$AT_APP_PATH/Contents/Info.plist"
AT_BUILD_VERSION="$(git -C "$AT_REPO_ROOT" describe --tags --always --dirty 2>/dev/null \
  || git -C "$AT_REPO_ROOT" rev-parse --short HEAD)"
/usr/libexec/PlistBuddy -c "Add :AgentTelemetryBuildVersion string $AT_BUILD_VERSION" \
  "$AT_APP_PATH/Contents/Info.plist"
# Stamp the marketing version from the package version (strip any pre-release suffix, as SelfUpdate compares it),
# so a release never ships an Info.plist left at the previous number by hand.
# The path goes in through the environment, never into the program text; a version that can't be read stops the
# build, since an app stamped with the previous number would refuse every later one-click update.
AT_PACKAGE_VERSION="$(AT_INIT_FILE="$AT_REPO_ROOT/__init__.py" python3 -c "import ast, os, pathlib
tree = ast.parse(pathlib.Path(os.environ['AT_INIT_FILE']).read_text(encoding='utf-8'))
print(next(n.value.value for n in tree.body if isinstance(n, ast.Assign)
           and getattr(n.targets[0], 'id', None) == '__version__'))")" || {
  echo "error: could not read __version__ from __init__.py" >&2
  exit 1
}
AT_MARKETING_VERSION="${AT_PACKAGE_VERSION%%-*}"
if [[ ! "$AT_MARKETING_VERSION" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]; then
  echo "error: __version__ '$AT_PACKAGE_VERSION' is not X.Y.Z" >&2
  exit 1
fi
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $AT_MARKETING_VERSION" \
  "$AT_APP_PATH/Contents/Info.plist"

# Build a complete macOS icon set from the supplied 1024px master image.
AT_ICONSET_DIR="$AT_TEMP_DIR/AppIcon.iconset"
AT_ICON_MASTER="$AT_PACKAGE_DIR/Resources/AppIcon.png"
mkdir -p "$AT_ICONSET_DIR"
make_icon() {
  local AT_ICON_NAME="$1"
  local AT_ICON_SIZE="$2"
  /usr/bin/sips -z "$AT_ICON_SIZE" "$AT_ICON_SIZE" "$AT_ICON_MASTER" \
    --out "$AT_ICONSET_DIR/$AT_ICON_NAME" >/dev/null
}
make_icon icon_16x16.png 16
make_icon icon_16x16@2x.png 32
make_icon icon_32x32.png 32
make_icon icon_32x32@2x.png 64
make_icon icon_128x128.png 128
make_icon icon_128x128@2x.png 256
make_icon icon_256x256.png 256
make_icon icon_256x256@2x.png 512
make_icon icon_512x512.png 512
cp "$AT_ICON_MASTER" "$AT_ICONSET_DIR/icon_512x512@2x.png"
/usr/bin/iconutil --convert icns --output "$AT_APP_PATH/Contents/Resources/AppIcon.icns" \
  "$AT_ICONSET_DIR"

AT_BACKEND_DIR="$AT_APP_PATH/Contents/Resources/AgentTelemetry"
mkdir -p "$AT_BACKEND_DIR"
cp "$AT_REPO_ROOT/dashboard.py" "$AT_REPO_ROOT/parser.py" "$AT_REPO_ROOT/native.py" \
   "$AT_REPO_ROOT/local_servers.py" "$AT_REPO_ROOT/local_servers_windows.py" \
   "$AT_REPO_ROOT/index.html" "$AT_REPO_ROOT/chart.umd.min.js" \
   "$AT_REPO_ROOT/manifest.json" "$AT_REPO_ROOT/sw.js" \
   "$AT_REPO_ROOT/LICENSE" "$AT_BACKEND_DIR/"
# Older immutable release tags predate the title-editing module.
if [[ -f "$AT_REPO_ROOT/session_names.py" ]]; then
  cp "$AT_REPO_ROOT/session_names.py" "$AT_BACKEND_DIR/"
fi
if [[ -f "$AT_REPO_ROOT/accounts.py" ]]; then
  cp "$AT_REPO_ROOT/accounts.py" "$AT_BACKEND_DIR/"
fi
for AT_MODULE in antigravity.py cursor_data.py ledger_backups.py session_timeline.py native_activity.py diagnostics.py editor_snapshot.py release_notes.py app_update.py replay.py; do
  if [[ -f "$AT_REPO_ROOT/$AT_MODULE" ]]; then
    cp "$AT_REPO_ROOT/$AT_MODULE" "$AT_BACKEND_DIR/"
  fi
done
ditto "$AT_REPO_ROOT/static" "$AT_BACKEND_DIR/static"

if [[ -n "${AGENT_TELEMETRY_PYTHON_ARCHIVE:-}" ]]; then
  cp "$AGENT_TELEMETRY_PYTHON_ARCHIVE" "$AT_TEMP_DIR/$AT_ARCHIVE_NAME"
else
  curl --fail --location --retry 3 "$AT_ARCHIVE_URL" -o "$AT_TEMP_DIR/$AT_ARCHIVE_NAME"
fi
printf '%s  %s\n' "$AT_PYTHON_SHA256" "$AT_TEMP_DIR/$AT_ARCHIVE_NAME" | shasum -a 256 -c
mkdir -p "$AT_TEMP_DIR/unpacked" "$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime"
tar -xzf "$AT_TEMP_DIR/$AT_ARCHIVE_NAME" -C "$AT_TEMP_DIR/unpacked"
ditto "$AT_TEMP_DIR/unpacked/python" "$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime"

# The backend uses only CPython's standard library. Remove its unused package installer.
# The folder follows the pinned version; refuse to go on if it is not there, or the removal does nothing.
AT_PYTHON_LIB="$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime/lib/python${AT_PYTHON_VERSION%.*}"
if [[ ! -d "$AT_PYTHON_LIB" ]]; then
  echo "The bundled runtime has no $AT_PYTHON_LIB" >&2
  exit 1
fi
rm -rf "$AT_PYTHON_LIB/site-packages/pip" "$AT_PYTHON_LIB/site-packages/pip-"*.dist-info "$AT_PYTHON_LIB/ensurepip"
rm -f "$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime/bin/pip"* \
      "$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime/bin/idle3"* \
      "$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime/bin/pydoc3"*
cat > "$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime/BUILD-INFO.txt" <<EOF
Runtime: CPython $AT_PYTHON_VERSION
Source: python-build-standalone release $AT_RELEASE
Target: $AT_PYTHON_TARGET
Archive: $AT_ARCHIVE_NAME
SHA-256: $AT_PYTHON_SHA256
EOF

"$AT_APP_PATH/Contents/Resources/AgentTelemetryRuntime/bin/python3" --version

if find "$AT_APP_PATH/Contents/Resources" \( -name .usage_cache.json -o -name .usage-backups -o -name server.log \
     -o -name .peers.json -o -name .peers -o -name .local_servers.json \
     -o -name '.local_servers.*' -o -name mcp-access.json -o -name mcp-access.lock \
     -o -name '.mcp-access-*' -o -name project-names.json \) -print -quit | grep -q .; then
  echo "Refusing to package user telemetry data." >&2
  exit 1
fi

# Sign nested Mach-O files first, then the app bundle. Ad-hoc signing is for local builds.
while IFS= read -r -d '' AT_FILE; do
  if [[ "$(/usr/bin/file -b "$AT_FILE")" == *"Mach-O"* ]]; then
    if [[ "$AT_SIGN_IDENTITY" == "-" ]]; then
      /usr/bin/codesign --force --sign - "$AT_FILE"
    else
      /usr/bin/codesign --force --options runtime --timestamp --sign "$AT_SIGN_IDENTITY" "$AT_FILE"
    fi
  fi
done < <(find "$AT_APP_PATH/Contents" -type f -print0)
if [[ "$AT_SIGN_IDENTITY" == "-" ]]; then
  /usr/bin/codesign --force --sign - "$AT_APP_PATH"
else
  /usr/bin/codesign --force --options runtime --timestamp --sign "$AT_SIGN_IDENTITY" "$AT_APP_PATH"
fi
/usr/bin/codesign --verify --deep --strict "$AT_APP_PATH"

AT_DMG_ROOT="$AT_TEMP_DIR/dmg"
AT_DMG_PATH="$AT_OUTPUT_DIR/AgentTelemetry-macos-$AT_ARCH.dmg"
mkdir -p "$AT_DMG_ROOT"
ditto "$AT_APP_PATH" "$AT_DMG_ROOT/AgentTelemetry.app"
ln -s /Applications "$AT_DMG_ROOT/Applications"
/usr/bin/hdiutil create -volname AgentTelemetry -srcfolder "$AT_DMG_ROOT" \
  -ov -format UDZO "$AT_DMG_PATH"

if [[ -n "${AGENT_TELEMETRY_NOTARY_PROFILE:-}" ]]; then
  /usr/bin/xcrun notarytool submit "$AT_DMG_PATH" \
    --keychain-profile "$AGENT_TELEMETRY_NOTARY_PROFILE" --wait
  /usr/bin/xcrun stapler staple "$AT_DMG_PATH"
fi

echo "Created $AT_DMG_PATH"
