#!/usr/bin/env python3
from __future__ import annotations

import argparse
import datetime
import json
import math
import os
import random
import re
import shutil
import sys
import time
from dataclasses import dataclass
from typing import Any, Callable

W = 38  # Inner width (40 columns total with borders)
H = 14  # Inner animation canvas height
FRAME_W = W + 2  # 40 columns
FRAME_H = H + 4  # top + 14 canvas + bottom + 1 blank + 1 caption = 18 rows

RGB = tuple[int, int, int]

# ANSI fallbacks
RESET = "\033[0m"
ANSI16 = {
    "dim": "\033[2m",
    "cyan": "\033[96m",
    "yellow": "\033[93m",
    "green": "\033[92m",
    "magenta": "\033[95m",
    "red": "\033[91m",
    "white": "\033[97m",
    "blue": "\033[94m",
    "bold_cyan": "\033[1;96m",
    "bold_yellow": "\033[1;93m",
    "bold_green": "\033[1;92m",
    "bold_magenta": "\033[1;95m",
    "bold_red": "\033[1;91m",
    "bold_white": "\033[1;97m",
}

TRUECOLOR_TOKENS: dict[str, tuple[RGB, bool]] = {
    "dim": ((124, 138, 164), False),
    "cyan": ((80, 212, 238), False),
    "yellow": ((250, 212, 96), False),
    "green": ((104, 224, 150), False),
    "magenta": ((230, 128, 240), False),
    "red": ((248, 108, 104), False),
    "white": ((228, 234, 244), False),
    "blue": ((90, 156, 248), False),
    "bold_cyan": ((96, 232, 255), True),
    "bold_yellow": ((255, 228, 108), True),
    "bold_green": ((118, 244, 164), True),
    "bold_magenta": ((246, 142, 255), True),
    "bold_red": ((255, 118, 112), True),
    "bold_white": ((255, 255, 255), True),
}

# Full 0-9 glyphs (5x5 each) so any --target-year renders cleanly
BIG = {
    "0": [" ### ", "#   #", "#   #", "#   #", " ### "],
    "1": ["  #  ", " ##  ", "  #  ", "  #  ", " ### "],
    "2": [" ### ", "#   #", "  ## ", " #   ", "#####"],
    "3": ["#### ", "    #", " ### ", "    #", "#### "],
    "4": ["#  # ", "#  # ", "#####", "   # ", "   # "],
    "5": ["#####", "#    ", "#### ", "    #", "#### "],
    "6": [" ### ", "#    ", "#### ", "#   #", " ### "],
    "7": ["#####", "   # ", "  #  ", " #   ", " #   "],
    "8": [" ### ", "#   #", " ### ", "#   #", " ### "],
    "9": [" ### ", "#   #", " ####", "    #", " ### "],
}


def clamp01(t: float) -> float:
    return 0.0 if t < 0.0 else (1.0 if t > 1.0 else t)


def lerp_rgb(c1: RGB, c2: RGB, t: float) -> RGB:
    t = clamp01(t)
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def sample_gradient(stops: tuple[RGB, ...], t: float) -> RGB:
    if not stops:
        return (255, 255, 255)
    if len(stops) == 1:
        return stops[0]
    t = clamp01(t)
    scaled = t * (len(stops) - 1)
    idx = min(len(stops) - 2, int(scaled))
    local_t = scaled - idx
    return lerp_rgb(stops[idx], stops[idx + 1], local_t)


class ColorEngine:
    def __init__(self, mode: str) -> None:
        self.mode = mode  # "none" | "ansi16" | "truecolor"

    @property
    def use_color(self) -> bool:
        return self.mode != "none"

    @property
    def is_truecolor(self) -> bool:
        return self.mode == "truecolor"

    def token(self, name: str) -> str:
        if self.mode == "none":
            return ""
        if self.mode == "truecolor" and name in TRUECOLOR_TOKENS:
            rgb, bold = TRUECOLOR_TOKENS[name]
            return self.fg_rgb(rgb, bold=bold, fallback=name)
        return ANSI16.get(name, "")

    def fg_rgb(self, rgb: RGB, bold: bool = False, fallback: str = "white") -> str:
        if self.mode == "none":
            return ""
        if self.mode == "truecolor":
            prefix = "1;" if bold else ""
            return f"\033[{prefix}38;2;{rgb[0]};{rgb[1]};{rgb[2]}m"
        return ANSI16.get(fallback, "")

    def bg_rgb(self, rgb: RGB) -> str:
        if self.mode == "truecolor":
            return f"\033[48;2;{rgb[0]};{rgb[1]};{rgb[2]}m"
        return ""

    def grad_fg(self, c1: RGB, c2: RGB, t: float, bold: bool = False, fallback: str = "cyan") -> str:
        return self.fg_rgb(lerp_rgb(c1, c2, t), bold=bold, fallback=fallback)

    def multi_grad_fg(
        self, stops: tuple[RGB, ...], t: float, bold: bool = False, fallback: str = "yellow"
    ) -> str:
        return self.fg_rgb(sample_gradient(stops, t), bold=bold, fallback=fallback)


@dataclass(frozen=True)
class BuildingSpec:
    x: int
    width: int
    height: int
    # Each tuple is (dx_from_building_x, dy_from_roof_y)
    window_offsets: tuple[tuple[int, int], ...]
    window_char: str = "o"

    def to_dict(self) -> dict[str, Any]:
        return {
            "x": self.x,
            "width": self.width,
            "height": self.height,
            "window_offsets": [list(off) for off in self.window_offsets],
            "window_char": self.window_char,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BuildingSpec:
        offs = tuple((int(pair[0]), int(pair[1])) for pair in data.get("window_offsets", []))
        return cls(
            x=int(data["x"]),
            width=int(data["width"]),
            height=int(data["height"]),
            window_offsets=offs,
            window_char=str(data.get("window_char", "o"))[:1] or "o",
        )


@dataclass(frozen=True)
class ThemeConfig:
    name: str
    border_start: RGB
    border_end: RGB
    scene_borders: tuple[tuple[RGB, RGB], ...]
    scene_sky: tuple[tuple[RGB, RGB], ...]
    digit_gradient: tuple[RGB, ...]
    fire_palette_rgb: tuple[RGB, ...]
    spark_colors: tuple[RGB, RGB]
    rocket_tip: RGB
    rocket_year: RGB
    window_glow: tuple[RGB, RGB]
    earth_ocean: tuple[RGB, RGB]
    earth_land: tuple[RGB, RGB]
    lunar_shade: tuple[RGB, RGB]
    beats: dict[str, tuple[tuple[int, str], ...]]
    closing_loop_beats: tuple[tuple[int, str], ...]
    buildings: tuple[BuildingSpec, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "border_start": list(self.border_start),
            "border_end": list(self.border_end),
            "scene_borders": [[list(a), list(b)] for a, b in self.scene_borders],
            "scene_sky": [[list(a), list(b)] for a, b in self.scene_sky],
            "digit_gradient": [list(c) for c in self.digit_gradient],
            "fire_palette_rgb": [list(c) for c in self.fire_palette_rgb],
            "spark_colors": [list(self.spark_colors[0]), list(self.spark_colors[1])],
            "rocket_tip": list(self.rocket_tip),
            "rocket_year": list(self.rocket_year),
            "window_glow": [list(self.window_glow[0]), list(self.window_glow[1])],
            "earth_ocean": [list(self.earth_ocean[0]), list(self.earth_ocean[1])],
            "earth_land": [list(self.earth_land[0]), list(self.earth_land[1])],
            "lunar_shade": [list(self.lunar_shade[0]), list(self.lunar_shade[1])],
            "beats": {k: [[f, txt] for f, txt in v] for k, v in self.beats.items()},
            "closing_loop_beats": [[f, txt] for f, txt in self.closing_loop_beats],
            "buildings": [b.to_dict() for b in self.buildings],
        }


def _rgb(val: Any, fallback: RGB) -> RGB:
    if isinstance(val, (list, tuple)) and len(val) == 3:
        return tuple(max(0, min(255, int(c))) for c in val)  # type: ignore[return-value]
    return fallback


def _rgb_pair(val: Any, fallback: tuple[RGB, RGB]) -> tuple[RGB, RGB]:
    if isinstance(val, list) and len(val) == 2:
        return (_rgb(val[0], fallback[0]), _rgb(val[1], fallback[1]))
    return fallback


def _parse_beats(raw: Any, fallback: tuple[tuple[int, str], ...]) -> tuple[tuple[int, str], ...]:
    if not isinstance(raw, list) or not raw:
        return fallback
    parsed = sorted(
        (int(item[0]), str(item[1]))
        for item in raw
        if isinstance(item, (list, tuple)) and len(item) == 2
    )
    return tuple(parsed) if parsed else fallback


def _upgrade_scene_pairs(raw: Any, base: tuple[tuple[RGB, RGB], ...]) -> tuple[tuple[RGB, RGB], ...]:
    """Accept 6-scene lists or legacy 5-scene lists while keeping default Moon colors."""
    if not isinstance(raw, list) or len(raw) not in (5, 6):
        return base
    if len(raw) == 6:
        return tuple((_rgb(pair[0], base[i][0]), _rgb(pair[1], base[i][1])) for i, pair in enumerate(raw))
    return (
        (_rgb(raw[0][0], base[0][0]), _rgb(raw[0][1], base[0][1])),
        (_rgb(raw[1][0], base[1][0]), _rgb(raw[1][1], base[1][1])),
        (_rgb(raw[2][0], base[2][0]), _rgb(raw[2][1], base[2][1])),
        (_rgb(raw[3][0], base[3][0]), _rgb(raw[3][1], base[3][1])),
        base[4],
        (_rgb(raw[4][0], base[5][0]), _rgb(raw[4][1], base[5][1])),
    )


def apply_theme_overrides(base: ThemeConfig, data: dict[str, Any]) -> ThemeConfig:
    if not isinstance(data, dict):
        raise ValueError("JSON root must be an object ({...})")

    border_start = _rgb(data.get("border_start"), base.border_start)
    border_end = _rgb(data.get("border_end"), base.border_end)
    scene_borders = _upgrade_scene_pairs(data.get("scene_borders"), base.scene_borders)
    if (
        (border_start != base.border_start or border_end != base.border_end)
        and scene_borders == base.scene_borders
    ):
        scene_borders = tuple((border_start, border_end) for _ in scene_borders)

    digit_gradient = base.digit_gradient
    if isinstance(data.get("digit_gradient"), list) and data["digit_gradient"]:
        digit_gradient = tuple(_rgb(c, (255, 255, 255)) for c in data["digit_gradient"])

    fire_palette = base.fire_palette_rgb
    if isinstance(data.get("fire_palette_rgb"), list) and data["fire_palette_rgb"]:
        fire_palette = tuple(_rgb(c, (255, 224, 102)) for c in data["fire_palette_rgb"])

    beats = dict(base.beats)
    if isinstance(data.get("beats"), dict):
        for key in ("desk", "walk", "liftoff", "crossing", "moon", "arrival"):
            if key in data["beats"]:
                beats[key] = _parse_beats(data["beats"][key], base.beats[key])

    buildings = base.buildings
    if isinstance(data.get("buildings"), list) and data["buildings"]:
        buildings = tuple(BuildingSpec.from_dict(b) for b in data["buildings"])

    return ThemeConfig(
        name=str(data.get("name", base.name)),
        border_start=border_start,
        border_end=border_end,
        scene_borders=scene_borders,
        scene_sky=_upgrade_scene_pairs(data.get("scene_sky"), base.scene_sky),
        digit_gradient=digit_gradient,
        fire_palette_rgb=fire_palette,
        spark_colors=_rgb_pair(data.get("spark_colors"), base.spark_colors),
        rocket_tip=_rgb(data.get("rocket_tip"), base.rocket_tip),
        rocket_year=_rgb(data.get("rocket_year"), base.rocket_year),
        window_glow=_rgb_pair(data.get("window_glow"), base.window_glow),
        earth_ocean=_rgb_pair(data.get("earth_ocean"), base.earth_ocean),
        earth_land=_rgb_pair(data.get("earth_land"), base.earth_land),
        lunar_shade=_rgb_pair(data.get("lunar_shade"), base.lunar_shade),
        beats=beats,
        closing_loop_beats=_parse_beats(data.get("closing_loop_beats"), base.closing_loop_beats),
        buildings=buildings,
    )


DEFAULT_BEATS: dict[str, tuple[tuple[int, str], ...]] = {
    "desk": (
        (0, "The last night of {prev_year}."),
        (18, "Put down what no longer fits."),
        (36, "Keep only what kept you warm."),
        (54, "Outside, the moon waits."),
    ),
    "walk": (
        (0, "Every step leaves {prev_year} behind."),
        (22, "The wind tries to put it out."),
        (40, "Hold it close. Walk on."),
        (58, "One light, safely inside."),
    ),
    "liftoff": (
        (0, "Three. Breathe in."),
        (11, "Two. Let the noise fall away."),
        (22, "One."),
        (33, ""),
        (38, "Up, past the last cloud."),
    ),
    "crossing": (
        (0, "Far above the noise..."),
        (26, "Engines quiet."),
        (40, "Just stars, and room to breathe."),
        (56, "The moon pulls close."),
    ),
    "moon": (
        (0, "All alone on the moon."),
        (24, ""),
        (36, "No sound. Just a turning world."),
        (64, ""),
        (76, "Everyone you love fits right there."),
        (100, "Send one small light back home."),
    ),
    "arrival": (
        (0, "Down on Earth, someone looks up."),
        (22, "One by one, the windows wake."),
        (46, "A brand new year begins."),
        (68, "Begin gently."),
    ),
}

DEFAULT_CLOSING_BEATS: tuple[tuple[int, str], ...] = (
    (0, "Begin gently."),
    (36, "Carry only what matters."),
)

# Relative window offsets: (dx from building.x, dy from roof_y)
DEFAULT_BUILDINGS: tuple[BuildingSpec, ...] = (
    BuildingSpec(1, 5, 2, ((2, 1),), "o"),
    BuildingSpec(7, 4, 3, ((2, 1), (1, 2)), "."),
    BuildingSpec(12, 6, 2, ((2, 1), (4, 1)), "o"),
    BuildingSpec(21, 5, 3, ((2, 1), (1, 2)), "."),
    BuildingSpec(27, 4, 2, ((2, 1),), "o"),
    BuildingSpec(32, 5, 3, ((2, 1), (1, 2)), "."),
)

THEMES: dict[str, ThemeConfig] = {
    "midnight": ThemeConfig(
        name="midnight",
        border_start=(56, 189, 248),
        border_end=(250, 204, 21),
        scene_borders=(
            ((58, 92, 148), (112, 152, 202)),
            ((68, 114, 184), (156, 128, 212)),
            ((234, 134, 62), (248, 202, 84)),
            ((52, 144, 204), (138, 124, 218)),
            ((94, 112, 146), (176, 198, 224)),
            ((56, 189, 248), (251, 191, 36)),
        ),
        scene_sky=(
            ((6, 10, 22), (16, 22, 38)),
            ((6, 12, 26), (16, 24, 44)),
            ((8, 12, 26), (34, 20, 22)),
            ((3, 6, 16), (10, 14, 30)),
            ((2, 4, 10), (7, 11, 22)),
            ((10, 14, 32), (38, 26, 46)),
        ),
        digit_gradient=(
            (254, 240, 138),
            (56, 189, 248),
            (110, 231, 183),
            (232, 121, 249),
        ),
        fire_palette_rgb=(
            (253, 224, 71),
            (56, 189, 248),
            (232, 121, 249),
            (74, 222, 128),
            (248, 250, 252),
        ),
        spark_colors=((255, 251, 214), (251, 191, 36)),
        rocket_tip=(248, 113, 113),
        rocket_year=(103, 232, 249),
        window_glow=((255, 238, 150), (251, 182, 58)),
        earth_ocean=((18, 56, 128), (78, 186, 252)),
        earth_land=((46, 108, 72), (138, 204, 126)),
        lunar_shade=((88, 98, 118), (186, 196, 214)),
        beats=DEFAULT_BEATS,
        closing_loop_beats=DEFAULT_CLOSING_BEATS,
        buildings=DEFAULT_BUILDINGS,
    ),
    "dawn": ThemeConfig(
        name="dawn",
        border_start=(244, 114, 182),
        border_end=(251, 191, 36),
        scene_borders=(
            ((120, 96, 168), (210, 118, 168)),
            ((112, 124, 204), (228, 140, 88)),
            ((249, 115, 22), (253, 224, 71)),
            ((164, 118, 214), (246, 178, 84)),
            ((118, 112, 148), (208, 196, 214)),
            ((244, 114, 182), (253, 224, 71)),
        ),
        scene_sky=(
            ((14, 10, 26), (34, 18, 34)),
            ((16, 12, 30), (38, 22, 36)),
            ((18, 12, 28), (48, 24, 22)),
            ((8, 8, 22), (24, 14, 34)),
            ((4, 4, 12), (12, 10, 24)),
            ((20, 14, 36), (62, 32, 42)),
        ),
        digit_gradient=(
            (253, 224, 71),
            (251, 146, 60),
            (244, 114, 182),
            (196, 181, 253),
        ),
        fire_palette_rgb=(
            (253, 224, 71),
            (251, 146, 60),
            (244, 114, 182),
            (254, 215, 170),
            (255, 255, 255),
        ),
        spark_colors=((255, 247, 210), (251, 146, 60)),
        rocket_tip=(244, 114, 182),
        rocket_year=(253, 224, 71),
        window_glow=((255, 228, 140), (251, 146, 60)),
        earth_ocean=((24, 62, 138), (92, 194, 250)),
        earth_land=((56, 112, 76), (168, 206, 124)),
        lunar_shade=((102, 98, 116), (206, 196, 208)),
        beats=DEFAULT_BEATS,
        closing_loop_beats=DEFAULT_CLOSING_BEATS,
        buildings=(
            BuildingSpec(1, 6, 3, ((2, 1), (3, 2)), "."),
            BuildingSpec(8, 5, 2, ((2, 1),), "o"),
            BuildingSpec(14, 5, 3, ((2, 1), (3, 2)), "o"),
            BuildingSpec(22, 4, 2, ((1, 1),), "."),
            BuildingSpec(27, 5, 3, ((2, 1), (3, 1)), "o"),
            BuildingSpec(33, 4, 2, ((2, 1),), "."),
        ),
    ),
    "cyber": ThemeConfig(
        name="cyber",
        border_start=(34, 211, 238),
        border_end=(232, 121, 249),
        scene_borders=(
            ((34, 188, 216), (112, 124, 224)),
            ((34, 211, 238), (212, 118, 236)),
            ((52, 211, 153), (34, 211, 238)),
            ((112, 132, 238), (218, 118, 244)),
            ((78, 118, 158), (156, 212, 236)),
            ((34, 211, 238), (163, 230, 53)),
        ),
        scene_sky=(
            ((4, 12, 20), (8, 22, 34)),
            ((4, 12, 24), (16, 12, 36)),
            ((4, 14, 22), (24, 14, 34)),
            ((3, 8, 18), (14, 8, 30)),
            ((2, 6, 14), (8, 12, 24)),
            ((6, 14, 26), (26, 12, 38)),
        ),
        digit_gradient=(
            (34, 211, 238),
            (163, 230, 53),
            (232, 121, 249),
            (56, 189, 248),
        ),
        fire_palette_rgb=(
            (34, 211, 238),
            (232, 121, 249),
            (163, 230, 53),
            (129, 140, 248),
            (255, 255, 255),
        ),
        spark_colors=((224, 255, 255), (163, 230, 53)),
        rocket_tip=(232, 121, 249),
        rocket_year=(163, 230, 53),
        window_glow=((34, 211, 238), (232, 121, 249)),
        earth_ocean=((12, 66, 138), (56, 224, 248)),
        earth_land=((42, 122, 88), (163, 230, 124)),
        lunar_shade=((72, 96, 122), (168, 198, 222)),
        beats=DEFAULT_BEATS,
        closing_loop_beats=DEFAULT_CLOSING_BEATS,
        buildings=(
            BuildingSpec(1, 4, 3, ((1, 1), (2, 2)), "o"),
            BuildingSpec(6, 6, 2, ((2, 1), (4, 1)), "."),
            BuildingSpec(13, 5, 3, ((2, 1), (1, 2)), "o"),
            BuildingSpec(20, 6, 2, ((2, 1), (3, 1)), "."),
            BuildingSpec(27, 4, 3, ((1, 1), (2, 2)), "o"),
            BuildingSpec(32, 5, 2, ((2, 1),), "."),
        ),
    ),
}

FIRE_ANSI_FALLBACK = ["bold_yellow", "bold_cyan", "bold_magenta", "bold_green", "bold_white"]


@dataclass
class AppContext:
    theme: ThemeConfig
    colors: ColorEngine
    target_year: int
    prev_year: int
    target_str: str
    prev_str: str
    target_yy: str
    prev_yy: str
    tzinfo: datetime.tzinfo
    target_dt: datetime.datetime
    speed: float
    show_captions: bool
    rocket_rows: tuple[str, ...]


class TermState:
    def __init__(self, center: bool) -> None:
        self.center = center
        self.last_size: tuple[int, int] = (0, 0)
        self.first_draw = True


def parse_tz(tz_arg: str) -> datetime.tzinfo:
    raw = (tz_arg or "auto").strip()
    if raw.lower() == "auto":
        local_now = datetime.datetime.now().astimezone()
        return local_now.tzinfo or datetime.timezone.utc

    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", raw, flags=re.IGNORECASE)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        minutes = int(m.group(3) or "0")
        if hours <= 23 and minutes <= 59:
            return datetime.timezone(datetime.timedelta(hours=hours, minutes=minutes) * sign)
        raise ValueError(f"Invalid timezone offset: {tz_arg}")

    if raw.upper() in ("UTC", "GMT", "Z"):
        return datetime.timezone.utc

    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(raw)
    except Exception as exc:
        raise ValueError(
            f"Unknown timezone '{tz_arg}' (try +08:00, UTC, or install tzdata for IANA names): {exc}"
        ) from exc


def detect_color_mode(args: argparse.Namespace) -> str:
    if args.no_color:
        return "none"
    if args.truecolor:
        return "truecolor"
    if args.basic_color:
        return "ansi16"
    if os.environ.get("NO_COLOR") or os.environ.get("TERM") == "dumb":
        return "none"
    ct = os.environ.get("COLORTERM", "").lower()
    if "truecolor" in ct or "24bit" in ct:
        return "truecolor"
    return "ansi16"


def fmt_text(template: str, ctx: AppContext) -> str:
    return (
        template.replace("{target_year}", ctx.target_str)
        .replace("{prev_year}", ctx.prev_str)
        .replace("{target_yy}", ctx.target_yy)
        .replace("{prev_yy}", ctx.prev_yy)
    )


def fmt_beats(beats: tuple[tuple[int, str], ...], ctx: AppContext) -> tuple[tuple[int, str], ...]:
    return tuple((frame, fmt_text(text, ctx)) for frame, text in beats)


def new_grid() -> list[list[tuple[str, str]]]:
    return [[(" ", "") for _ in range(W)] for _ in range(H)]


def put(grid: list[list[tuple[str, str]]], x: int, y: int, ch: str, col: str = "") -> None:
    if 0 <= x < W and 0 <= y < H:
        grid[y][x] = (ch, col)


def put_str(grid: list[list[tuple[str, str]]], x: int, y: int, text: str, col: str = "") -> None:
    for i, ch in enumerate(text):
        put(grid, x + i, y, ch, col)


def put_center(grid: list[list[tuple[str, str]]], y: int, text: str, col: str = "", pad: int = 0) -> None:
    x = (W - len(text)) // 2
    if pad > 0:
        put_str(grid, x - pad, y, " " * (len(text) + pad * 2), "")
    put_str(grid, x, y, text, col)


def draw_big(
    grid: list[list[tuple[str, str]]],
    text: str,
    x: int,
    y: int,
    col: str,
    gap: int = 1,
    max_rows: int = 5,
    color_fn: Callable[[int, int, int, int], str] | None = None,
) -> None:
    cursor = x
    for idx, ch in enumerate(text):
        glyph = BIG.get(ch, BIG["0"])
        for r in range(min(max_rows, len(glyph))):
            for c, px in enumerate(glyph[r]):
                if px != " ":
                    px_col = color_fn(cursor + c, y + r, r, idx) if color_fn else col
                    put(grid, cursor + c, y + r, px, px_col)
        cursor += 5 + gap


def draw_spark(
    grid: list[list[tuple[str, str]]],
    x: int,
    y: int,
    tick: int,
    ctx: AppContext,
    bright: bool = True,
) -> None:
    c_core, c_pulse = ctx.theme.spark_colors
    if bright:
        ch = "*" if (tick // 2) % 2 == 0 else "+"
        col = ctx.colors.fg_rgb(
            c_core if tick % 2 == 0 else c_pulse,
            bold=True,
            fallback="bold_yellow" if tick % 2 == 0 else "bold_white",
        )
    else:
        ch = "." if tick % 3 == 0 else "+"
        col = ctx.colors.fg_rgb(c_pulse, bold=False, fallback="yellow" if tick % 2 == 0 else "dim")
    put(grid, x, y, ch, col)


def draw_traveler(
    grid: list[list[tuple[str, str]]],
    tx: int,
    base_y: int,
    ctx: AppContext,
    stride: int = 0,
    holding_spark: bool = True,
    shielding: bool = False,
    looking_up: bool = False,
    tick: int = 0,
    climb: bool = False,
    facing: int = 1,
) -> None:
    head_y = base_y - 2
    body_y = base_y - 1
    legs_y = base_y
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")

    if climb:
        put(grid, tx, head_y, "o", bwhite)
        put_str(grid, tx - 1, body_y, "/|/", white)
        put_str(grid, tx - 1, legs_y, " / ", white)
        return

    if looking_up:
        put(grid, tx, head_y, "o", bwhite)
        if holding_spark:
            if facing >= 0:
                put_str(grid, tx - 1, body_y, "/|-", white)
                draw_spark(grid, tx + 2, body_y, tick, ctx, bright=True)
            else:
                put_str(grid, tx - 1, body_y, "-|\\", white)
                draw_spark(grid, tx - 2, body_y, tick, ctx, bright=True)
        else:
            put_str(grid, tx - 1, body_y, "/|\\", white)
        put(grid, tx - 1, legs_y, "/", white)
        put(grid, tx + 1, legs_y, "\\", white)
        return

    if shielding:
        put(grid, tx, head_y, "o", bwhite)
        put_str(grid, tx - 1, body_y, "/|)", white)
        put(grid, tx - 1, legs_y, "/", white)
        put(grid, tx + 1, legs_y, "\\", white)
        if holding_spark:
            draw_spark(grid, tx + 1, head_y, tick, ctx, bright=(tick % 4 != 0))
        return

    put(grid, tx, head_y, "o", bwhite)
    if holding_spark:
        if facing >= 0:
            put_str(grid, tx - 1, body_y, "/|-", white)
            draw_spark(grid, tx + 2, body_y, tick, ctx, bright=True)
        else:
            put_str(grid, tx - 1, body_y, "-|\\", white)
            draw_spark(grid, tx - 2, body_y, tick, ctx, bright=True)
    else:
        put_str(grid, tx - 1, body_y, "/|\\", white)

    s = stride % 3
    if s == 0:
        put(grid, tx - 1, legs_y, "/", white)
        put(grid, tx + 1, legs_y, "\\", white)
    elif s == 1:
        put(grid, tx, legs_y, "|", white)
    else:
        put(grid, tx - 1, legs_y, "/", white)
        put(grid, tx, legs_y, "|", white)


def draw_rocket(
    grid: list[list[tuple[str, str]]],
    rx: int,
    ry: int,
    ctx: AppContext,
    tick: int = 0,
    plume_to: int | None = None,
    rumble: bool = False,
    lit: bool = False,
) -> None:
    colors = ctx.colors
    c_core, c_pulse = ctx.theme.spark_colors
    tip_col = colors.fg_rgb(ctx.theme.rocket_tip, bold=True, fallback="bold_red")
    year_col = colors.fg_rgb(ctx.theme.rocket_year, bold=True, fallback="bold_cyan")
    yellow = colors.token("yellow")
    white = colors.token("white")
    dim = colors.token("dim")

    for r, row in enumerate(ctx.rocket_rows):
        for c, ch in enumerate(row):
            if ch == " ":
                continue
            if r == 2 and ch == ".":
                if lit:
                    sc = colors.fg_rgb(
                        c_core if tick % 2 == 0 else c_pulse,
                        bold=True,
                        fallback="bold_yellow" if tick % 2 == 0 else "bold_white",
                    )
                    put(grid, rx - 2 + c, ry + r, "*", sc)
                else:
                    put(grid, rx - 2 + c, ry + r, ".", dim)
                continue
            if r == 0:
                col = tip_col
            elif r in (3, 4) and c == 2:
                col = year_col
            elif r == 5:
                col = yellow
            else:
                col = white
            put(grid, rx - 2 + c, ry + r, ch, col)

    if rumble and plume_to is None:
        sparks = ["*v*", ":*:", "v*v", ".*."]
        s = sparks[tick % len(sparks)]
        put_str(
            grid,
            rx - 1,
            ry + 6,
            s,
            colors.grad_fg(
                (253, 224, 71),
                (248, 113, 113),
                tick % 2,
                bold=True,
                fallback="bold_yellow" if tick % 2 == 0 else "bold_red",
            ),
        )

    if plume_to is not None:
        start_y = max(0, ry + 6)
        end_y = min(H - 1, plume_to)
        span = max(1, end_y - (ry + 6))
        plume_stops = ((255, 255, 255), (253, 224, 71), (251, 146, 60), (220, 68, 68))
        for y in range(start_y, end_y + 1):
            dist = y - (ry + 6)
            t = dist / span
            if dist <= 1:
                put(grid, rx, y, "#" if tick % 2 == 0 else "V", colors.token("bold_white"))
                put(grid, rx - 1, y, "*", colors.multi_grad_fg(plume_stops, t, bold=True, fallback="bold_yellow"))
                put(grid, rx + 1, y, "*", colors.multi_grad_fg(plume_stops, t, bold=True, fallback="bold_yellow"))
            elif dist <= 4:
                put(grid, rx, y, "*" if (tick + y) % 2 == 0 else "|", colors.multi_grad_fg(plume_stops, t, bold=True, fallback="bold_yellow"))
                if (tick + y) % 2 == 0:
                    put(grid, rx - 1, y, ":", colors.multi_grad_fg(plume_stops, min(1.0, t + 0.2), bold=True, fallback="bold_red"))
                    put(grid, rx + 1, y, ":", colors.multi_grad_fg(plume_stops, min(1.0, t + 0.2), bold=True, fallback="bold_red"))
            else:
                ch = random.choice([".", ":", "'"])
                ox = random.choice([-2, -1, 0, 1, 2])
                put(grid, rx + ox, y, ch, dim if ch == "'" else colors.multi_grad_fg(plume_stops, t, fallback="yellow"))


def _earth_continent(lon: float, lat: float) -> float:
    """Smooth procedural continent lobes evoking Earth's major land bands."""
    v = 0.0
    v += 1.05 * math.exp(-((math.sin((lon + 1.55) / 2.0) * 2.0) ** 2 / 0.22 + (lat - 0.35) ** 2 / 0.16))
    v += 0.90 * math.exp(-((math.sin((lon + 1.15) / 2.0) * 2.0) ** 2 / 0.12 + (lat + 0.38) ** 2 / 0.22))
    v += 1.02 * math.exp(-((math.sin((lon - 0.35) / 2.0) * 2.0) ** 2 / 0.20 + (lat + 0.05) ** 2 / 0.22))
    v += 1.15 * math.exp(-((math.sin((lon - 1.35) / 2.0) * 2.0) ** 2 / 0.65 + (lat - 0.48) ** 2 / 0.15))
    v += 0.80 * math.exp(-((math.sin((lon - 2.35) / 2.0) * 2.0) ** 2 / 0.12 + (lat + 0.45) ** 2 / 0.08))
    v += 0.18 * math.sin(lon * 3.0 + lat * 2.0) + 0.10 * math.cos(lon * 5.0 - lat * 4.0)
    return v


def draw_rotating_earth(
    grid: list[list[tuple[str, str]]],
    cx: float,
    cy: float,
    rx: float,
    ry: float,
    phase: float,
    tick: int,
    ctx: AppContext,
) -> None:
    """Render a 3D-shaded rotating Earth with terminator, ice caps, clouds, and night city lights."""
    lx, ly, lz = -0.60, -0.32, 0.73
    ln = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / ln, ly / ln, lz / ln

    colors = ctx.colors
    ocean_lo, ocean_hi = ctx.theme.earth_ocean
    land_lo, land_hi = ctx.theme.earth_land
    city_hi, city_lo = ctx.theme.window_glow

    for y in range(H):
        for x in range(W):
            nx = (x - cx) / rx
            ny = (y - cy) / ry
            r2 = nx * nx + ny * ny
            if r2 > 1.0:
                continue

            nz = math.sqrt(max(0.0, 1.0 - r2))
            ndotl = nx * lx + ny * ly + nz * lz
            lon = (math.atan2(nx, nz) + phase + math.pi) % (2.0 * math.pi) - math.pi
            lat = math.asin(max(-1.0, min(1.0, ny)))

            land = _earth_continent(lon, lat) > 0.56
            ice = abs(lat) > 0.90 or (abs(lat) > 0.82 and math.sin(lon * 3.0) > 0.20)
            cloud = (
                math.sin(lon * 2.3 - phase * 0.42 + lat * 3.1)
                + 0.48 * math.cos(lon * 4.1 + lat * 2.2)
            ) > 1.24
            rim = r2 > 0.80

            if ndotl < -0.06:
                city_hash = math.sin(lon * 12.9 + lat * 17.3)
                if land and not ice and city_hash > 0.76:
                    glow_t = 0.15 if (tick + x + y) % 5 < 3 else 0.75
                    col = colors.grad_fg(city_hi, city_lo, glow_t, bold=(glow_t < 0.3), fallback="yellow")
                    put(grid, x, y, ".", col)
                else:
                    dark_rgb = lerp_rgb((10, 18, 38), ocean_lo, 0.25 if ndotl > -0.25 else 0.08)
                    ch = "." if ndotl > -0.32 or rim else " "
                    put(grid, x, y, ch, colors.fg_rgb(dark_rgb, fallback="dim"))
                continue

            shade = clamp01((ndotl + 0.06) / 1.06)

            if ice:
                ice_rgb = lerp_rgb((168, 194, 224), (255, 255, 255), shade)
                ch = "@" if shade > 0.55 else "="
                put(grid, x, y, ch, colors.fg_rgb(ice_rgb, bold=(shade > 0.7), fallback="bold_white" if shade > 0.55 else "white"))
            elif cloud and shade > 0.22:
                cld_rgb = lerp_rgb((148, 188, 224), (242, 248, 255), shade)
                ch = "~" if shade > 0.55 else "-"
                put(grid, x, y, ch, colors.fg_rgb(cld_rgb, bold=(shade > 0.75), fallback="white"))
            elif land:
                l_rgb = lerp_rgb(land_lo, land_hi, shade)
                if rim and shade > 0.35:
                    l_rgb = lerp_rgb(l_rgb, (132, 226, 255), 0.28)
                ch = "#" if shade > 0.64 else ("%" if shade > 0.34 else ":")
                put(grid, x, y, ch, colors.fg_rgb(l_rgb, bold=(shade > 0.72), fallback="bold_green" if shade > 0.64 else "green"))
            else:
                o_rgb = lerp_rgb(ocean_lo, ocean_hi, shade)
                if rim and shade > 0.3:
                    o_rgb = lerp_rgb(o_rgb, (166, 240, 255), 0.35)
                ch = "~" if shade > 0.56 else ("-" if shade > 0.25 else ".")
                put(grid, x, y, ch, colors.fg_rgb(o_rgb, bold=(shade > 0.78), fallback="bold_cyan" if shade > 0.62 else "blue"))


def draw_skyline(
    grid: list[list[tuple[str, str]]],
    buildings: tuple[BuildingSpec, ...],
    lit_phase: int,
    canvas_h: int,
    ctx: AppContext,
    tick: int,
) -> None:
    """Draw horizon skyline with window coordinates anchored relative to each roof_y."""
    dim = ctx.colors.token("dim")
    resolved_windows: list[tuple[int, int, str]] = []

    for b in buildings:
        if b.height <= 0 or b.width < 2:
            continue
        roof_y = canvas_h - b.height
        if roof_y < 0 or roof_y >= canvas_h:
            continue
        put_str(grid, b.x, roof_y, "_" * b.width, dim)
        for y in range(roof_y + 1, canvas_h):
            put(grid, b.x, y, "|", dim)
            put(grid, b.x + b.width - 1, y, "|", dim)

        for dx, dy_from_roof in b.window_offsets:
            wx = b.x + dx
            wy = roof_y + dy_from_roof
            if 0 < dx < b.width - 1 and 0 < dy_from_roof < b.height and 0 <= wx < W and 0 <= wy < canvas_h:
                resolved_windows.append((wx, wy, b.window_char))

    c_hi, c_lo = ctx.theme.window_glow
    for idx, (wx, wy, wch) in enumerate(resolved_windows):
        if lit_phase >= idx * 3:
            pulse = 0.0 if (tick + idx) % 4 < 2 else 0.75
            wcol = ctx.colors.grad_fg(
                c_hi,
                c_lo,
                pulse,
                bold=(pulse == 0.0),
                fallback="bold_yellow" if pulse == 0.0 else "yellow",
            )
            put(grid, wx, wy, wch, wcol)


def caption_line(frame: int, total: int, beats: tuple[tuple[int, str], ...]) -> str:
    active_idx = 0
    for i, (start_frame, _) in enumerate(beats):
        if frame >= start_frame:
            active_idx = i
    start_f, text = beats[active_idx]
    if not text:
        return " " * FRAME_W
    end_f = beats[active_idx + 1][0] if active_idx + 1 < len(beats) else total
    span = max(1, end_f - start_f)
    local_prog = (frame - start_f) / span
    reveal = min(1.0, local_prog / 0.36)
    shown_len = int(math.floor(len(text) * reveal))
    pad_left = max(0, (FRAME_W - len(text)) // 2)
    return (" " * pad_left + text[:shown_len])[:FRAME_W].ljust(FRAME_W)


def year_status(ctx: AppContext) -> tuple[bool, str]:
    now = datetime.datetime.now(tz=ctx.tzinfo)
    if now >= ctx.target_dt:
        return True, "HAPPY NEW YEAR"

    rem = max(0, int((ctx.target_dt - now).total_seconds()))
    days, r = divmod(rem, 86400)
    hrs, r = divmod(r, 3600)
    mins, secs = divmod(r, 60)
    return False, f"{days:02d}d {hrs:02d}h {mins:02d}m {secs:02d}s"


def wait_for_terminal(term: TermState, colors: ColorEngine, min_h: int) -> tuple[int, int, bool]:
    prompt_cleared_for: tuple[int, int] = (0, 0)
    while True:
        size = shutil.get_terminal_size(fallback=(FRAME_W, min_h))
        cols, rows = size.columns, size.lines
        if cols >= FRAME_W and rows >= min_h:
            resized = term.first_draw or (cols, rows) != term.last_size
            term.last_size = (cols, rows)
            term.first_draw = False
            return cols, rows, resized

        if (cols, rows) != prompt_cleared_for:
            sys.stdout.write(RESET + "\033[2J")
            prompt_cleared_for = (cols, rows)
            term.last_size = (0, 0)

        msg_lines = [
            "Resize terminal",
            f"Need >= {FRAME_W}x{min_h}",
            f"Now  :  {cols}x{rows}",
        ]
        visible = msg_lines[: max(1, rows)]
        start_row = max(1, (rows - len(visible)) // 2 + 1)
        out = []
        yellow = colors.token("bold_yellow")
        dim = colors.token("dim")
        for i, raw in enumerate(visible):
            clipped = raw[: max(1, cols)]
            pad_x = max(1, (cols - len(clipped)) // 2 + 1)
            style = yellow if i == 0 else dim
            out.append(f"\033[{start_row + i};{pad_x}H{style}{clipped}{RESET}")
        sys.stdout.write("".join(out))
        sys.stdout.flush()
        time.sleep(0.15)


def make_border(c1: RGB, c2: RGB, colors: ColorEngine) -> str:
    line = "+" + "-" * W + "+"
    if not colors.is_truecolor:
        return f"{colors.token('dim')}{line}{RESET}" if colors.use_color else line
    parts = []
    denom = max(1, len(line) - 1)
    for i, ch in enumerate(line):
        parts.append(colors.grad_fg(c1, c2, i / denom, fallback="dim") + ch)
    return "".join(parts) + RESET


def render_frame(
    grid: list[list[tuple[str, str]]],
    act_index: int,
    subtitle: str,
    ctx: AppContext,
    term: TermState,
    shake_x: int = 0,
    shake_y: int = 0,
    sky_override: tuple[RGB, RGB] | None = None,
) -> None:
    total_h = FRAME_H if ctx.show_captions else H + 2
    cols, rows, resized = wait_for_terminal(term, ctx.colors, total_h)
    colors = ctx.colors
    b1, b2 = ctx.theme.scene_borders[act_index % len(ctx.theme.scene_borders)]
    sky_top, sky_bot = sky_override or ctx.theme.scene_sky[act_index % len(ctx.theme.scene_sky)]

    pad_x = ((cols - FRAME_W) // 2) if term.center else 0
    pad_y = ((rows - total_h) // 2) if term.center else 0
    col_pos = pad_x + 1
    row_start = pad_y + 1

    border_h = make_border(b1, b2, colors)
    left_pipe = f"{colors.fg_rgb(b1, fallback='dim')}|{RESET}" if colors.use_color else "|"
    right_pipe = f"{colors.fg_rgb(b2, fallback='dim')}|{RESET}" if colors.use_color else "|"

    lines = [border_h]
    for y in range(H):
        src_y = y - shake_y
        if not colors.use_color:
            row_chars = [
                grid[src_y][x - shake_x][0] if (0 <= x - shake_x < W and 0 <= src_y < H) else " "
                for x in range(W)
            ]
            lines.append("|" + "".join(row_chars) + "|")
            continue

        bg_esc = colors.bg_rgb(lerp_rgb(sky_top, sky_bot, y / max(1, H - 1)))
        parts: list[str] = [bg_esc] if bg_esc else []
        last_col = ""
        for x in range(W):
            src_x = x - shake_x
            if 0 <= src_x < W and 0 <= src_y < H:
                ch, col = grid[src_y][src_x]
            else:
                ch, col = " ", ""
            if col != last_col:
                parts.append(RESET + bg_esc + col)
                last_col = col
            parts.append(ch)
        lines.append(f"{left_pipe}{''.join(parts)}{RESET}{right_pipe}")

    lines.append(border_h)
    if ctx.show_captions:
        lines.append(" " * FRAME_W)
        sub = subtitle[:FRAME_W].ljust(FRAME_W)
        lines.append(f"{colors.token('white')}{sub}{RESET}" if colors.use_color else sub)

    buf = [RESET + "\033[2J"] if resized else []
    for i, line in enumerate(lines):
        buf.append(f"\033[{row_start + i};{col_pos}H{line}")
    sys.stdout.write("".join(buf))
    sys.stdout.flush()


def scene_desk(ctx: AppContext, term: TermState) -> None:
    """Act I: Quiet room on the last night of the year; the lamp dims as the moon calls."""
    total = 68
    snow = [(random.randint(0, 10), random.randint(0, 4)) for _ in range(7)]
    beats = fmt_beats(ctx.theme.beats["desk"], ctx)
    dim = ctx.colors.token("dim")
    yellow = ctx.colors.token("yellow")
    byellow = ctx.colors.token("bold_yellow")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")
    sky_top, sky_bot = ctx.theme.scene_sky[0]

    for f in range(total):
        g = new_grid()
        lamp_on = f < 52
        sky_ov = (
            (sky_top, sky_bot)
            if lamp_on
            else (lerp_rgb(sky_top, (2, 4, 12), 0.55), lerp_rgb(sky_bot, (6, 10, 22), 0.55))
        )

        # Window framing the waiting moon and snow
        put_str(g, 2, 1, "+-----------+", dim)
        for wy in range(2, 7):
            put(g, 2, wy, "|", dim)
            put(g, 14, wy, "|", dim)
        put_str(g, 2, 7, "+-----------+", dim)
        put_str(g, 6, 3, "()", byellow if not lamp_on else white)
        put(g, 11, 2, "*", bwhite if f % 5 else white)
        for sx, sy in snow:
            wx = 3 + ((sx - f // 5) % 11)
            wy = 2 + ((sy + f // 4) % 5)
            if (wx, wy) not in ((6, 3), (7, 3), (11, 2)):
                put(g, wx, wy, ".", dim if (wx + wy) % 2 else white)

        # Desk lamp dims near the end, leaving only moonlight and the spark
        put(g, 32, 5, "_", dim)
        put_str(g, 31, 6, "/ \\", byellow if lamp_on else dim)
        put(g, 32, 7, "|", dim)
        put(g, 32, 8, "|", dim)
        if lamp_on and f % 5 != 0:
            for lx, ly in ((28, 7), (30, 7), (26, 8), (29, 8)):
                put(g, lx, ly, "'", dim)

        put_str(g, 0, 12, "_" * W, dim)
        for gx in range(2, W, 6):
            put(g, gx, 13, ".", dim)

        put_str(g, 18, 9, "+===============+", yellow if lamp_on else dim)
        put(g, 19, 10, "|", dim)
        put(g, 33, 10, "|", dim)
        put(g, 19, 11, "|", dim)
        put(g, 33, 11, "|", dim)

        if f < 22:
            put_str(g, 6, 11, "[_]", dim)
        elif f < 30:
            put_str(g, 6, 11, random.choice([". .", "' '", " . "]), dim)

        if f < 18:
            put_str(g, 21, 7, "___", white)
            put_str(g, 21, 8, "===", white)
        elif f < 34:
            put_str(g, 21, 8, "===", white)
        else:
            put_str(g, 21, 8, "---", dim)

        for cy in (9, 10, 11):
            put(g, 13, cy, "|", dim)
        put(g, 14, 10, "_", dim)

        if f < 46:
            put(g, 15, 8, "o", bwhite)
            arm = "-" if (f // 4) % 2 == 0 else "_"
            put_str(g, 15, 9, f"|{arm}", white)
            put(g, 15, 10, "|", white)
            put_str(g, 15, 11, "|\\", white)
        elif f < 51:
            t_walk = (f - 46) / 4.0
            tx = int(round(14 + (10 - 14) * t_walk))
            draw_traveler(g, tx, 11, ctx, stride=f // 2, holding_spark=False, facing=-1, tick=f)
        else:
            draw_traveler(g, 10, 11, ctx, looking_up=(f >= 54), holding_spark=(f >= 56), facing=-1, tick=f)

        if 32 <= f < 48:
            draw_spark(g, 27, 8, f, ctx, bright=True)
        elif 48 <= f < 56:
            t = (f - 48) / 7.0
            sx = int(round(27 + (8 - 27) * t))
            sy = int(round(8.0 + 2.0 * t - math.sin(t * math.pi) * 3.0))
            draw_spark(g, sx, sy, f, ctx, bright=True)
            if t > 0.15:
                tp = t - 0.14
                tx_tr = int(round(27 + (8 - 27) * tp))
                ty_tr = int(round(8.0 + 2.0 * tp - math.sin(tp * math.pi) * 3.0))
                put(g, tx_tr, ty_tr, ".", yellow)

        render_frame(g, 0, caption_line(f, total, beats), ctx, term, sky_override=sky_ov)
        time.sleep(0.11 / ctx.speed)


def scene_walk(ctx: AppContext, term: TermState) -> None:
    """Act II: Crossing the snow under the moon toward the waiting ship."""
    total = 72
    snow = [(random.randint(0, W - 1), random.randint(0, 10)) for _ in range(18)]
    beats = fmt_beats(ctx.theme.beats["walk"], ctx)
    dim = ctx.colors.token("dim")
    cyan = ctx.colors.token("cyan")
    yellow = ctx.colors.token("yellow")
    byellow = ctx.colors.token("bold_yellow")
    white = ctx.colors.token("white")

    for f in range(total):
        g = new_grid()
        windy = 24 <= f <= 41
        dx_wind = 2 if windy else 0

        put_str(g, 8, 1, "()", byellow)

        for i, (sx, sy) in enumerate(snow):
            wx = (sx - f * (dx_wind if i % 2 else 1) + (i * 3)) % W
            wy = (sy + (f // (3 if windy else 4))) % 11
            if (wx, wy) not in ((8, 1), (9, 1)):
                put(g, wx, wy, "-" if windy and i % 3 == 0 else ".", dim if i % 2 else white)

        if windy:
            for wy in (3, 5, 8, 9):
                wx = (W - 1) - ((f * 5 + wy * 7) % (W + 8))
                put_str(g, wx, wy, "~~~", cyan if wy == 8 else dim)

        put_str(g, 0, 11, "_" * W, dim)
        put_str(g, 27, 11, "=====", yellow)
        for gy in range(5, 11):
            put_str(g, 34, gy, "H=", dim)
        put(g, 34, 4, "+" if (f // 3) % 2 == 0 else ".", byellow)

        boarded = f >= 65
        if f < 68:
            put_str(g, 32, 7, "--", yellow)
            put_str(g, 32, 9, "--", yellow)

        draw_rocket(g, 29, 5, ctx, tick=f, rumble=(f >= 68), lit=boarded)

        if f < 24:
            tx = 4 + int(round((f / 23.0) * 11))
            foot_end = tx
            draw_traveler(g, tx, 10, ctx, stride=f // 2, holding_spark=True, tick=f)
        elif f <= 41:
            tx = 15
            foot_end = tx
            draw_traveler(g, tx, 10, ctx, shielding=True, holding_spark=True, tick=f)
        elif f < 57:
            tx = 15 + int(round(((f - 41) / 15.0) * 18))
            foot_end = min(tx, 26)
            draw_traveler(g, tx, 10, ctx, stride=f // 2, holding_spark=True, tick=f)
        elif f < 63:
            foot_end = 26
            climb_y = 10 - int(round(((f - 57) / 5.0) * 3))
            draw_traveler(g, 33, climb_y, ctx, climb=True, holding_spark=False, tick=f)
            draw_spark(g, 32, climb_y - 2, f, ctx, bright=True)
        elif f < 65:
            foot_end = 26
            bx = 32 - (f - 63)
            draw_traveler(g, bx, 7, ctx, holding_spark=False, stride=1, tick=f)
            draw_spark(g, bx - 1, 6, f, ctx, bright=True)
        else:
            foot_end = 26
            if f >= 68:
                put_str(g, 26, 12, random.choice([". ~", "~ .", " . "]), dim)

        for px in range(4, foot_end + 1, 2):
            put(g, px, 12, ".", dim)

        render_frame(g, 1, caption_line(f, total, beats), ctx, term)
        time.sleep(0.105 / ctx.speed)


def scene_liftoff(ctx: AppContext, term: TermState) -> None:
    """Act III: Quiet 3-2-1 pulse, then roar upward toward the moon with a fading plume."""
    stars = [(random.randint(1, W - 2), random.randint(0, 5)) for _ in range(14)]
    dy_steps = [0, 1, 2, 3, 4, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27]
    fade_frames = 16
    total = 33 + len(dy_steps) + fade_frames
    beats = fmt_beats(ctx.theme.beats["liftoff"], ctx)
    dim = ctx.colors.token("dim")
    yellow = ctx.colors.token("yellow")
    white = ctx.colors.token("white")
    byellow = ctx.colors.token("bold_yellow")
    sky_top, sky_bot = ctx.theme.scene_sky[2]

    for f in range(total):
        g = new_grid()
        shake_x = 0
        shake_y = 0

        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "." if (f + i) % 3 else "*", dim if (f + i) % 2 else white)
        put_str(g, 6, 1, "()", byellow)

        put_str(g, 0, 12, "_" * W, dim)
        put_str(g, 22, 12, "=====", yellow)

        heat = 0.0 if f < 11 else min(1.0, (f - 10) / 30.0)
        sky_ov = (sky_top, lerp_rgb(sky_top, sky_bot, 0.25 + heat * 0.75))

        if f < 33:
            digit = "3" if f < 11 else ("2" if f < 22 else "1")
            d_col = [ctx.colors.token("bold_cyan"), byellow, ctx.colors.token("bold_green")][f // 11]
            draw_big(g, digit, 8, 4, d_col)

            if f >= 11:
                if f >= 22 and f % 2 == 0:
                    shake_x = random.choice([-1, 1])
                elif f % 3 == 0:
                    shake_x = random.choice([-1, 0, 1])

            draw_rocket(g, 24, 6, ctx, tick=f, rumble=(f >= 11), lit=True)

            if f >= 11:
                reach = 5 if f < 22 else 12
                for dx in range(-reach, reach + 1):
                    if abs(dx) >= 2 and (f + abs(dx)) % 2 == 0:
                        put(g, 24 + dx, 12, random.choice(["~", "(", ")"]), white if f >= 22 else dim)
                        put(g, 24 + dx, 13, random.choice([".", "~"]), dim)
        else:
            step = f - 33
            if step < len(dy_steps):
                ry = 6 - dy_steps[step]
                if step < 6:
                    shake_x = random.choice([-1, 1])
                    shake_y = random.choice([0, 1]) if step < 3 else 0

                draw_rocket(g, 24, ry, ctx, tick=f, plume_to=12, lit=True)

                for dx in range(-22, 14):
                    if random.random() < 0.55:
                        col = yellow if abs(dx) < 5 else (white if abs(dx) < 9 else dim)
                        put(g, 24 + dx, 12, random.choice(["~", "*", ")"]), col)
                        put(g, 24 + dx, 13, random.choice(["~", "."]), dim)
            else:
                fade = (step - len(dy_steps)) / max(1, fade_frames - 1)
                sky_ov = (sky_top, lerp_rgb(sky_bot, sky_top, fade * 0.7))
                wisp_chance = max(0.0, 0.75 * (1.0 - fade))
                for y in range(0, 12):
                    if random.random() < wisp_chance:
                        ox = random.choice([-2, -1, 0, 1, 2])
                        put(g, 24 + ox, y, random.choice([".", "'", ":"]), dim)
                for dx in range(-18, 12):
                    if random.random() < max(0.0, 0.45 * (1.0 - fade)):
                        put(g, 24 + dx, 12, random.choice([".", "~"]), dim)

        render_frame(g, 2, caption_line(f, total, beats), ctx, term, shake_x=shake_x, shake_y=shake_y, sky_override=sky_ov)
        time.sleep(0.105 / ctx.speed)


def scene_crossing(ctx: AppContext, term: TermState) -> None:
    """Act IV: Pure deep-space coast — engines cut off, silent drift toward the rising moon."""
    stars = [[random.randint(1, W - 2), random.randint(0, H - 1), random.choice([1, 1, 2])] for _ in range(24)]
    total = 74
    beats = fmt_beats(ctx.theme.beats["crossing"], ctx)
    dim = ctx.colors.token("dim")
    cyan = ctx.colors.token("cyan")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")
    moon_lo, moon_hi = ctx.theme.lunar_shade

    for f in range(total):
        g = new_grid()
        pause = 26 <= f < 52

        for i, st in enumerate(stars):
            if pause:
                if f % 8 == 0 and i % 3 == 0:
                    st[1] = (st[1] + 1) % H
                put(g, st[0], st[1], "*" if (f + i) % 11 == 0 else ".", dim if i % 2 else white)
            else:
                st[1] += st[2]
                if st[1] >= H:
                    st[1] = 0
                    st[0] = random.randint(1, W - 2)
                ch = "|" if st[2] == 2 else "."
                col = bwhite if st[2] == 2 and i % 4 == 0 else (cyan if st[2] == 2 else dim)
                put(g, st[0], st[1], ch, col)

        if f < 26:
            rx = 19 + int(round(math.sin(f * 0.40) * 1.5))
            ry = 5 + (1 if (f // 5) % 2 == 0 else 0)
            draw_rocket(g, rx, ry, ctx, tick=f, plume_to=H - 1, lit=True)
        elif pause:
            ry = 4 + (1 if (f // 10) % 2 == 0 else 0)
            draw_rocket(g, 19, ry, ctx, tick=f, plume_to=None, lit=True)
            if f < 30:
                put(g, 19, ry + 6, random.choice(["'", "."]), dim)
            pt = (f - 26) / 25.0
            sx = int(round(22 + math.sin(pt * math.pi) * 4))
            sy = int(round(ry + 2 - pt * 2.0))
            draw_spark(g, sx, sy, f, ctx, bright=True)
        else:
            gp = (f - 52) / 21.0
            mcx, mcy = 19.0, -4.8 + gp * 5.0
            mrx, mry = 15.0, 4.8
            for y in range(min(6, H)):
                for x in range(W):
                    nx = (x - mcx) / mrx
                    ny = (y - mcy) / mry
                    r2 = nx * nx + ny * ny
                    if r2 <= 1.0:
                        t_shade = clamp01(1.0 - math.sqrt(r2) * 0.7)
                        ch = "_" if r2 > 0.80 else ("." if (x + y * 3) % 7 == 0 else " ")
                        put(g, x, y, ch, ctx.colors.grad_fg(moon_lo, moon_hi, t_shade, fallback="white" if ch == "_" else "dim"))

            ry = 6 + int(round(gp * 1.4))
            draw_rocket(g, 19, ry, ctx, tick=f, plume_to=H - 1, lit=True)

        render_frame(g, 3, caption_line(f, total, beats), ctx, term)
        time.sleep(0.095 / ctx.speed)


def lunar_ridge_y(x: int) -> int:
    t = (x - 18.0) / 20.0
    return int(round(10.0 + (t * t) * 1.4))


def scene_moon(ctx: AppContext, term: TermState, endless: bool = False) -> None:
    """Act V: Alone on the Moon, watching Earth rotate, sending the spark back home."""
    # Steady pinprick stars (no twinkling in lunar vacuum)
    stars = [
        (2, 1, "+"), (5, 3, "."), (3, 6, "."), (7, 0, "."), (1, 8, "."),
        (27, 1, "."), (30, 3, "."), (34, 2, "*"), (32, 5, "."), (36, 4, "."),
        (26, 6, "."), (36, 7, "."), (25, 0, "."), (5, 7, "."),
    ]
    beats = fmt_beats(ctx.theme.beats["moon"], ctx)
    limit = 124
    f = 0

    dim = ctx.colors.token("dim")
    white = ctx.colors.token("white")
    moon_lo, moon_hi = ctx.theme.lunar_shade
    earth_cx, earth_cy = 16.5, 3.2
    earth_rx, earth_ry = 6.0, 2.75

    while endless or f < limit:
        g = new_grid()

        for sx, sy, sch in stars:
            put(g, sx, sy, sch, white if sch != "." else dim)

        phase = (f / 108.0) * (2.0 * math.pi)
        draw_rotating_earth(g, earth_cx, earth_cy, earth_rx, earth_ry, phase, f, ctx)

        # Curved lunar horizon softly lit by Earthshine
        for x in range(W):
            ry = lunar_ridge_y(x)
            if 0 <= ry < H:
                dist = abs(x - earth_cx) / (W * 0.55)
                rc = ctx.colors.grad_fg(moon_hi, moon_lo, dist, fallback="white")
                put(g, x, ry, "_", rc)
            for y in range(ry + 1, H):
                d = (y - ry) / max(1, H - ry)
                tc = ctx.colors.grad_fg(moon_hi, moon_lo, min(1.0, 0.35 + d * 0.65), fallback="dim")
                if (x * 7 + y * 13) % 11 == 0:
                    put(g, x, y, ".", tc)
                elif (x + y * 3) % 17 == 0:
                    put(g, x, y, ",", tc)

        for cx, cy in ((4, 12), (17, 12), (24, 12)):
            if cy > lunar_ridge_y(cx + 1):
                put_str(g, cx, cy, "(_)", ctx.colors.fg_rgb(moon_lo, fallback="dim"))

        # Parked lander on the right — window dark while the traveler is outside
        lander_x = 32
        lander_ry = lunar_ridge_y(lander_x) - 5
        draw_rocket(g, lander_x, lander_ry, ctx, tick=f, plume_to=None, lit=False)

        if f < 22:
            tx = 25 - int(round((f / 21.0) * 16))
            stride = f // 4
            looking_up = False
            holding = True
        else:
            tx = 9
            stride = 0
            looking_up = True
            holding = f < 100

        for fx in range(tx + 2, 29, 2):
            fy = lunar_ridge_y(fx)
            if fy + 1 < H:
                put(g, fx, fy + 1, ".", ctx.colors.fg_rgb(moon_hi, fallback="dim"))

        t_base_y = lunar_ridge_y(tx) - 1
        draw_traveler(
            g,
            tx,
            t_base_y,
            ctx,
            stride=stride,
            holding_spark=holding,
            looking_up=looking_up,
            facing=1,
            tick=f,
        )

        # Send the tiny spark back across the dark toward Earth
        if 100 <= f < limit:
            st = (f - 100) / float(limit - 101)
            sx = int(round((tx + 2) + (earth_cx - (tx + 2)) * st))
            sy = int(round((t_base_y - 1) + (earth_cy - (t_base_y - 1)) * st - math.sin(st * math.pi) * 1.4))
            if st < 0.72:
                draw_spark(g, sx, sy, f, ctx, bright=True)
                if st > 0.12:
                    tx_prev = int(round((tx + 2) + (earth_cx - (tx + 2)) * (st - 0.12)))
                    ty_prev = int(round((t_base_y - 1) + (earth_cy - (t_base_y - 1)) * (st - 0.12) - math.sin((st - 0.12) * math.pi) * 1.4))
                    put(g, tx_prev, ty_prev, ".", ctx.colors.fg_rgb(ctx.theme.spark_colors[1], fallback="yellow"))
            elif st < 0.90:
                put(g, sx, sy, "*", ctx.colors.token("bold_white"))
            else:
                put(g, int(round(earth_cx)), int(round(earth_cy)), "+", ctx.colors.token("bold_yellow"))

        if endless and f >= limit:
            sub = caption_line((f - limit) % 88, 88, ((0, "No sound. Just a turning world."), (44, "")))
        else:
            sub = caption_line(f, limit, beats)

        render_frame(g, 4, sub, ctx, term)
        time.sleep(0.115 / ctx.speed)
        f += 1


def scene_arrival(ctx: AppContext, term: TermState, endless: bool = False) -> None:
    """Act VI: The spark arrives from above, waking the skyline windows and the new year."""
    stars = [(random.randint(0, W - 1), random.randint(0, 10)) for _ in range(18)]
    bursts: list[dict[str, Any]] = []
    beats = fmt_beats(ctx.theme.beats["arrival"], ctx)
    loop_beats = fmt_beats(ctx.theme.closing_loop_beats, ctx)
    limit = 90
    f = 0

    dim = ctx.colors.token("dim")
    yellow = ctx.colors.token("yellow")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")
    total_w = len(ctx.target_str) * 6 - 1
    start_x = max(0, (W - total_w) // 2)

    while endless or f < limit:
        g = new_grid()

        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "*" if (f + i) % 6 == 0 else ".", dim if (f + i) % 2 else white)

        if f < 10:
            t = f / 9.0
            sx = int(round(12 + 7 * t))
            sy = int(round(t * 4.0))
            draw_spark(g, sx, sy, f, ctx, bright=True)
            if f >= 1:
                put(g, max(0, sx - 1), max(0, sy - 1), ".", yellow)
        elif f == 10:
            bursts.append({
                "state": "burst",
                "x": 19.0,
                "y": 4.0,
                "ty": 4.0,
                "age": 0,
                "max_age": 7,
                "col": ctx.colors.fg_rgb(ctx.theme.spark_colors[0], bold=True, fallback="bold_yellow"),
                "ch": "*",
            })

        if f >= 18 and f % 8 == 0:
            tx = random.choice([3, 4, 5, 32, 33, 34])
            ty = random.randint(1, 5)
            p_idx = random.randrange(len(ctx.theme.fire_palette_rgb))
            col = ctx.colors.fg_rgb(
                ctx.theme.fire_palette_rgb[p_idx],
                bold=True,
                fallback=FIRE_ANSI_FALLBACK[p_idx % len(FIRE_ANSI_FALLBACK)],
            )
            bursts.append({
                "state": "rise",
                "x": float(tx),
                "y": float(H - 2),
                "ty": float(ty),
                "age": 0,
                "max_age": random.randint(5, 7),
                "col": col,
                "ch": random.choice(["*", "+", "o", "x"]),
            })

        alive = []
        for b in bursts:
            if b["state"] == "rise":
                put(g, int(b["x"]), int(b["y"]), "|", bwhite)
                put(g, int(b["x"]), int(b["y"]) + 1, ".", dim)
                b["y"] -= 1.5
                if b["y"] <= b["ty"]:
                    b["state"] = "burst"
                    b["y"] = b["ty"]
                alive.append(b)
            else:
                rad = b["age"] * 0.85 + 0.4
                for i in range(10):
                    a = (2 * math.pi * i) / 10
                    gx = int(round(b["x"] + math.cos(a) * rad * 1.9))
                    gy = int(round(b["y"] + math.sin(a) * rad * 0.9))
                    ch = b["ch"] if b["age"] <= 2 else ("." if b["age"] <= 4 else "'")
                    put(g, gx, gy, ch, b["col"])
                b["age"] += 1
                if b["age"] <= b["max_age"]:
                    alive.append(b)
        bursts = alive

        draw_skyline(g, ctx.theme.buildings, lit_phase=max(0, f - 12), canvas_h=H, ctx=ctx, tick=f)

        if f >= 13:
            rows_shown = min(5, f - 12)
            wave = ["bold_yellow", "bold_cyan", "bold_green", "bold_magenta"]

            def year_color_fn(px: int, _py: int, _r: int, idx: int) -> str:
                t = ((px - start_x) / max(1, total_w - 1) - f * 0.045) % 1.0
                return ctx.colors.multi_grad_fg(
                    ctx.theme.digit_gradient,
                    t,
                    bold=True,
                    fallback=wave[(f // 3 + idx) % len(wave)],
                )

            draw_big(g, ctx.target_str, start_x, 2, "", gap=1, max_rows=rows_shown, color_fn=year_color_fn)

        done, cd_str = year_status(ctx)
        if f >= 20:
            col_cd = ctx.colors.token("bold_yellow") if done else ctx.colors.token("cyan")
            put_center(g, 9, cd_str, col_cd, pad=1)

        if f < limit:
            sub = caption_line(f, limit, beats)
        else:
            sub = caption_line((f - limit) % 72, 72, loop_beats)

        render_frame(g, 5, sub, ctx, term)
        time.sleep(0.11 / ctx.speed)
        f += 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="6-act minimalist ASCII New Year film for Termux / terminals.")
    p.add_argument(
        "--scene",
        type=int,
        choices=[1, 2, 3, 4, 5, 6],
        default=None,
        help="Play only one scene (1: desk, 2: walk, 3: liftoff, 4: coast, 5: moon, 6: arrival)",
    )
    p.add_argument("--once", action="store_true", help="Play once and exit")
    p.add_argument("--fast", action="store_true", help="Play at 1.6x speed")
    p.add_argument("--theme", choices=sorted(THEMES.keys()), default=None, help="Built-in theme (midnight/dawn/cyber)")
    p.add_argument("--config", type=str, default=None, help="Load JSON theme/beats/buildings override file")
    p.add_argument("--dump-config", nargs="?", const="-", default=None, metavar="PATH", help="Export theme JSON template and exit")
    p.add_argument("--tz", type=str, default="auto", help="Timezone: auto (default), +08:00, UTC, or Asia/Hong_Kong")
    p.add_argument("--target-year", type=str, default="auto", help="Target year: auto (default, current year + 1) or YYYY")
    p.add_argument("--no-center", action="store_true", help="Disable terminal auto-centering")
    p.add_argument("--no-captions", action="store_true", help="Hide the story caption line for pure wordless visuals")
    color_grp = p.add_mutually_exclusive_group()
    color_grp.add_argument("--no-color", action="store_true", help="Monochrome ASCII mode")
    color_grp.add_argument("--truecolor", action="store_true", help="Force 24-bit TrueColor gradients")
    color_grp.add_argument("--basic-color", action="store_true", help="Force 16-color ANSI")
    return p


def load_theme(args: argparse.Namespace) -> ThemeConfig:
    theme_name = args.theme or "midnight"
    external_data: dict[str, Any] | None = None

    if args.config:
        try:
            with open(args.config, "r", encoding="utf-8") as fh:
                external_data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            sys.stderr.write(f"Failed to read config: {exc}\n")
            sys.exit(1)
        if args.theme is None and isinstance(external_data, dict):
            maybe_base = external_data.get("base_theme")
            if isinstance(maybe_base, str) and maybe_base in THEMES:
                theme_name = maybe_base

    theme = THEMES[theme_name]
    if external_data is not None:
        try:
            theme = apply_theme_overrides(theme, external_data)
        except (KeyError, TypeError, ValueError) as exc:
            sys.stderr.write(f"Invalid config format: {exc}\n")
            sys.exit(1)
    return theme


def build_context(args: argparse.Namespace) -> AppContext:
    theme = load_theme(args)
    colors = ColorEngine(detect_color_mode(args))

    try:
        tzinfo = parse_tz(args.tz)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        sys.exit(1)

    now = datetime.datetime.now(tz=tzinfo)
    if str(args.target_year).strip().lower() == "auto":
        target_year = now.year + 1
    else:
        try:
            target_year = int(args.target_year)
            if not (1970 <= target_year <= 9999):
                raise ValueError
        except ValueError:
            sys.stderr.write("--target-year must be 'auto' or an integer between 1970 and 9999\n")
            sys.exit(1)

    prev_year = target_year - 1
    target_str = f"{target_year:04d}"
    prev_str = f"{prev_year:04d}"
    target_yy = f"{target_year % 100:02d}"
    prev_yy = f"{prev_year % 100:02d}"

    rocket_rows = (
        "  ^  ",
        " / \\ ",
        " |.| ",
        f" |{target_yy[0]}| ",
        f" |{target_yy[1]}| ",
        "/|_|\\",
    )

    return AppContext(
        theme=theme,
        colors=colors,
        target_year=target_year,
        prev_year=prev_year,
        target_str=target_str,
        prev_str=prev_str,
        target_yy=target_yy,
        prev_yy=prev_yy,
        tzinfo=tzinfo,
        target_dt=datetime.datetime(target_year, 1, 1, 0, 0, 0, tzinfo=tzinfo),
        speed=1.6 if args.fast else 1.0,
        show_captions=not args.no_captions,
        rocket_rows=rocket_rows,
    )


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    if args.dump_config is not None:
        theme = load_theme(args)
        payload = json.dumps(theme.to_dict(), indent=2, ensure_ascii=False) + "\n"
        if args.dump_config == "-":
            sys.stdout.write(payload)
        else:
            with open(args.dump_config, "w", encoding="utf-8") as fh:
                fh.write(payload)
            sys.stdout.write(f"Exported theme config to {args.dump_config}\n")
        return

    ctx = build_context(args)
    term = TermState(center=not args.no_center)

    scenes: dict[int, Callable[[], None]] = {
        1: lambda: scene_desk(ctx, term),
        2: lambda: scene_walk(ctx, term),
        3: lambda: scene_liftoff(ctx, term),
        4: lambda: scene_crossing(ctx, term),
        5: lambda: scene_moon(ctx, term, endless=(args.scene == 5 and not args.once)),
        6: lambda: scene_arrival(ctx, term, endless=(args.scene == 6 and not args.once)),
    }

    sys.stdout.write("\033[2J\033[H\033[?25l")
    sys.stdout.flush()
    try:
        while True:
            if args.scene is not None:
                scenes[args.scene]()
            else:
                for num in (1, 2, 3, 4, 5, 6):
                    scenes[num]()
            if args.once:
                break
    except KeyboardInterrupt:
        pass
    finally:
        total_h = FRAME_H if ctx.show_captions else H + 2
        size = shutil.get_terminal_size(fallback=(FRAME_W, total_h))
        pad_y = max(0, (size.lines - total_h) // 2) if term.center else 0
        exit_row = min(size.lines, pad_y + total_h + 1)
        sys.stdout.write(f"{RESET}\033[{exit_row};1H\033[?25h\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()