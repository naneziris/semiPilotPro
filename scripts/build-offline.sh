#!/usr/bin/env bash
# Builds dist/fde-offline-<version>.zip: semiPilot (wheels for macOS, Windows and Linux, Python 3.10-3.15), OpenSpec with
# its packages, the FDE kit and INSTALL-OFFLINE.md. Everything a computer without GitHub, PyPI or npm needs.
# Needs python3 (3.11+, with `build`), pip, node 22.20+, npm and zip. The release workflow runs it on every v* tag.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
OPENSPEC_VERSION="${OPENSPEC_VERSION:-2.4.1}"
VERSION="$(python3 -c "import tomllib;print(tomllib.load(open('$ROOT/pyproject.toml','rb'))['project']['version'])")"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
PKG="$WORK/fde-offline"
mkdir -p "$PKG/semipilot/wheels" "$PKG/openspec" "$ROOT/dist"

echo "semiPilot $VERSION"
python3 -m build --wheel --sdist --outdir "$WORK/build" "$ROOT" >/dev/null
cp "$WORK"/build/*.whl "$PKG/semipilot/wheels/"
cp "$WORK"/build/*.tar.gz "$PKG/semipilot/"
# each line: the platform tags one kind of computer accepts
PLATFORMS=(
  "macosx_11_0_arm64 macosx_12_0_arm64 macosx_13_0_arm64 macosx_14_0_arm64"
  "macosx_10_9_x86_64 macosx_10_12_x86_64 macosx_10_13_x86_64 macosx_10_15_x86_64"
  "win_amd64"
  "manylinux2014_x86_64 manylinux_2_17_x86_64 manylinux_2_28_x86_64"
  "manylinux2014_aarch64 manylinux_2_17_aarch64 manylinux_2_28_aarch64"
)
for tags in "${PLATFORMS[@]}"; do
  args=()
  for t in $tags; do args+=(--platform "$t"); done
  for py in 3.10 3.11 3.12 3.13 3.14 3.15; do
    python3 -m pip download -q --only-binary=:all: "${args[@]}" --python-version "$py" \
      --dest "$PKG/semipilot/wheels" "pyyaml>=6" "jsonschema>=4" || { echo "no wheels for ${tags%% *}, Python $py"; exit 1; }
  done
done

echo "OpenSpec $OPENSPEC_VERSION"
npm install --prefix "$PKG/openspec/openspec-$OPENSPEC_VERSION" "@fission-ai/openspec@$OPENSPEC_VERSION" \
  --omit=dev --no-audit --no-fund --loglevel=error
cat > "$PKG/openspec/openspec" <<SH
#!/bin/sh
# OpenSpec $OPENSPEC_VERSION, installed from this folder (needs Node.js 22.20 or newer)
exec node "\$(dirname "\$0")/openspec-$OPENSPEC_VERSION/node_modules/@fission-ai/openspec/bin/openspec.js" "\$@"
SH
chmod +x "$PKG/openspec/openspec"
printf '@echo off\r\nrem OpenSpec %s, installed from this folder (needs Node.js 22.20 or newer)\r\nnode "%%~dp0openspec-%s\\node_modules\\@fission-ai\\openspec\\bin\\openspec.js" %%*\r\n' \
  "$OPENSPEC_VERSION" "$OPENSPEC_VERSION" > "$PKG/openspec/openspec.cmd"
"$PKG/openspec/openspec" --version >/dev/null

echo "FDE kit"
mkdir -p "$PKG/fde-kit"
cp -R "$ROOT/fde-kit/." "$PKG/fde-kit/"
python3 - "$ROOT/offline/INSTALL-OFFLINE.md" "$PKG/INSTALL-OFFLINE.md" "$VERSION" "$OPENSPEC_VERSION" <<'PY'
import sys
src, dst, version, openspec = sys.argv[1:]
open(dst, "w", encoding="utf-8").write(open(src, encoding="utf-8").read().replace("{version}", version).replace("{openspec}", openspec))
PY

ZIP="$ROOT/dist/fde-offline-$VERSION.zip"
rm -f "$ZIP"
(cd "$WORK" && zip -qr -X "$ZIP" fde-offline)
echo "$ZIP ($(du -h "$ZIP" | cut -f1))"
