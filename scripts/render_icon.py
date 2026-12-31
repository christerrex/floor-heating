"""Render the icon of the integration from docs/images/icon.svg.

Run from the project folder: uv run --no-project --with resvg-py scripts/render_icon.py
"""

from pathlib import Path

import resvg_py

ROOT = Path(__file__).parents[1]
BRAND = ROOT / "custom_components" / "smart_floor_heating" / "brand"

svg = (ROOT / "docs" / "images" / "icon.svg").read_text("utf-8")
BRAND.mkdir(exist_ok=True)
for name, size in (("icon.png", 256), ("icon@2x.png", 512)):
    image = resvg_py.svg_to_bytes(svg_string=svg, width=size, height=size)
    (BRAND / name).write_bytes(bytes(image))
