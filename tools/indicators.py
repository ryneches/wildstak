#!/usr/bin/env python3
"""Stamp status indicators onto rendered card PNGs.

Runs after the cards are rendered and before the manifest is written (see
the Makefile), so an indicator is ordinary card pixels: the manifest hash
changes when one appears or clears, and the device needs nothing.

Indicators:
  battery  A low-battery icon in the upper-left corner of every card, shown
           at or below [indicators] battery_show_at (default 20%) and
           cleared at or above battery_clear_at (default 25%). In between,
           the previous decision stands, so jitter around the threshold
           doesn't flicker the icon (and re-download every card).

The on/off state is kept in a small JSON file between runs (--state). When
Home Assistant is unreachable or the battery reading is unavailable (it
expires 3 h after the device's last sync), the previous decision stands.

With no [indicators] table in config.toml this does nothing.

Usage:
  indicators.py --config CONFIG.toml --key-file KEY_FILE --state STATE.json CARD.png...
"""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

import requests
from PIL import Image, ImageColor, ImageDraw

# Battery icon, in display pixels: body outline, bump on the right, the left
# fifth of the inside filled. A white margin behind it keeps it readable on
# any card content.
ICON_X, ICON_Y = 8, 8
BODY_W, BODY_H = 34, 18
LINE = 2
BUMP_W, BUMP_H = 4, 8
MARGIN = 3


def draw_battery_icon(img: Image.Image) -> None:
    black = ImageColor.getcolor("black", img.mode)
    white = ImageColor.getcolor("white", img.mode)
    d = ImageDraw.Draw(img)
    x0, y0 = ICON_X, ICON_Y
    x1, y1 = x0 + BODY_W - 1, y0 + BODY_H - 1
    bump_y0 = y0 + (BODY_H - BUMP_H) // 2
    d.rectangle(
        (x0 - MARGIN, y0 - MARGIN, x1 + BUMP_W + MARGIN, y1 + MARGIN), fill=white
    )
    d.rectangle((x0, y0, x1, y1), outline=black, width=LINE)
    d.rectangle((x1 + 1, bump_y0, x1 + BUMP_W, bump_y0 + BUMP_H - 1), fill=black)
    inner_x0, inner_y0 = x0 + LINE + 1, y0 + LINE + 1
    inner_w = BODY_W - 2 * (LINE + 1)
    d.rectangle(
        (inner_x0, inner_y0, inner_x0 + max(1, inner_w // 5) - 1, y1 - LINE - 1),
        fill=black,
    )


def read_battery(ha_url: str, key_file: Path, entity: str) -> float | None:
    """The entity's state as a number, or None if HA or the reading is unavailable."""
    try:
        r = requests.get(
            f"{ha_url}/api/states/{entity}",
            headers={"Authorization": f"Bearer {key_file.read_text().strip()}"},
            timeout=15,
        )
        r.raise_for_status()
        return float(r.json()["state"])
    except (requests.RequestException, KeyError, ValueError) as e:
        print(f"indicators: no battery reading from {entity} ({e})", file=sys.stderr)
        return None


def battery_low(level: float | None, was_low: bool, show_at: float, clear_at: float) -> bool:
    if level is None:
        return was_low
    if level <= show_at:
        return True
    if level >= clear_at:
        return False
    return was_low


def main() -> int:
    p = argparse.ArgumentParser(description="Stamp status indicators onto rendered card PNGs.")
    p.add_argument("--config", type=Path, required=True)
    p.add_argument("--ha-url", default=None, help="Override config's [global] ha_url")
    p.add_argument("--key-file", type=Path, default=None, help="Override config's [global] key_file")
    p.add_argument("--state", type=Path, required=True, help="JSON file kept between runs")
    p.add_argument("cards", nargs="*", type=Path)
    args = p.parse_args()

    with open(args.config, "rb") as f:
        raw = tomllib.load(f)
    ind = raw.get("indicators")
    if not ind or "battery_entity" not in ind:
        return 0
    g = raw["global"]
    ha_url = (args.ha_url or g["ha_url"]).rstrip("/")
    key_file = args.key_file or (args.config.parent / g["key_file"])

    state = {}
    if args.state.is_file():
        state = json.loads(args.state.read_text())
    was_low = bool(state.get("battery_low", False))

    level = read_battery(ha_url, key_file, ind["battery_entity"])
    low = battery_low(
        level, was_low, ind.get("battery_show_at", 20), ind.get("battery_clear_at", 25)
    )
    if low != was_low:
        print(f"indicators: battery icon {'on' if low else 'off'} (level {level})")

    args.state.parent.mkdir(parents=True, exist_ok=True)
    args.state.write_text(json.dumps({"battery_low": low, "battery_level": level}) + "\n")

    if low:
        for card in args.cards:
            with Image.open(card) as im:
                img = im.copy()
            draw_battery_icon(img)
            img.save(card)
    return 0


if __name__ == "__main__":
    sys.exit(main())
