#!/usr/bin/env python3
import datetime
import math
import random
import sys
import time

W = 38  # Inner width (40 columns total with borders)
H = 14  # Inner animation canvas height

START_2026 = datetime.datetime(2026, 1, 1, 0, 0, 0)
TARGET_2027 = datetime.datetime(2027, 1, 1, 0, 0, 0)

# ANSI styles
RESET = "\033[0m"
DIM = "\033[2m"
CYAN = "\033[96m"
YELLOW = "\033[93m"
GREEN = "\033[92m"
MAGENTA = "\033[95m"
RED = "\033[91m"
WHITE = "\033[97m"
BOLD_CYAN = "\033[1;96m"
BOLD_YELLOW = "\033[1;93m"
BOLD_GREEN = "\033[1;92m"
BOLD_MAGENTA = "\033[1;95m"
BOLD_RED = "\033[1;91m"
BOLD_WHITE = "\033[1;97m"

BIG = {
    "0": [" ### ", "#   #", "#   #", "#   #", " ### "],
    "1": ["  #  ", " ##  ", "  #  ", "  #  ", " ### "],
    "2": [" ### ", "#   #", "  ## ", " #   ", "#####"],
    "3": ["#### ", "    #", " ### ", "    #", "#### "],
    "7": ["#####", "   # ", "  #  ", " #   ", " #   "],
}

ROCKET = [
    "  ^  ",
    " / \\ ",
    " |.| ",
    " |2| ",
    " |7| ",
    "/|_|\\",
]

FIRE_PALETTE = [BOLD_YELLOW, BOLD_CYAN, BOLD_MAGENTA, BOLD_GREEN, BOLD_WHITE]

# (x, width, height above bottom row)
BUILDINGS = [
    (1, 5, 2),
    (7, 4, 3),
    (12, 6, 2),
    (21, 5, 3),
    (27, 4, 2),
    (32, 5, 3),
]


def new_grid():
    return [[(" ", "") for _ in range(W)] for _ in range(H)]


def put(grid, x, y, ch, col=""):
    if 0 <= x < W and 0 <= y < H:
        grid[y][x] = (ch, col)


def put_str(grid, x, y, text, col=""):
    for i, ch in enumerate(text):
        put(grid, x + i, y, ch, col)


def put_center(grid, y, text, col="", pad=0):
    x = (W - len(text)) // 2
    if pad > 0:
        put_str(grid, x - pad, y, " " * (len(text) + pad * 2), "")
    put_str(grid, x, y, text, col)


def draw_big(grid, text, x, y, col, gap=1, max_rows=5):
    cursor = x
    for ch in text:
        glyph = BIG[ch]
        for r in range(min(max_rows, len(glyph))):
            for c, px in enumerate(glyph[r]):
                if px != " ":
                    put(grid, cursor + c, y + r, px, col)
        cursor += 5 + gap


def draw_spark(grid, x, y, tick, bright=True):
    if bright:
        ch = "*" if (tick // 2) % 2 == 0 else "+"
        col = BOLD_YELLOW if tick % 2 == 0 else BOLD_WHITE
    else:
        ch = "." if tick % 3 == 0 else "+"
        col = YELLOW if tick % 2 == 0 else DIM
    put(grid, x, y, ch, col)


def draw_traveler(grid, tx, base_y, stride=0, holding_spark=True, shielding=False, tick=0, climb=False):
    """Draw a 3-row traveler standing on row base_y + 1."""
    head_y = base_y - 2
    body_y = base_y - 1
    legs_y = base_y

    if climb:
        put(grid, tx, head_y, "o", BOLD_WHITE)
        put_str(grid, tx - 1, body_y, "/|/", WHITE)
        put_str(grid, tx - 1, legs_y, " / ", WHITE)
        return

    if shielding:
        put(grid, tx, head_y, "o", BOLD_WHITE)
        put_str(grid, tx - 1, body_y, "/|)", WHITE)
        put_str(grid, tx - 1, legs_y, "/ \\", WHITE)
        if holding_spark:
            draw_spark(grid, tx + 1, head_y, tick, bright=(tick % 4 != 0))
        return

    legs = ["/ \\", " | ", "/| "]
    put(grid, tx, head_y, "o", BOLD_WHITE)
    if holding_spark:
        put_str(grid, tx - 1, body_y, "/|-", WHITE)
        draw_spark(grid, tx + 2, body_y, tick, bright=True)
    else:
        put_str(grid, tx - 1, body_y, "/|\\", WHITE)
    put_str(grid, tx - 1, legs_y, legs[stride % len(legs)], WHITE)


def draw_rocket(grid, rx, ry, tick=0, plume_to=None, rumble=False, lit=False):
    for r, row in enumerate(ROCKET):
        for c, ch in enumerate(row):
            if ch == " ":
                continue
            if r == 2 and ch == ".":
                if lit:
                    put(grid, rx - 2 + c, ry + r, "*", BOLD_YELLOW if tick % 2 == 0 else BOLD_WHITE)
                else:
                    put(grid, rx - 2 + c, ry + r, ".", DIM)
                continue
            if r == 0:
                col = BOLD_RED
            elif ch in ("2", "7"):
                col = BOLD_CYAN
            elif r == 5:
                col = YELLOW
            else:
                col = WHITE
            put(grid, rx - 2 + c, ry + r, ch, col)

    if rumble and plume_to is None:
        sparks = ["*v*", ":*:", "v*v", ".*."]
        s = sparks[tick % len(sparks)]
        put_str(grid, rx - 1, ry + 6, s, BOLD_YELLOW if tick % 2 == 0 else BOLD_RED)

    if plume_to is not None:
        start_y = max(0, ry + 6)
        end_y = min(H - 1, plume_to)
        for y in range(start_y, end_y + 1):
            dist = y - (ry + 6)
            if dist <= 1:
                put(grid, rx, y, "#" if tick % 2 == 0 else "V", BOLD_WHITE)
                put(grid, rx - 1, y, "*", BOLD_YELLOW)
                put(grid, rx + 1, y, "*", BOLD_YELLOW)
            elif dist <= 4:
                put(grid, rx, y, "*" if (tick + y) % 2 == 0 else "|", BOLD_YELLOW)
                if (tick + y) % 2 == 0:
                    put(grid, rx - 1, y, ":", BOLD_RED)
                    put(grid, rx + 1, y, ":", BOLD_RED)
            else:
                ch = random.choice([".", ":", "'"])
                ox = random.choice([-2, -1, 0, 1, 2])
                put(grid, rx + ox, y, ch, DIM if ch == "'" else YELLOW)


def format_header(act_label, act_index, total_acts=5):
    pips = "[" + "".join(
        "*" if i == act_index else ("=" if i < act_index else ".")
        for i in range(total_acts)
    ) + "]"
    space = W - len(act_label) - len(pips) - 2
    if space < 1:
        return f" {act_label[:W - len(pips) - 3]} {pips} "[:W].ljust(W)
    return f" {act_label}" + (" " * space) + f"{pips} "


def caption_line(frame, total, beats):
    """Reveal each beat smoothly via typewriter without horizontal jitter."""
    active_idx = 0
    for i, (start_frame, _) in enumerate(beats):
        if frame >= start_frame:
            active_idx = i
    start_f, text = beats[active_idx]
    end_f = beats[active_idx + 1][0] if active_idx + 1 < len(beats) else total
    span = max(1, end_f - start_f)
    local_prog = (frame - start_f) / span
    # Type over the first 40% of the beat, then hold steady for comfortable reading
    reveal = min(1.0, local_prog / 0.40)
    shown_len = int(math.floor(len(text) * reveal))
    pad_left = max(0, (W - len(text)) // 2)
    return (" " * pad_left + text[:shown_len])[:W].ljust(W)


def year_status():
    now = datetime.datetime.now()
    if now >= TARGET_2027:
        return True, "HAPPY NEW YEAR 2027!", "2027 HAS ARRIVED!"

    total = (TARGET_2027 - START_2026).total_seconds()
    elapsed = max(0.0, min(total, (now - START_2026).total_seconds()))
    ratio = elapsed / total
    pct = ratio * 100.0

    rem = max(0, int((TARGET_2027 - now).total_seconds()))
    days, r = divmod(rem, 86400)
    hrs, r = divmod(r, 3600)
    mins, secs = divmod(r, 60)

    bar_len = 18
    filled = min(bar_len - 1, int(bar_len * ratio))
    bar = "#" * filled + "." * (bar_len - filled)
    return (
        False,
        f"T-{days:02d}d {hrs:02d}h {mins:02d}m {secs:02d}s",
        f"2026 [{bar}] {pct:5.1f}%",
    )


def render_frame(grid, act_label, act_index, subtitle, status_line, use_color, shake_x=0, shake_y=0):
    top = "+" + "-" * W + "+"
    h_text = format_header(act_label, act_index)
    s_text = subtitle[:W].ljust(W)
    f_text = status_line[:W].center(W)
    hint = "Ctrl+C exit | --scene 1..5 | --fast".center(W + 2)

    if use_color:
        border = f"{CYAN}|{RESET}"
        lines = [
            f"{CYAN}{top}{RESET}\033[K",
            f"{border}{BOLD_YELLOW}{h_text}{RESET}{border}\033[K",
            f"{CYAN}{top}{RESET}\033[K",
        ]
    else:
        lines = [f"{top}\033[K", f"|{h_text}|\033[K", f"{top}\033[K"]

    for y in range(H):
        src_y = y - shake_y
        if not use_color:
            row_chars = []
            for x in range(W):
                src_x = x - shake_x
                if 0 <= src_x < W and 0 <= src_y < H:
                    row_chars.append(grid[src_y][src_x][0])
                else:
                    row_chars.append(" ")
            lines.append("|" + "".join(row_chars) + "|\033[K")
        else:
            parts = []
            last_col = ""
            for x in range(W):
                src_x = x - shake_x
                if 0 <= src_x < W and 0 <= src_y < H:
                    ch, col = grid[src_y][src_x]
                else:
                    ch, col = " ", ""
                if col != last_col:
                    parts.append(RESET + col if col else RESET)
                    last_col = col
                parts.append(ch)
            if last_col:
                parts.append(RESET)
            lines.append(f"{border}{''.join(parts)}{border}\033[K")

    if use_color:
        lines.extend([
            f"{CYAN}{top}{RESET}\033[K",
            f"{border}{BOLD_WHITE}{s_text}{RESET}{border}\033[K",
            f"{border}{GREEN}{f_text}{RESET}{border}\033[K",
            f"{CYAN}{top}{RESET}\033[K",
            f"{DIM}{hint}{RESET}\033[K",
        ])
    else:
        lines.extend([
            f"{top}\033[K",
            f"|{s_text}|\033[K",
            f"|{f_text}|\033[K",
            f"{top}\033[K",
            f"{hint}\033[K",
        ])

    sys.stdout.write("\033[H" + "\n".join(lines))
    sys.stdout.flush()


def scene_desk(use_color, speed):
    """Act I: The quiet night before, sorting 2026 and finding the spark."""
    total = 64
    snow = [(random.randint(0, 10), random.randint(0, 4)) for _ in range(7)]
    beats = [
        (0, "Dec 31, 2026. One quiet hour left."),
        (16, "Sorting what the year taught."),
        (32, "Set down the extra weight."),
        (48, "Keep the one bright spark."),
    ]
    clocks = ["23:55", "23:56", "23:57", "23:58"]

    for f in range(total):
        g = new_grid()

        # Night window with moon and drifting snow
        put_str(g, 1, 1, "+-----------+", DIM)
        for wy in range(2, 7):
            put(g, 1, wy, "|", DIM)
            put(g, 13, wy, "|", DIM)
        put_str(g, 1, 7, "+-----------+", DIM)
        put(g, 5, 3, "(", BOLD_YELLOW)
        put(g, 10, 2, "*", WHITE if f % 5 else BOLD_WHITE)
        for sx, sy in snow:
            wx = 2 + ((sx - f // 5) % 11)
            wy = 2 + ((sy + f // 4) % 5)
            if (wx, wy) != (5, 3) and (wx, wy) != (10, 2):
                put(g, wx, wy, ".", DIM if (wx + wy) % 2 else WHITE)

        # Digital wall clock quietly edging toward midnight
        clock_str = clocks[min(3, f // 16)]
        colon = ":" if (f // 3) % 2 == 0 else " "
        shown_clock = clock_str.replace(":", colon)
        put_str(g, 29, 1, ".-----.", DIM)
        put_str(g, 29, 2, f"|{shown_clock}|", CYAN)
        put_str(g, 29, 3, "'-----'", DIM)

        # Warm desk lamp & cone of light
        put(g, 32, 5, "_", DIM)
        put_str(g, 31, 6, "/ \\", BOLD_YELLOW)
        put(g, 32, 7, "|", DIM)
        put(g, 32, 8, "|", DIM)
        if f % 4 != 0:
            for lx, ly in [(28, 7), (30, 7), (26, 8), (29, 8)]:
                put(g, lx, ly, "'", DIM)

        # Room floor and grain
        put_str(g, 0, 12, "_" * W, DIM)
        for gx in range(2, W, 5):
            put(g, gx, 13, ".", DIM)

        # Desk frame
        put_str(g, 18, 9, "+===============+", YELLOW)
        put(g, 19, 10, "|", DIM)
        put(g, 33, 10, "|", DIM)
        put(g, 19, 11, "|", DIM)
        put(g, 33, 11, "|", DIM)

        # Clutter box marked [26] stays packed; smaller clutter dissolves
        put_str(g, 2, 10, "[26]", DIM)
        put_str(g, 2, 11, "|==|", DIM)
        if f < 22:
            put_str(g, 7, 11, "[_]", DIM)
        elif f < 29:
            put_str(g, 7, 11, random.choice([". .", "' '", " . "]), DIM)

        # Shrinking stack of 2026 notes on the desk
        if f < 18:
            put_str(g, 21, 7, "___", WHITE)
            put_str(g, 21, 8, "===", WHITE)
        elif f < 34:
            put_str(g, 21, 8, "===", WHITE)
        else:
            put_str(g, 21, 8, "---", DIM)

        # Chair
        for cy in (9, 10, 11):
            put(g, 13, cy, "|", DIM)
        put(g, 14, 10, "_", DIM)

        # Character seated writing, then standing by the window with the spark
        if f < 50:
            put(g, 15, 8, "o", BOLD_WHITE)
            arm = "-" if (f // 4) % 2 == 0 else "_"
            put_str(g, 15, 9, f"|{arm}", WHITE)
            put(g, 15, 10, "|", WHITE)
            put_str(g, 15, 11, "|\\", WHITE)
        else:
            put(g, 10, 9, "o", BOLD_WHITE)
            put_str(g, 9, 10, "-|\\", WHITE)
            put_str(g, 9, 11, "/ \\", WHITE)

        # Keepsake spark: blooms under lamp, arcs over into the traveler's hand
        if 32 <= f < 50:
            draw_spark(g, 27, 8, f, bright=True)
        elif 50 <= f < 58:
            t = (f - 50) / 7.0
            sx = int(round(27 + (8 - 27) * t))
            sy = int(round(8 - math.sin(t * math.pi) * 3.0))
            draw_spark(g, sx, sy, f, bright=True)
            # Soft glowing trail behind the leaping spark
            if t > 0.15:
                tx = int(round(27 + (8 - 27) * (t - 0.14)))
                ty = int(round(8 - math.sin((t - 0.14) * math.pi) * 3.0))
                put(g, tx, ty, ".", YELLOW)
        elif f >= 58:
            draw_spark(g, 8, 9, f, bright=True)

        render_frame(
            g,
            "ACT I : THE QUIET DESK",
            0,
            caption_line(f, total, beats),
            f"DEC 31, 2026   |   TIME: {clock_str}",
            use_color,
        )
        time.sleep(0.11 / speed)


def scene_walk(use_color, speed):
    """Act II: Walking through winter night toward the 2027 vessel."""
    total = 72
    snow = [(random.randint(0, W - 1), random.randint(0, 10)) for _ in range(18)]
    beats = [
        (0, "The road past 2026 is quiet."),
        (22, "A cold wind tests the spark."),
        (40, "Shield the light. Keep moving."),
        (58, "Hatch closed. Cabin light on."),
    ]

    for f in range(total):
        g = new_grid()
        windy = 24 <= f <= 41
        dx_wind = 2 if windy else 0

        # Falling snow (slants heavily during wind gust)
        for i, (sx, sy) in enumerate(snow):
            wx = (sx - f * (dx_wind if i % 2 else 1) + (i * 3)) % W
            wy = (sy + (f // (3 if windy else 4))) % 11
            put(g, wx, wy, "-" if windy and i % 3 == 0 else ".", DIM if i % 2 else WHITE)

        # Wind streaks sweeping past the traveler
        if windy:
            for wy in (2, 5, 8, 9):
                wx = (W - 1) - ((f * 5 + wy * 7) % (W + 8))
                put_str(g, wx, wy, "~~~", CYAN if wy == 8 else DIM)

        # Snowy ground & signpost leaving 2026 behind
        put_str(g, 0, 11, "_" * W, DIM)
        put_str(g, 1, 8, "[2026]", DIM)
        for sy in (9, 10):
            put_str(g, 3, sy, "||", DIM)

        # Distant waiting launch gantry & rocket
        put_str(g, 27, 11, "=====", YELLOW)
        for gy in range(5, 11):
            put_str(g, 34, gy, "H=", DIM)
        put(g, 34, 4, "+" if (f // 3) % 2 == 0 else ".", BOLD_YELLOW)

        boarded = f >= 65
        bridge_open = f < 68
        if bridge_open:
            put_str(g, 32, 7, "--", YELLOW)
            put_str(g, 32, 9, "--", YELLOW)

        draw_rocket(g, 29, 5, tick=f, rumble=(f >= 68), lit=boarded)

        # Determine traveler position along the story beat
        if f < 24:
            tx = 8 + int(round((f / 23.0) * 8))
            foot_end = tx
            draw_traveler(g, tx, 10, stride=f // 2, holding_spark=True, tick=f)
        elif f <= 41:
            tx = 16
            foot_end = tx
            draw_traveler(g, tx, 10, shielding=True, holding_spark=True, tick=f)
        elif f < 57:
            tx = 16 + int(round(((f - 41) / 15.0) * 17))
            foot_end = min(tx, 26)
            draw_traveler(g, tx, 10, stride=f // 2, holding_spark=True, tick=f)
        elif f < 63:
            # Climb gantry ladder
            foot_end = 26
            climb_y = 10 - int(round(((f - 57) / 5.0) * 3))
            draw_traveler(g, 33, climb_y, climb=True, holding_spark=False, tick=f)
            draw_spark(g, 32, climb_y - 2, f, bright=True)
        elif f < 65:
            # Step across the bridge into the hatch
            foot_end = 26
            bx = 32 - (f - 63)
            draw_traveler(g, bx, 7, holding_spark=False, stride=1, tick=f)
            draw_spark(g, bx - 1, 6, f, bright=True)
        else:
            foot_end = 26
            if f >= 68:
                put_str(g, 26, 12, random.choice([". ~", "~ .", " . "]), DIM)

        # Footprints trailing back to the [2026] signpost
        for px in range(8, foot_end + 1, 2):
            put(g, px, 12, ".", DIM)

        status = "VESSEL BOARDED | READY AT GATE" if boarded else "DEC 31, 2026   |   TIME: 23:59"
        render_frame(g, "ACT II : THE WALK", 1, caption_line(f, total, beats), status, use_color)
        time.sleep(0.105 / speed)


def scene_liftoff(use_color, speed):
    """Act III: Final countdown, release, and roar upward with camera shake."""
    stars = [(random.randint(1, W - 2), random.randint(0, 4)) for _ in range(12)]
    dy_steps = [0, 1, 2, 3, 4, 5, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27]
    total = 33 + len(dy_steps)
    beats = [
        (0, "3... thank what carried you here."),
        (11, "2... leave the noise on the pad."),
        (22, "1... keep the bright spark close."),
        (33, "Release. Up into the quiet dark."),
    ]

    for f in range(total):
        g = new_grid()
        shake_x = 0
        shake_y = 0

        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "." if (f + i) % 3 else "*", DIM if (f + i) % 2 else WHITE)

        put_str(g, 0, 12, "_" * W, DIM)
        put_str(g, 23, 12, "=====", YELLOW)
        put_str(g, 3, 10, "[2026]", DIM)
        put_str(g, 5, 11, "||", DIM)

        if f < 33:
            digit = "3" if f < 11 else ("2" if f < 22 else "1")
            phase = f % 11
            d_col = [BOLD_CYAN, BOLD_YELLOW, BOLD_GREEN][f // 11]
            draw_big(g, digit, 8, 4, d_col)

            if phase < 4:
                put_str(g, 6, 6, ">", BOLD_WHITE)
                put_str(g, 14, 6, "<", BOLD_WHITE)
            elif phase < 8:
                put_str(g, 5, 6, ">>", CYAN)
                put_str(g, 13, 6, "<<", CYAN)

            if f >= 11:
                if f >= 22 and f % 2 == 0:
                    shake_x = random.choice([-1, 1])
                elif f % 3 == 0:
                    shake_x = random.choice([-1, 0, 1])

            draw_rocket(g, 25, 6, tick=f, rumble=(f >= 11), lit=True)

            if f >= 11:
                reach = 5 if f < 22 else 11
                for dx in range(-reach, reach + 1):
                    if abs(dx) >= 2 and (f + abs(dx)) % 2 == 0:
                        put(g, 25 + dx, 12, random.choice(["~", "(", ")"]), WHITE if f >= 22 else DIM)
                        put(g, 25 + dx, 13, random.choice([".", "~"]), DIM)

            state = "SYSTEMS LIVE" if digit == "3" else ("IGNITION" if digit == "2" else "FULL THRUST")
            status = f"T-MINUS 00:0{digit}   |   {state}"
        else:
            step = f - 33
            ry = 6 - dy_steps[step]
            if step < 6:
                shake_x = random.choice([-1, 1])
                shake_y = random.choice([0, 1]) if step < 3 else 0

            draw_rocket(g, 25, ry, tick=f, plume_to=12, lit=True)

            for dx in range(-22, 13):
                if random.random() < 0.55:
                    col = YELLOW if abs(dx) < 5 else (WHITE if abs(dx) < 9 else DIM)
                    put(g, 25 + dx, 12, random.choice(["~", "*", ")"]), col)
                    put(g, 25 + dx, 13, random.choice(["~", "."]), DIM)

            put_str(g, 5, 6, "LIFTOFF!", BOLD_YELLOW if f % 2 == 0 else BOLD_WHITE)
            put_str(g, 5, 8, "2026->27", BOLD_CYAN)
            status = "CLEARING 2026  |  ASCENDING"

        render_frame(
            g,
            "ACT III : LIFTOFF",
            2,
            caption_line(f, total, beats),
            status,
            use_color,
            shake_x=shake_x,
            shake_y=shake_y,
        )
        time.sleep(0.105 / speed)


def scene_crossing(use_color, speed):
    """Act IV: Boost out of 2026, zero-G quiet pause, then the unfolding 2027 dawn."""
    stars = [
        [random.randint(3, W - 4), random.randint(0, H - 1), random.choice([1, 1, 2])]
        for _ in range(24)
    ]
    total = 76
    beats = [
        (0, "Leaving 2026 behind..."),
        (26, "Engines off. A quiet pause."),
        (39, "Between what was and what's next."),
        (52, "Ahead: the first light of 2027."),
    ]

    for f in range(total):
        g = new_grid()
        pause = 26 <= f < 52

        # Tunnel borders fade completely during the silent apogee pause
        if not pause:
            for y in range(H):
                ch = "|" if (y + f) % 3 == 0 else ":"
                col = CYAN if (y + f) % 4 == 0 else DIM
                put(g, 2, y, ch, col)
                put(g, W - 3, y, ch, col)

        # Starfield slows nearly to a standstill in zero gravity
        for i, st in enumerate(stars):
            if pause:
                if f % 6 == 0 and i % 3 == 0:
                    st[1] = (st[1] + 1) % H
                put(g, st[0], st[1], "*" if (f + i) % 9 == 0 else ".", DIM if i % 2 else WHITE)
            else:
                st[1] += st[2]
                if st[1] >= H:
                    st[1] = 0
                    st[0] = random.randint(3, W - 4)
                ch = "|" if st[2] == 2 else "."
                col = BOLD_WHITE if st[2] == 2 and i % 4 == 0 else (CYAN if st[2] == 2 else DIM)
                put(g, st[0], st[1], ch, col)

        # Leaving 2026 behind at the start of the boost
        if f < 20:
            y26 = int(f * 0.72)
            put_center(g, y26, "-- 2026 --", DIM)

        if f < 26:
            rx = 19 + int(round(math.sin(f * 0.42) * 2))
            ry = 5 + (1 if (f // 4) % 2 == 0 else 0)
            draw_rocket(g, rx, ry, tick=f, plume_to=H - 1, lit=True)
        elif pause:
            # Weightless drift, engine silent, keepsake spark floats free beside ship
            ry = 4 + (1 if (f // 9) % 2 == 0 else 0)
            draw_rocket(g, 19, ry, tick=f, plume_to=None, lit=True)
            if f < 30:
                put(g, 19, ry + 6, random.choice(["'", "."]), DIM)
            pt = (f - 26) / 25.0
            sx = int(round(22 + math.sin(pt * math.pi) * 5))
            sy = int(round(ry + 2 - pt * 2.5))
            draw_spark(g, sx, sy, f, bright=True)
        else:
            # Unfolding 2027 horizon gate ahead, spark leads the way upward
            gp = (f - 52) / 23.0
            wing = int(gp * 11)
            gy = min(3, int(gp * 4))
            gate = ("=" * wing) + "[ 2027 ]" + ("=" * wing)
            put_center(g, gy, gate, BOLD_YELLOW if f % 2 == 0 else BOLD_CYAN)
            if gp > 0.35:
                put_center(g, gy + 1, "-" * min(W - 6, wing * 2 + 4), YELLOW)

            draw_rocket(g, 19, 6, tick=f, plume_to=H - 1, lit=True)
            lead_y = max(gy + 1, int(round(5 - gp * 3)))
            draw_spark(g, 19, lead_y, f, bright=True)

            # Soft starburst transition into first light
            if f >= 70:
                rad = (f - 69) * 2.6
                for y in range(H):
                    for x in range(W):
                        d = math.hypot((x - 19) / 1.9, y - 3)
                        if abs(d - rad) < 1.25:
                            put(g, x, y, random.choice(["*", "+"]), BOLD_WHITE)

        prog = f / (total - 1)
        blen = 20
        filled = int(round(prog * blen))
        bar = "=" * filled + "-" * (blen - filled)
        render_frame(
            g,
            "ACT IV : BETWEEN YEARS",
            3,
            caption_line(f, total, beats),
            f"2026 [{bar}] 2027",
            use_color,
        )
        time.sleep(0.095 / speed)


def draw_skyline(grid, lit_phase):
    """Draw a quiet horizon skyline whose home windows wake up after midnight."""
    windows = [(3, 13), (9, 12), (14, 13), (23, 12), (29, 13), (34, 12)]
    for bx, bw, bh in BUILDINGS:
        roof_y = H - bh
        put_str(grid, bx, roof_y, "_" * bw, DIM)
        for y in range(roof_y + 1, H):
            put(grid, bx, y, "|", DIM)
            put(grid, bx + bw - 1, y, "|", DIM)

    # Light windows one by one as the scene blooms
    for idx, (wx, wy) in enumerate(windows):
        if lit_phase >= idx * 4:
            put(grid, wx, wy, "o" if idx % 2 == 0 else ".", BOLD_YELLOW if lit_phase % 2 == 0 or idx < 3 else YELLOW)


def scene_arrival(use_color, speed, endless=False):
    """Act V: The lone spark launches, reveals 2027, and wakes up the skyline."""
    stars = [(random.randint(0, W - 1), random.randint(0, 10)) for _ in range(18)]
    bursts = []
    beats = [
        (0, "One small spark lights the sky."),
        (15, "Every quiet step brought you here."),
        (37, "A fresh blank page opens wide."),
        (58, "Carry what matters. Begin again."),
    ]
    limit = 82
    f = 0

    while endless or f < limit:
        g = new_grid()

        # Night sky gradually twinkling to dawn
        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "*" if (f + i) % 6 == 0 else ".", DIM if (f + i) % 2 else WHITE)

        # Opening beat: the single keepsake spark rises alone and bursts first
        if f < 9:
            sy = int(round(10 - f * 0.85))
            draw_spark(g, 19, sy, f, bright=True)
            if f >= 1:
                put(g, 19, min(H - 1, sy + 1), ".", YELLOW)
            if f >= 2:
                put(g, 19, min(H - 1, sy + 2), "'", DIM)
        elif f == 9:
            bursts.append({
                "state": "burst",
                "x": 19.0,
                "y": 3.0,
                "ty": 3.0,
                "age": 0,
                "max_age": 7,
                "col": BOLD_YELLOW,
                "ch": "*",
            })

        # Subsequent celebratory bursts framing left and right
        if f >= 15 and f % 7 == 0:
            tx = random.choice(list(range(4, 11)) + list(range(27, 34)) + [19])
            ty = random.randint(1, 5)
            bursts.append({
                "state": "rise",
                "x": float(tx),
                "y": float(H - 2),
                "ty": float(ty),
                "age": 0,
                "max_age": random.randint(5, 7),
                "col": random.choice(FIRE_PALETTE),
                "ch": random.choice(["*", "+", "o", "x"]),
            })

        alive = []
        for b in bursts:
            if b["state"] == "rise":
                put(g, int(b["x"]), int(b["y"]), "|", BOLD_WHITE)
                put(g, int(b["x"]), int(b["y"]) + 1, ".", DIM)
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

        # Skyline wakes up after the first burst
        draw_skyline(g, lit_phase=max(0, f - 10))

        # First burst reveals "2027" row by row
        if f >= 12:
            rows_shown = min(5, f - 11)
            wave = [BOLD_YELLOW, BOLD_CYAN, BOLD_GREEN, BOLD_MAGENTA]
            for idx, ch in enumerate("2027"):
                draw_big(g, ch, 7 + idx * 6, 2, wave[(f // 3 + idx) % len(wave)], gap=0, max_rows=rows_shown)

        done, cd_str, footer = year_status()
        if f >= 17:
            put_center(g, 8, "*  WELCOME TO 2027  *", BOLD_YELLOW if f % 2 == 0 else BOLD_WHITE, pad=1)
        if f >= 21:
            put_center(g, 10, cd_str if done else f"{cd_str} -> 2027", CYAN, pad=1)

        if f < limit:
            sub = caption_line(f, limit, beats)
        else:
            # Gently rotate closing lines during endless --scene 5 mode
            loop_beats = [
                (0, "Carry what matters. Begin again."),
                (34, "A fresh blank page opens wide."),
            ]
            sub = caption_line((f - limit) % 68, 68, loop_beats)

        render_frame(g, "ACT V : FIRST LIGHT", 4, sub, footer, use_color)
        time.sleep(0.11 / speed)
        f += 1


def main():
    args = sys.argv[1:]
    use_color = "--no-color" not in args
    once = "--once" in args
    speed = 1.6 if "--fast" in args else 1.0

    only_scene = None
    for i, arg in enumerate(args):
        if arg == "--scene" and i + 1 < len(args) and args[i + 1] in {"1", "2", "3", "4", "5"}:
            only_scene = int(args[i + 1])
        elif arg.startswith("--scene=") and arg.split("=", 1)[1] in {"1", "2", "3", "4", "5"}:
            only_scene = int(arg.split("=", 1)[1])

    scenes = {
        1: lambda: scene_desk(use_color, speed),
        2: lambda: scene_walk(use_color, speed),
        3: lambda: scene_liftoff(use_color, speed),
        4: lambda: scene_crossing(use_color, speed),
        5: lambda: scene_arrival(use_color, speed, endless=(only_scene == 5 and not once)),
    }

    sys.stdout.write("\033[2J\033[H\033[?25l")
    sys.stdout.flush()
    try:
        while True:
            if only_scene is not None:
                scenes[only_scene]()
            else:
                for num in (1, 2, 3, 4, 5):
                    scenes[num]()
            if once:
                break
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write(RESET + "\033[?25h\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()