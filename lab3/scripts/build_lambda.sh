#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
src="$root/functions"
build="$root/.build/lambda"
zip="$root/.build/lambda.zip"
stamp="$root/.build/lambda.sha"

hash="$( (cd "$src" && find . -name '*.py' -not -path './tests/*' -not -path '*/__pycache__/*' -print0 | sort -z | xargs -0 shasum -a 256; shasum -a 256 requirements.txt) | shasum -a 256 | cut -d' ' -f1)"

if [ ! -f "$zip" ] || [ ! -f "$stamp" ] || [ "$(cat "$stamp")" != "$hash" ]; then
  rm -rf "$build" "$zip"
  mkdir -p "$build/shared"
  cp "$src"/*.py "$build"/
  cp "$src"/shared/*.py "$build/shared/"
  if command -v uv >/dev/null 2>&1; then
    uv pip install --quiet --target "$build" \
      --python-platform aarch64-manylinux_2_28 --python-version 3.12 --only-binary :all: \
      -r "$src/requirements.txt" >&2
  else
    python3 -m pip install --quiet --target "$build" \
      --platform manylinux_2_28_aarch64 --python-version 3.12 --implementation cp --only-binary=:all: \
      -r "$src/requirements.txt" >&2
  fi
  find "$build" -name '__pycache__' -prune -exec rm -rf {} +
  (cd "$build" && find . -exec touch -t 202601010000 {} + && find . -type f | sort | zip -q -X "$zip" -@)
  echo "$hash" > "$stamp"
fi

printf '{"path":"%s","hash":"%s"}\n' "$zip" "$hash"
