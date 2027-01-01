#!/usr/bin/env bash
# Run the tests with the newest Home Assistant version that the test plugin supports.
# Needs uv. Installs everything again each time, outside the project folder.
set -euo pipefail
cd "$(dirname "$0")/.."

ENV="${FLOOR_DEV_DIR:-$HOME/.cache/golv-termostat}/newest"
export PYTHONDONTWRITEBYTECODE=1
uv venv -q --clear --python "${FLOOR_PYTHON:-3.14}" "$ENV"
uv pip install -q --python "$ENV/bin/python" --upgrade \
  pytest-homeassistant-custom-component "$(grep ^quickjs-ng requirements_test.txt)"
# The plugin needs exactly the version that belongs to this Home Assistant version.
CONSTRAINTS=$("$ENV/bin/python" -c \
  'import homeassistant, pathlib; print(pathlib.Path(homeassistant.__file__).parent / "package_constraints.txt")')
uv pip install -q --python "$ENV/bin/python" "$(grep ^habluetooth== "$CONSTRAINTS")"
"$ENV/bin/python" -c 'from homeassistant.const import __version__; print("Home Assistant", __version__)'
# One process per file, a few at a time. Fails if any of them fails.
printf '%s\n' tests/test_*.py | xargs -P "${FLOOR_JOBS:-3}" -I{} \
  "$ENV/bin/python" -m pytest -q -p no:cacheprovider --show-capture=no {}
