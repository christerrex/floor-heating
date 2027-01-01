#!/usr/bin/env bash
# Run every check of the project, in parallel. The first run installs the tools.
# Needs uv and git. Set FLOOR_JOBS to run more or fewer checks at a time (default 6). Everything is kept outside the project folder.
set -euo pipefail
cd "$(dirname "$0")/.."

NEW_HA=2026.10.4                # Latest tested; keep in step with requirements_test.txt
OLD_PLUGIN=0.13.307             # Test plugin for Home Assistant 2026.1.2, the oldest supported
DEV="${FLOOR_DEV_DIR:-$HOME/.cache/golv-termostat}"
LOGS="$DEV/logs"
export PYTHONDONTWRITEBYTECODE=1
mkdir -p "$DEV"

setup_new() {
  [ -f "$DEV/new-$NEW_HA/ready" ] && return
  uv venv -q --clear --python 3.14 "$DEV/new-$NEW_HA"
  uv pip install -q --python "$DEV/new-$NEW_HA/bin/python" -r requirements_test.txt ruff bandit \
    infrared-protocols==10.1.0  # Imported by hassfest
  touch "$DEV/new-$NEW_HA/ready"
}
setup_old() {
  [ -f "$DEV/old-$OLD_PLUGIN/ready" ] && return
  uv venv -q --clear --python 3.13 "$DEV/old-$OLD_PLUGIN"
  # The pinned lru-dict has no wheel for Linux on ARM, and building needs gcc.
  echo 'lru-dict>=1.3.0' > "$DEV/overrides.txt"
  uv pip install -q --python "$DEV/old-$OLD_PLUGIN/bin/python" \
    --override "$DEV/overrides.txt" "pytest-homeassistant-custom-component==$OLD_PLUGIN" \
    "$(grep ^quickjs-ng requirements_test.txt)"
  touch "$DEV/old-$OLD_PLUGIN/ready"
}
setup_hassfest() {
  [ -d "$DEV/core-$NEW_HA/script/hassfest" ] && return
  git -c advice.detachedHead=false clone -q --depth 1 --branch "$NEW_HA" \
    --filter=blob:none --sparse https://github.com/home-assistant/core.git "$DEV/core-$NEW_HA"
  git -C "$DEV/core-$NEW_HA" sparse-checkout set script
}
setup_new & a=$!; setup_old & b=$!; setup_hassfest & c=$!
wait $a; wait $b; wait $c

NEW="$DEV/new-$NEW_HA/bin"; OLD="$DEV/old-$OLD_PLUGIN/bin"; ROOT="$PWD"
rm -rf "$LOGS"; mkdir -p "$LOGS"
pids=(); names=()
# Each test process needs up to about 500 MB, so do not start all of them at once.
CORES=$(getconf _NPROCESSORS_ONLN)
JOBS="${FLOOR_JOBS:-$(( CORES < 6 ? CORES : 6 ))}"
run() {
  local name=$1; shift
  while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do sleep 0.2; done
  "$@" > "$LOGS/$name.log" 2>&1 &
  pids+=($!); names+=("$name")
}
hassfest() {
  cd "$DEV/core-$NEW_HA"
  PATH="$NEW:$PATH" PYTHONPATH="$PWD" "$NEW/python" -m script.hassfest --action validate \
    --integration-path "$ROOT/custom_components/smart_floor_heating"
}
run ruff-check "$NEW/ruff" check --no-cache .
run ruff-format "$NEW/ruff" format --no-cache --check .
run bandit "$NEW/bandit" -q -r custom_components
run hassfest hassfest
for file in tests/test_*.py; do
  name=$(basename "$file" .py)
  run "new-$name" "$NEW/python" -m pytest -q -p no:cacheprovider --show-capture=no "$file"
  run "old-$name" "$OLD/python" -m pytest -q -p no:cacheprovider --show-capture=no "$file"
done

failed=0
for i in "${!pids[@]}"; do
  if wait "${pids[$i]}"; then
    echo "ok      ${names[$i]}: $(tail -n 1 "$LOGS/${names[$i]}.log")"
  else
    echo "FAILED  ${names[$i]}"; tail -n 40 "$LOGS/${names[$i]}.log"; failed=1
  fi
done
exit $failed
