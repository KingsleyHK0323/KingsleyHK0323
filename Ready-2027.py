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
FRAME_H = H + 8  # top + header + sep + H + sep + subtitle + status + bottom + hint = 22 rows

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
    "bold_cyan": "\033[1;96m",
    "bold_yellow": "\033[1;93m",
    "bold_green": "\033[1;92m",
    "bold_magenta": "\033[1;95m",
    "bold_red": "\033[1;91m",
    "bold_white": "\033[1;97m",
}

TRUECOLOR_TOKENS: dict[str, tuple[RGB, bool]] = {
    "dim": ((132, 146, 170), False),
    "cyan": ((80, 212, 238), False),
    "yellow": ((250, 212, 96), False),
    "green": ((104, 224, 150), False),
    "magenta": ((230, 128, 240), False),
    "red": ((248, 108, 104), False),
    "white": ((228, 234, 244), False),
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
    welcome_template: str
    clocks: tuple[str, ...]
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
            "welcome_template": self.welcome_template,
            "clocks": list(self.clocks),
            "beats": {k: [[f, txt] for f, txt in v] for k, v in self.beats.items()},
            "closing_loop_beats": [[f, txt] for f, txt in self.closing_loop_beats],
            "buildings": [b.to_dict() for b in self.buildings],
        }


def _rgb(val: Any, fallback: RGB) -> RGB:
    if isinstance(val, (list, tuple)) and len(val) == 3:
        return tuple(max(0, min(255, int(c))) for c in val)  # type: ignore[return-value]
    return fallback


def _parse_beats(raw: Any, fallback: tuple[tuple[int, str], ...]) -> tuple[tuple[int, str], ...]:
    if not isinstance(raw, list) or not raw:
        return fallback
    parsed = sorted((int(item[0]), str(item[1])) for item in raw if isinstance(item, (list, tuple)) and len(item) == 2)
    return tuple(parsed) if parsed else fallback


def apply_theme_overrides(base: ThemeConfig, data: dict[str, Any]) -> ThemeConfig:
    if not isinstance(data, dict):
        raise ValueError("JSON 設定檔最外層必須是物件 ({...})")

    scene_borders = base.scene_borders
    if isinstance(data.get("scene_borders"), list) and len(data["scene_borders"]) == 5:
        scene_borders = tuple(
            (_rgb(pair[0], base.scene_borders[i][0]), _rgb(pair[1], base.scene_borders[i][1]))
            for i, pair in enumerate(data["scene_borders"])
        )

    scene_sky = base.scene_sky
    if isinstance(data.get("scene_sky"), list) and len(data["scene_sky"]) == 5:
        scene_sky = tuple(
            (_rgb(pair[0], base.scene_sky[i][0]), _rgb(pair[1], base.scene_sky[i][1]))
            for i, pair in enumerate(data["scene_sky"])
        )

    digit_gradient = base.digit_gradient
    if isinstance(data.get("digit_gradient"), list) and data["digit_gradient"]:
        digit_gradient = tuple(_rgb(c, (255, 255, 255)) for c in data["digit_gradient"])

    fire_palette = base.fire_palette_rgb
    if isinstance(data.get("fire_palette_rgb"), list) and data["fire_palette_rgb"]:
        fire_palette = tuple(_rgb(c, (255, 224, 102)) for c in data["fire_palette_rgb"])

    spark_colors = base.spark_colors
    if isinstance(data.get("spark_colors"), list) and len(data["spark_colors"]) == 2:
        spark_colors = (_rgb(data["spark_colors"][0], base.spark_colors[0]), _rgb(data["spark_colors"][1], base.spark_colors[1]))

    window_glow = base.window_glow
    if isinstance(data.get("window_glow"), list) and len(data["window_glow"]) == 2:
        window_glow = (_rgb(data["window_glow"][0], base.window_glow[0]), _rgb(data["window_glow"][1], base.window_glow[1]))

    clocks = base.clocks
    if isinstance(data.get("clocks"), list) and data["clocks"]:
        clocks = tuple(str(c)[:5] for c in data["clocks"])

    beats = dict(base.beats)
    if isinstance(data.get("beats"), dict):
        for key in ("desk", "walk", "liftoff", "crossing", "arrival"):
            if key in data["beats"]:
                beats[key] = _parse_beats(data["beats"][key], base.beats[key])

    buildings = base.buildings
    if isinstance(data.get("buildings"), list) and data["buildings"]:
        buildings = tuple(BuildingSpec.from_dict(b) for b in data["buildings"])

    return ThemeConfig(
        name=str(data.get("name", base.name)),
        border_start=_rgb(data.get("border_start"), base.border_start),
        border_end=_rgb(data.get("border_end"), base.border_end),
        scene_borders=scene_borders,
        scene_sky=scene_sky,
        digit_gradient=digit_gradient,
        fire_palette_rgb=fire_palette,
        spark_colors=spark_colors,
        rocket_tip=_rgb(data.get("rocket_tip"), base.rocket_tip),
        rocket_year=_rgb(data.get("rocket_year"), base.rocket_year),
        window_glow=window_glow,
        welcome_template=str(data.get("welcome_template", base.welcome_template)),
        clocks=clocks,
        beats=beats,
        closing_loop_beats=_parse_beats(data.get("closing_loop_beats"), base.closing_loop_beats),
        buildings=buildings,
    )


DEFAULT_BEATS: dict[str, tuple[tuple[int, str], ...]] = {
    "desk": (
        (0, "Dec 31, {prev_year}. One quiet hour left."),
        (16, "Sorting what the year taught."),
        (32, "Set down the extra weight."),
        (48, "Keep the one bright spark."),
    ),
    "walk": (
        (0, "The road past {prev_year} is quiet."),
        (22, "A cold wind tests the spark."),
        (40, "Shield the light. Keep moving."),
        (58, "Hatch closed. Cabin light on."),
    ),
    "liftoff": (
        (0, "3... thank what carried you here."),
        (11, "2... leave the noise on the pad."),
        (22, "1... keep the bright spark close."),
        (33, "Release. Up into the quiet dark."),
    ),
    "crossing": (
        (0, "Leaving {prev_year} behind..."),
        (26, "Engines off. A quiet pause."),
        (39, "Between what was and what's next."),
        (52, "Ahead: the first light of {target_year}."),
    ),
    "arrival": (
        (0, "One small spark lights the sky."),
        (15, "Every quiet step brought you here."),
        (37, "A fresh blank page opens wide."),
        (58, "Carry what matters. Begin again."),
    ),
}

DEFAULT_CLOSING_BEATS: tuple[tuple[int, str], ...] = (
    (0, "Carry what matters. Begin again."),
    (34, "A fresh blank page opens wide."),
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
            ((72, 149, 239), (120, 212, 245)),
            ((96, 165, 250), (192, 132, 252)),
            ((251, 146, 60), (250, 204, 21)),
            ((56, 189, 248), (167, 139, 250)),
            ((56, 189, 248), (251, 191, 36)),
        ),
        scene_sky=(
            ((6, 10, 24), (14, 20, 38)),
            ((6, 12, 28), (16, 24, 44)),
            ((8, 12, 28), (34, 20, 22)),
            ((3, 6, 18), (10, 14, 34)),
            ((10, 14, 34), (42, 26, 48)),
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
        welcome_template="*  WELCOME TO {target_year}  *",
        clocks=("23:55", "23:56", "23:57", "23:58"),
        beats=DEFAULT_BEATS,
        closing_loop_beats=DEFAULT_CLOSING_BEATS,
        buildings=DEFAULT_BUILDINGS,
    ),
    "dawn": ThemeConfig(
        name="dawn",
        border_start=(244, 114, 182),
        border_end=(251, 191, 36),
        scene_borders=(
            ((167, 139, 250), (244, 114, 182)),
            ((129, 140, 248), (251, 146, 60)),
            ((249, 115, 22), (253, 224, 71)),
            ((192, 132, 252), (251, 191, 36)),
            ((244, 114, 182), (253, 224, 71)),
        ),
        scene_sky=(
            ((14, 10, 28), (34, 18, 36)),
            ((16, 12, 32), (38, 22, 38)),
            ((18, 12, 30), (50, 24, 22)),
            ((10, 8, 24), (26, 16, 36)),
            ((20, 14, 38), (62, 32, 42)),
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
        welcome_template="*  FIRST LIGHT: {target_year}  *",
        clocks=("23:55", "23:56", "23:57", "23:58"),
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
            ((34, 211, 238), (129, 140, 248)),
            ((34, 211, 238), (232, 121, 249)),
            ((52, 211, 153), (34, 211, 238)),
            ((129, 140, 248), (232, 121, 249)),
            ((34, 211, 238), (163, 230, 53)),
        ),
        scene_sky=(
            ((4, 12, 20), (8, 22, 34)),
            ((4, 12, 24), (16, 12, 36)),
            ((4, 14, 22), (24, 14, 34)),
            ((3, 8, 18), (14, 8, 30)),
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
        welcome_template=">> ENTERING {target_year} <<",
        clocks=("23:55", "23:56", "23:57", "23:58"),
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
    tz_label: str
    start_dt: datetime.datetime
    target_dt: datetime.datetime
    speed: float
    rocket_rows: tuple[str, ...]


class TermState:
    def __init__(self, center: bool) -> None:
        self.center = center
        self.last_size: tuple[int, int] = (0, 0)
        self.first_draw = True


def format_offset(offset: datetime.timedelta | None) -> str:
    if offset is None:
        return "UTC"
    total_min = int(round(offset.total_seconds() / 60))
    sign = "+" if total_min >= 0 else "-"
    total_min = abs(total_min)
    hh, mm = divmod(total_min, 60)
    return f"UTC{sign}{hh:02d}" if mm == 0 else f"UTC{sign}{hh:02d}:{mm:02d}"


def short_tz_label(name: str, offset: datetime.timedelta | None) -> str:
    cleaned = (name or "").strip()
    if cleaned and len(cleaned) <= 6 and " " not in cleaned:
        return cleaned
    return format_offset(offset)


def parse_tz(tz_arg: str) -> tuple[datetime.tzinfo, str]:
    raw = (tz_arg or "auto").strip()
    if raw.lower() == "auto":
        local_now = datetime.datetime.now().astimezone()
        tzinfo = local_now.tzinfo or datetime.timezone.utc
        label = local_now.tzname() or format_offset(local_now.utcoffset())
        return tzinfo, short_tz_label(label, local_now.utcoffset())

    m = re.fullmatch(r"(?:UTC|GMT)?([+-])(\d{1,2})(?::?(\d{2}))?", raw, flags=re.IGNORECASE)
    if m:
        sign = 1 if m.group(1) == "+" else -1
        hours = int(m.group(2))
        minutes = int(m.group(3) or "0")
        if hours <= 23 and minutes <= 59:
            offset = datetime.timedelta(hours=hours, minutes=minutes) * sign
            return datetime.timezone(offset), format_offset(offset)
        raise ValueError(f"無效的時區偏移量：{tz_arg}")

    if raw.upper() in ("UTC", "GMT", "Z"):
        return datetime.timezone.utc, "UTC"

    try:
        from zoneinfo import ZoneInfo

        tzinfo = ZoneInfo(raw)
        now_in_tz = datetime.datetime.now(tz=tzinfo)
        label = now_in_tz.tzname() or format_offset(now_in_tz.utcoffset())
        return tzinfo, short_tz_label(label, now_in_tz.utcoffset())
    except Exception as exc:
        raise ValueError(
            f"無法辨識時區 '{tz_arg}'（請改用 +08:00、UTC，或安裝 tzdata 後使用 Asia/Hong_Kong）：{exc}"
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


def draw_spark(grid: list[list[tuple[str, str]]], x: int, y: int, tick: int, ctx: AppContext, bright: bool = True) -> None:
    c_core, c_pulse = ctx.theme.spark_colors
    if bright:
        ch = "*" if (tick // 2) % 2 == 0 else "+"
        col = ctx.colors.fg_rgb(c_core if tick % 2 == 0 else c_pulse, bold=True, fallback="bold_yellow" if tick % 2 == 0 else "bold_white")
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
    tick: int = 0,
    climb: bool = False,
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

    if shielding:
        put(grid, tx, head_y, "o", bwhite)
        put_str(grid, tx - 1, body_y, "/|)", white)
        put_str(grid, tx - 1, legs_y, "/ \\", white)
        if holding_spark:
            draw_spark(grid, tx + 1, head_y, tick, ctx, bright=(tick % 4 != 0))
        return

    legs = ["/ \\", " | ", "/| "]
    put(grid, tx, head_y, "o", bwhite)
    if holding_spark:
        put_str(grid, tx - 1, body_y, "/|-", white)
        draw_spark(grid, tx + 2, body_y, tick, ctx, bright=True)
    else:
        put_str(grid, tx - 1, body_y, "/|\\", white)
    put_str(grid, tx - 1, legs_y, legs[stride % len(legs)], white)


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
                    sc = colors.fg_rgb(c_core if tick % 2 == 0 else c_pulse, bold=True, fallback="bold_yellow" if tick % 2 == 0 else "bold_white")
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
        put_str(grid, rx - 1, ry + 6, s, colors.grad_fg((253, 224, 71), (248, 113, 113), tick % 2, bold=True, fallback="bold_yellow" if tick % 2 == 0 else "bold_red"))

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
            wcol = ctx.colors.grad_fg(c_hi, c_lo, pulse, bold=(pulse == 0.0), fallback="bold_yellow" if pulse == 0.0 else "yellow")
            put(grid, wx, wy, wch, wcol)


def format_header(act_label: str, act_index: int, total_acts: int = 5) -> str:
    pips = "[" + "".join("*" if i == act_index else ("=" if i < act_index else ".") for i in range(total_acts)) + "]"
    space = W - len(act_label) - len(pips) - 2
    if space < 1:
        return f" {act_label[:W - len(pips) - 3]} {pips} "[:W].ljust(W)
    return f" {act_label}" + (" " * space) + f"{pips} "


def caption_line(frame: int, total: int, beats: tuple[tuple[int, str], ...]) -> str:
    active_idx = 0
    for i, (start_frame, _) in enumerate(beats):
        if frame >= start_frame:
            active_idx = i
    start_f, text = beats[active_idx]
    end_f = beats[active_idx + 1][0] if active_idx + 1 < len(beats) else total
    span = max(1, end_f - start_f)
    local_prog = (frame - start_f) / span
    reveal = min(1.0, local_prog / 0.40)
    shown_len = int(math.floor(len(text) * reveal))
    pad_left = max(0, (W - len(text)) // 2)
    return (" " * pad_left + text[:shown_len])[:W].ljust(W)


def year_status(ctx: AppContext) -> tuple[bool, str, str]:
    now = datetime.datetime.now(tz=ctx.tzinfo)
    if now >= ctx.target_dt:
        arrived = f"{ctx.target_str} HAS ARRIVED! ({ctx.tz_label})"
        if len(arrived) > W:
            arrived = f"{ctx.target_str} HAS ARRIVED!"
        return True, f"HAPPY NEW YEAR {ctx.target_str}!", arrived

    total = (ctx.target_dt - ctx.start_dt).total_seconds()
    elapsed = max(0.0, min(total, (now - ctx.start_dt).total_seconds()))
    ratio = elapsed / total if total > 0 else 0.0
    pct = ratio * 100.0

    rem = max(0, int((ctx.target_dt - now).total_seconds()))
    days, r = divmod(rem, 86400)
    hrs, r = divmod(r, 3600)
    mins, secs = divmod(r, 60)

    bar_len = max(8, min(18, W - len(ctx.prev_str) - len(ctx.tz_label) - 12))
    filled = min(bar_len - 1, int(bar_len * ratio))
    bar = "#" * filled + "." * (bar_len - filled)
    footer = f"{ctx.prev_str} [{bar}] {pct:5.1f}% {ctx.tz_label}"
    if len(footer) > W:
        footer = f"{ctx.prev_str} [{bar}] {pct:5.1f}%"
    return False, f"T-{days:02d}d {hrs:02d}h {mins:02d}m {secs:02d}s", footer


def wait_for_terminal(term: TermState, colors: ColorEngine) -> tuple[int, int, bool]:
    prompt_cleared_for: tuple[int, int] = (0, 0)
    while True:
        size = shutil.get_terminal_size(fallback=(FRAME_W, FRAME_H))
        cols, rows = size.columns, size.lines
        if cols >= FRAME_W and rows >= FRAME_H:
            resized = term.first_draw or (cols, rows) != term.last_size
            term.last_size = (cols, rows)
            term.first_draw = False
            return cols, rows, resized

        # Pause animation and show a compact resize prompt that never wraps
        if (cols, rows) != prompt_cleared_for:
            sys.stdout.write(RESET + "\033[2J")
            prompt_cleared_for = (cols, rows)
            term.last_size = (0, 0)

        msg_lines = [
            "Resize terminal",
            f"Need >= {FRAME_W}x{FRAME_H}",
            f"Now  :  {cols}x{rows}",
            "Ctrl+C to exit",
        ]
        visible = msg_lines[:max(1, rows)]
        start_row = max(1, (rows - len(visible)) // 2 + 1)
        out = []
        yellow = colors.token("bold_yellow")
        dim = colors.token("dim")
        for i, raw in enumerate(visible):
            clipped = raw[:max(1, cols)]
            pad_x = max(1, (cols - len(clipped)) // 2 + 1)
            style = yellow if i == 0 else dim
            out.append(f"\033[{start_row + i};{pad_x}H{style}{clipped}{RESET}")
        sys.stdout.write("".join(out))
        sys.stdout.flush()
        time.sleep(0.15)


def make_border(c1: RGB, c2: RGB, colors: ColorEngine) -> str:
    line = "+" + "-" * W + "+"
    if not colors.is_truecolor:
        return f"{colors.token('cyan')}{line}{RESET}" if colors.use_color else line
    parts = []
    denom = max(1, len(line) - 1)
    for i, ch in enumerate(line):
        parts.append(colors.grad_fg(c1, c2, i / denom, fallback="cyan") + ch)
    return "".join(parts) + RESET


def render_frame(
    grid: list[list[tuple[str, str]]],
    act_label: str,
    act_index: int,
    subtitle: str,
    status_line: str,
    ctx: AppContext,
    term: TermState,
    shake_x: int = 0,
    shake_y: int = 0,
    sky_override: tuple[RGB, RGB] | None = None,
) -> None:
    cols, rows, resized = wait_for_terminal(term, ctx.colors)
    colors = ctx.colors
    b1, b2 = ctx.theme.scene_borders[act_index % len(ctx.theme.scene_borders)]
    sky_top, sky_bot = sky_override or ctx.theme.scene_sky[act_index % len(ctx.theme.scene_sky)]

    pad_x = ((cols - FRAME_W) // 2) if term.center else 0
    pad_y = ((rows - FRAME_H) // 2) if term.center else 0
    col_pos = pad_x + 1
    row_start = pad_y + 1

    border_h = make_border(b1, b2, colors)
    left_pipe = f"{colors.fg_rgb(b1, fallback='cyan')}|{RESET}" if colors.use_color else "|"
    right_pipe = f"{colors.fg_rgb(b2, fallback='cyan')}|{RESET}" if colors.use_color else "|"

    h_text = format_header(act_label, act_index)
    s_text = subtitle[:W].ljust(W)
    f_text = status_line[:W].center(W)
    hint = "Ctrl+C exit | --scene 1..5 | --theme".center(FRAME_W)

    header_col = colors.grad_fg(b1, b2, 0.5, bold=True, fallback="bold_yellow") if colors.is_truecolor else colors.token("bold_yellow")
    lines = [
        border_h,
        f"{left_pipe}{header_col}{h_text}{RESET if colors.use_color else ''}{right_pipe}",
        border_h,
    ]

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

    lines.extend([
        border_h,
        f"{left_pipe}{colors.token('bold_white')}{s_text}{RESET if colors.use_color else ''}{right_pipe}",
        f"{left_pipe}{colors.token('green')}{f_text}{RESET if colors.use_color else ''}{right_pipe}",
        border_h,
        f"{colors.token('dim')}{hint}{RESET if colors.use_color else ''}",
    ])

    buf = [RESET + "\033[2J"] if resized else []
    for i, line in enumerate(lines):
        buf.append(f"\033[{row_start + i};{col_pos}H{line}")
    sys.stdout.write("".join(buf))
    sys.stdout.flush()


def scene_desk(ctx: AppContext, term: TermState) -> None:
    total = 64
    snow = [(random.randint(0, 10), random.randint(0, 4)) for _ in range(7)]
    beats = fmt_beats(ctx.theme.beats["desk"], ctx)
    clocks = ctx.theme.clocks
    dim = ctx.colors.token("dim")
    cyan = ctx.colors.token("cyan")
    yellow = ctx.colors.token("yellow")
    byellow = ctx.colors.token("bold_yellow")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")

    for f in range(total):
        g = new_grid()

        put_str(g, 1, 1, "+-----------+", dim)
        for wy in range(2, 7):
            put(g, 1, wy, "|", dim)
            put(g, 13, wy, "|", dim)
        put_str(g, 1, 7, "+-----------+", dim)
        put(g, 5, 3, "(", byellow)
        put(g, 10, 2, "*", white if f % 5 else bwhite)
        for sx, sy in snow:
            wx = 2 + ((sx - f // 5) % 11)
            wy = 2 + ((sy + f // 4) % 5)
            if (wx, wy) not in ((5, 3), (10, 2)):
                put(g, wx, wy, ".", dim if (wx + wy) % 2 else white)

        clock_str = clocks[min(len(clocks) - 1, (f * len(clocks)) // total)]
        colon = ":" if (f // 3) % 2 == 0 else " "
        shown_clock = clock_str.replace(":", colon)
        put_str(g, 29, 1, ".-----.", dim)
        put_str(g, 29, 2, f"|{shown_clock}|", cyan)
        put_str(g, 29, 3, "'-----'", dim)

        put(g, 32, 5, "_", dim)
        put_str(g, 31, 6, "/ \\", byellow)
        put(g, 32, 7, "|", dim)
        put(g, 32, 8, "|", dim)
        if f % 4 != 0:
            for lx, ly in [(28, 7), (30, 7), (26, 8), (29, 8)]:
                put(g, lx, ly, "'", dim)

        put_str(g, 0, 12, "_" * W, dim)
        for gx in range(2, W, 5):
            put(g, gx, 13, ".", dim)

        put_str(g, 18, 9, "+===============+", yellow)
        put(g, 19, 10, "|", dim)
        put(g, 33, 10, "|", dim)
        put(g, 19, 11, "|", dim)
        put(g, 33, 11, "|", dim)

        put_str(g, 2, 10, f"[{ctx.prev_yy}]", dim)
        put_str(g, 2, 11, "|==|", dim)
        if f < 22:
            put_str(g, 7, 11, "[_]", dim)
        elif f < 29:
            put_str(g, 7, 11, random.choice([". .", "' '", " . "]), dim)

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

        if f < 50:
            put(g, 15, 8, "o", bwhite)
            arm = "-" if (f // 4) % 2 == 0 else "_"
            put_str(g, 15, 9, f"|{arm}", white)
            put(g, 15, 10, "|", white)
            put_str(g, 15, 11, "|\\", white)
        else:
            put(g, 10, 9, "o", bwhite)
            put_str(g, 9, 10, "-|\\", white)
            put_str(g, 9, 11, "/ \\", white)

        if 32 <= f < 50:
            draw_spark(g, 27, 8, f, ctx, bright=True)
        elif 50 <= f < 58:
            t = (f - 50) / 7.0
            sx = int(round(27 + (8 - 27) * t))
            sy = int(round(8 - math.sin(t * math.pi) * 3.0))
            draw_spark(g, sx, sy, f, ctx, bright=True)
            if t > 0.15:
                tx = int(round(27 + (8 - 27) * (t - 0.14)))
                ty = int(round(8 - math.sin((t - 0.14) * math.pi) * 3.0))
                put(g, tx, ty, ".", yellow)
        elif f >= 58:
            draw_spark(g, 8, 9, f, ctx, bright=True)

        status = f"DEC 31, {ctx.prev_str} | {clock_str} {ctx.tz_label}"[:W]
        render_frame(g, "ACT I : THE QUIET DESK", 0, caption_line(f, total, beats), status, ctx, term)
        time.sleep(0.11 / ctx.speed)


def scene_walk(ctx: AppContext, term: TermState) -> None:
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

        for i, (sx, sy) in enumerate(snow):
            wx = (sx - f * (dx_wind if i % 2 else 1) + (i * 3)) % W
            wy = (sy + (f // (3 if windy else 4))) % 11
            put(g, wx, wy, "-" if windy and i % 3 == 0 else ".", dim if i % 2 else white)

        if windy:
            for wy in (2, 5, 8, 9):
                wx = (W - 1) - ((f * 5 + wy * 7) % (W + 8))
                put_str(g, wx, wy, "~~~", cyan if wy == 8 else dim)

        put_str(g, 0, 11, "_" * W, dim)
        put_str(g, 1, 8, f"[{ctx.prev_str}]", dim)
        for sy in (9, 10):
            put_str(g, 3, sy, "||", dim)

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
            tx = 8 + int(round((f / 23.0) * 8))
            foot_end = tx
            draw_traveler(g, tx, 10, ctx, stride=f // 2, holding_spark=True, tick=f)
        elif f <= 41:
            tx = 16
            foot_end = tx
            draw_traveler(g, tx, 10, ctx, shielding=True, holding_spark=True, tick=f)
        elif f < 57:
            tx = 16 + int(round(((f - 41) / 15.0) * 17))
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

        for px in range(8, foot_end + 1, 2):
            put(g, px, 12, ".", dim)

        status = "VESSEL BOARDED | READY AT GATE" if boarded else f"DEC 31, {ctx.prev_str} | 23:59 {ctx.tz_label}"[:W]
        render_frame(g, "ACT II : THE WALK", 1, caption_line(f, total, beats), status, ctx, term)
        time.sleep(0.105 / ctx.speed)


def scene_liftoff(ctx: AppContext, term: TermState) -> None:
    stars = [(random.randint(1, W - 2), random.randint(0, 4)) for _ in range(12)]
    dy_steps = [0, 1, 2, 3, 4, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27]
    total = 33 + len(dy_steps)
    beats = fmt_beats(ctx.theme.beats["liftoff"], ctx)
    dim = ctx.colors.token("dim")
    yellow = ctx.colors.token("yellow")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")
    cyan = ctx.colors.token("cyan")
    bcyan = ctx.colors.token("bold_cyan")
    byellow = ctx.colors.token("bold_yellow")
    sky_top, sky_bot = ctx.theme.scene_sky[2]

    for f in range(total):
        g = new_grid()
        shake_x = 0
        shake_y = 0

        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "." if (f + i) % 3 else "*", dim if (f + i) % 2 else white)

        put_str(g, 0, 12, "_" * W, dim)
        put_str(g, 23, 12, "=====", yellow)
        put_str(g, 3, 10, f"[{ctx.prev_str}]", dim)
        put_str(g, 5, 11, "||", dim)

        heat = 0.0 if f < 11 else min(1.0, (f - 10) / 30.0)
        sky_ov = (sky_top, lerp_rgb(sky_top, sky_bot, 0.3 + heat * 0.7))

        if f < 33:
            digit = "3" if f < 11 else ("2" if f < 22 else "1")
            phase = f % 11
            d_col = [ctx.colors.token("bold_cyan"), byellow, ctx.colors.token("bold_green")][f // 11]
            draw_big(g, digit, 8, 4, d_col)

            if phase < 4:
                put_str(g, 6, 6, ">", bwhite)
                put_str(g, 14, 6, "<", bwhite)
            elif phase < 8:
                put_str(g, 5, 6, ">>", cyan)
                put_str(g, 13, 6, "<<", cyan)

            if f >= 11:
                if f >= 22 and f % 2 == 0:
                    shake_x = random.choice([-1, 1])
                elif f % 3 == 0:
                    shake_x = random.choice([-1, 0, 1])

            draw_rocket(g, 25, 6, ctx, tick=f, rumble=(f >= 11), lit=True)

            if f >= 11:
                reach = 5 if f < 22 else 11
                for dx in range(-reach, reach + 1):
                    if abs(dx) >= 2 and (f + abs(dx)) % 2 == 0:
                        put(g, 25 + dx, 12, random.choice(["~", "(", ")"]), white if f >= 22 else dim)
                        put(g, 25 + dx, 13, random.choice([".", "~"]), dim)

            state = "SYSTEMS LIVE" if digit == "3" else ("IGNITION" if digit == "2" else "FULL THRUST")
            status = f"T-MINUS 00:0{digit}   |   {state}"
        else:
            step = f - 33
            ry = 6 - dy_steps[step]
            if step < 6:
                shake_x = random.choice([-1, 1])
                shake_y = random.choice([0, 1]) if step < 3 else 0

            draw_rocket(g, 25, ry, ctx, tick=f, plume_to=12, lit=True)

            for dx in range(-22, 13):
                if random.random() < 0.55:
                    col = yellow if abs(dx) < 5 else (white if abs(dx) < 9 else dim)
                    put(g, 25 + dx, 12, random.choice(["~", "*", ")"]), col)
                    put(g, 25 + dx, 13, random.choice(["~", "."]), dim)

            put_str(g, 5, 6, "LIFTOFF!", byellow if f % 2 == 0 else bwhite)
            put_str(g, 5, 8, f"{ctx.prev_str}->{ctx.target_yy}", bcyan)
            status = f"CLEARING {ctx.prev_str}  |  ASCENDING"

        render_frame(g, "ACT III : LIFTOFF", 2, caption_line(f, total, beats), status, ctx, term, shake_x=shake_x, shake_y=shake_y, sky_override=sky_ov)
        time.sleep(0.105 / ctx.speed)


def scene_crossing(ctx: AppContext, term: TermState) -> None:
    stars = [[random.randint(3, W - 4), random.randint(0, H - 1), random.choice([1, 1, 2])] for _ in range(24)]
    total = 76
    beats = fmt_beats(ctx.theme.beats["crossing"], ctx)
    dim = ctx.colors.token("dim")
    cyan = ctx.colors.token("cyan")
    yellow = ctx.colors.token("yellow")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")
    sky_dark_top, sky_dark_bot = ctx.theme.scene_sky[3]
    dawn_top, dawn_bot = ctx.theme.scene_sky[4]

    for f in range(total):
        g = new_grid()
        pause = 26 <= f < 52

        if not pause:
            for y in range(H):
                ch = "|" if (y + f) % 3 == 0 else ":"
                col = cyan if (y + f) % 4 == 0 else dim
                put(g, 2, y, ch, col)
                put(g, W - 3, y, ch, col)

        for i, st in enumerate(stars):
            if pause:
                if f % 6 == 0 and i % 3 == 0:
                    st[1] = (st[1] + 1) % H
                put(g, st[0], st[1], "*" if (f + i) % 9 == 0 else ".", dim if i % 2 else white)
            else:
                st[1] += st[2]
                if st[1] >= H:
                    st[1] = 0
                    st[0] = random.randint(3, W - 4)
                ch = "|" if st[2] == 2 else "."
                col = bwhite if st[2] == 2 and i % 4 == 0 else (cyan if st[2] == 2 else dim)
                put(g, st[0], st[1], ch, col)

        if f < 20:
            y_prev = int(f * 0.72)
            put_center(g, y_prev, f"-- {ctx.prev_str} --", dim)

        sky_ov = None
        if f < 26:
            rx = 19 + int(round(math.sin(f * 0.42) * 2))
            ry = 5 + (1 if (f // 4) % 2 == 0 else 0)
            draw_rocket(g, rx, ry, ctx, tick=f, plume_to=H - 1, lit=True)
        elif pause:
            ry = 4 + (1 if (f // 9) % 2 == 0 else 0)
            draw_rocket(g, 19, ry, ctx, tick=f, plume_to=None, lit=True)
            if f < 30:
                put(g, 19, ry + 6, random.choice(["'", "."]), dim)
            pt = (f - 26) / 25.0
            sx = int(round(22 + math.sin(pt * math.pi) * 5))
            sy = int(round(ry + 2 - pt * 2.5))
            draw_spark(g, sx, sy, f, ctx, bright=True)
        else:
            gp = (f - 52) / 23.0
            sky_ov = (lerp_rgb(sky_dark_top, dawn_top, gp), lerp_rgb(sky_dark_bot, dawn_bot, gp))
            wing = int(gp * 11)
            gy = min(3, int(gp * 4))
            gate = ("=" * wing) + f"[ {ctx.target_str} ]" + ("=" * wing)
            gcol = ctx.colors.grad_fg(ctx.theme.border_start, ctx.theme.border_end, (f % 10) / 9.0, bold=True, fallback="bold_yellow" if f % 2 == 0 else "bold_cyan")
            put_center(g, gy, gate, gcol)
            if gp > 0.35:
                put_center(g, gy + 1, "-" * min(W - 6, wing * 2 + 4), yellow)

            draw_rocket(g, 19, 6, ctx, tick=f, plume_to=H - 1, lit=True)
            lead_y = max(gy + 1, int(round(5 - gp * 3)))
            draw_spark(g, 19, lead_y, f, ctx, bright=True)

            if f >= 70:
                rad = (f - 69) * 2.6
                for y in range(H):
                    for x in range(W):
                        d = math.hypot((x - 19) / 1.9, y - 3)
                        if abs(d - rad) < 1.25:
                            put(g, x, y, random.choice(["*", "+"]), bwhite)

        prog = f / (total - 1)
        blen = 20
        filled = int(round(prog * blen))
        bar = "=" * filled + "-" * (blen - filled)
        render_frame(g, "ACT IV : BETWEEN YEARS", 3, caption_line(f, total, beats), f"{ctx.prev_str} [{bar}] {ctx.target_str}", ctx, term, sky_override=sky_ov)
        time.sleep(0.095 / ctx.speed)


def scene_arrival(ctx: AppContext, term: TermState, endless: bool = False) -> None:
    stars = [(random.randint(0, W - 1), random.randint(0, 10)) for _ in range(18)]
    bursts: list[dict[str, Any]] = []
    beats = fmt_beats(ctx.theme.beats["arrival"], ctx)
    loop_beats = fmt_beats(ctx.theme.closing_loop_beats, ctx)
    limit = 82
    f = 0

    dim = ctx.colors.token("dim")
    yellow = ctx.colors.token("yellow")
    white = ctx.colors.token("white")
    bwhite = ctx.colors.token("bold_white")
    cyan = ctx.colors.token("cyan")
    total_w = len(ctx.target_str) * 6 - 1
    start_x = max(0, (W - total_w) // 2)

    while endless or f < limit:
        g = new_grid()

        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "*" if (f + i) % 6 == 0 else ".", dim if (f + i) % 2 else white)

        if f < 9:
            sy = int(round(10 - f * 0.85))
            draw_spark(g, 19, sy, f, ctx, bright=True)
            if f >= 1:
                put(g, 19, min(H - 1, sy + 1), ".", yellow)
            if f >= 2:
                put(g, 19, min(H - 1, sy + 2), "'", dim)
        elif f == 9:
            bursts.append({
                "state": "burst",
                "x": 19.0,
                "y": 3.0,
                "ty": 3.0,
                "age": 0,
                "max_age": 7,
                "col": ctx.colors.fg_rgb(ctx.theme.spark_colors[0], bold=True, fallback="bold_yellow"),
                "ch": "*",
            })

        if f >= 15 and f % 7 == 0:
            tx = random.choice(list(range(4, 11)) + list(range(27, 34)) + [19])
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

        draw_skyline(g, ctx.theme.buildings, lit_phase=max(0, f - 10), canvas_h=H, ctx=ctx, tick=f)

        if f >= 12:
            rows_shown = min(5, f - 11)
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

        done, cd_str, footer = year_status(ctx)
        if f >= 17:
            welcome = fmt_text(ctx.theme.welcome_template, ctx)
            wcol = ctx.colors.grad_fg(ctx.theme.spark_colors[0], ctx.theme.border_end, (f % 8) / 7.0, bold=True, fallback="bold_yellow" if f % 2 == 0 else "bold_white")
            put_center(g, 8, welcome, wcol, pad=1)
        if f >= 21:
            put_center(g, 10, cd_str if done else f"{cd_str} -> {ctx.target_str}", cyan, pad=1)

        if f < limit:
            sub = caption_line(f, limit, beats)
        else:
            sub = caption_line((f - limit) % 68, 68, loop_beats)

        render_frame(g, "ACT V : FIRST LIGHT", 4, sub, footer, ctx, term)
        time.sleep(0.11 / ctx.speed)
        f += 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="5-act ASCII New Year animation for Termux / terminals.")
    p.add_argument("--scene", type=int, choices=[1, 2, 3, 4, 5], default=None, help="只播放指定幕數 (1..5)")
    p.add_argument("--once", action="store_true", help="播放一次後結束")
    p.add_argument("--fast", action="store_true", help="以 1.6 倍速播放")
    p.add_argument("--theme", choices=sorted(THEMES.keys()), default=None, help="選擇內建主題 (midnight/dawn/cyber)")
    p.add_argument("--config", type=str, default=None, help="載入 JSON 主題／字幕／建築群覆寫檔")
    p.add_argument("--dump-config", nargs="?", const="-", default=None, metavar="PATH", help="匯出目前主題 JSON 範本後離開")
    p.add_argument("--tz", type=str, default="auto", help="時區設定，預設 auto（或 +08:00、UTC、Asia/Hong_Kong）")
    p.add_argument("--target-year", type=str, default="auto", help="目標年份，預設 auto（自動偵測今年 + 1）")
    p.add_argument("--no-center", action="store_true", help="停用終端機視窗自動置中")
    color_grp = p.add_mutually_exclusive_group()
    color_grp.add_argument("--no-color", action="store_true", help="純黑白 ASCII 模式")
    color_grp.add_argument("--truecolor", action="store_true", help="強制啟用 24-bit TrueColor 漸層")
    color_grp.add_argument("--basic-color", action="store_true", help="強制使用標準 16 色 ANSI")
    return p


def load_theme(args: argparse.Namespace) -> ThemeConfig:
    theme_name = args.theme or "midnight"
    external_data: dict[str, Any] | None = None

    if args.config:
        try:
            with open(args.config, "r", encoding="utf-8") as fh:
                external_data = json.load(fh)
        except (OSError, json.JSONDecodeError) as exc:
            sys.stderr.write(f"讀取設定檔失敗：{exc}\n")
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
            sys.stderr.write(f"設定檔格式有誤：{exc}\n")
            sys.exit(1)
    return theme


def build_context(args: argparse.Namespace) -> AppContext:
    theme = load_theme(args)
    colors = ColorEngine(detect_color_mode(args))

    try:
        tzinfo, tz_label = parse_tz(args.tz)
    except ValueError as exc:
        sys.stderr.write(f"{exc}\n")
        sys.exit(1)

    now = datetime.datetime.now(tz=tzinfo)
    if str(args.target_year).strip().lower() == "auto":
        # Lock target year once at startup so crossing midnight triggers arrival instead of skipping a year
        target_year = now.year + 1
    else:
        try:
            target_year = int(args.target_year)
            if not (1970 <= target_year <= 9999):
                raise ValueError
        except ValueError:
            sys.stderr.write("--target-year 必須是 'auto' 或 1970..9999 的整數\n")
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
        tz_label=tz_label,
        start_dt=datetime.datetime(prev_year, 1, 1, 0, 0, 0, tzinfo=tzinfo),
        target_dt=datetime.datetime(target_year, 1, 1, 0, 0, 0, tzinfo=tzinfo),
        speed=1.6 if args.fast else 1.0,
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
            sys.stdout.write(f"已匯出主題設定到 {args.dump_config}\n")
        return

    ctx = build_context(args)
    term = TermState(center=not args.no_center)

    scenes: dict[int, Callable[[], None]] = {
        1: lambda: scene_desk(ctx, term),
        2: lambda: scene_walk(ctx, term),
        3: lambda: scene_liftoff(ctx, term),
        4: lambda: scene_crossing(ctx, term),
        5: lambda: scene_arrival(ctx, term, endless=(args.scene == 5 and not args.once)),
    }

    sys.stdout.write("\033[2J\033[H\033[?25l")
    sys.stdout.flush()
    try:
        while True:
            if args.scene is not None:
                scenes[args.scene]()
            else:
                for num in (1, 2, 3, 4, 5):
                    scenes[num]()
            if args.once:
                break
    except KeyboardInterrupt:
        pass
    finally:
        size = shutil.get_terminal_size(fallback=(FRAME_W, FRAME_H))
        pad_y = max(0, (size.lines - FRAME_H) // 2) if term.center else 0
        exit_row = min(size.lines, pad_y + FRAME_H + 1)
        sys.stdout.write(f"{RESET}\033[{exit_row};1H\033[?25h\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()