#!/usr/bin/env bash
set -euo pipefail

rg="$1"
app="$2"
root="$(cd "$(dirname "$0")/.." && pwd)"
src="$root/functions"
build="$root/.build/functions"
zip="$root/.build/functions.zip"

rm -rf "$build" "$zip"
mkdir -p "$build"

cp "$src"/function_app.py "$src"/host.json "$src"/requirements.txt "$build"/
mkdir -p "$build/shared"
cp "$src"/shared/*.py "$build/shared/"

if command -v uv >/dev/null 2>&1; then
  uv pip install --quiet --target "$build/.python_packages/lib/site-packages" \
    --python-platform x86_64-manylinux_2_28 --python-version 3.12 --only-binary :all: \
    -r "$src/requirements.txt"
else
  python3 -m pip install --quiet --target "$build/.python_packages/lib/site-packages" \
    --platform manylinux_2_28_x86_64 --python-version 3.12 --implementation cp --only-binary=:all: \
    -r "$src/requirements.txt"
fi

(cd "$build" && zip -qr "$zip" . -x '*__pycache__*')
echo "package: $zip ($(du -h "$zip" | cut -f1))"

az functionapp deployment source config-zip \
  --resource-group "$rg" \
  --name "$app" \
  --src "$zip" \
  --build-remote false \
  --timeout 600 \
  --output none

echo "deployed to $app"
