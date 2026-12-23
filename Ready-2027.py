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
    " |o| ",
    " |2| ",
    " |7| ",
    "/|_|\\",
]

PREP_ITEMS = [
    "Reflect on 2026",
    "Clear clutter",
    "Back up memories",
    "Set 2027 goals",
]

FIRE_PALETTE = [BOLD_YELLOW, BOLD_CYAN, BOLD_MAGENTA, BOLD_GREEN, BOLD_WHITE]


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


def draw_big(grid, text, x, y, col, gap=1):
    cursor = x
    for ch in text:
        glyph = BIG[ch]
        for r, row in enumerate(glyph):
            for c, px in enumerate(row):
                if px != " ":
                    put(grid, cursor + c, y + r, px, col)
        cursor += 5 + gap


def draw_rocket(grid, rx, ry, tick=0, plume_to=None, rumble=False):
    for r, row in enumerate(ROCKET):
        for c, ch in enumerate(row):
            if ch == " ":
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


def render_frame(grid, header, footer, use_color):
    top = "+" + "-" * W + "+"
    h_text = header[:W].center(W)
    f_text = footer[:W].center(W)
    hint = "Ctrl+C exit | --scene 1..4 | --fast".center(W + 2)

    if use_color:
        border = f"{CYAN}|{RESET}"
        lines = [
            f"{CYAN}{top}{RESET}\033[K",
            f"{border}{BOLD_YELLOW}{h_text}{RESET}{border}\033[K",
            f"{CYAN}{top}{RESET}\033[K",
        ]
    else:
        lines = [f"{top}\033[K", f"|{h_text}|\033[K", f"{top}\033[K"]

    for row in grid:
        if not use_color:
            lines.append("|" + "".join(ch for ch, _ in row) + "|\033[K")
        else:
            parts = []
            last_col = ""
            for ch, col in row:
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
            f"{border}{GREEN}{f_text}{RESET}{border}\033[K",
            f"{CYAN}{top}{RESET}\033[K",
            f"{DIM}{hint}{RESET}\033[K",
        ])
    else:
        lines.extend([
            f"{top}\033[K",
            f"|{f_text}|\033[K",
            f"{top}\033[K",
            f"{hint}\033[K",
        ])

    sys.stdout.write("\033[H" + "\n".join(lines))
    sys.stdout.flush()


def scene_prep(use_color, speed):
    stars = [(random.randint(23, W - 2), random.randint(0, 3)) for _ in range(7)]
    total = 52
    for f in range(total):
        g = new_grid()
        prog = f / (total - 1)
        done = min(len(PREP_ITEMS), int(prog * (len(PREP_ITEMS) + 0.6)))
        spin = "|/-\\"[f % 4]

        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "*" if (f + i) % 5 == 0 else ".", DIM if (f + i) % 2 else WHITE)

        put_str(g, 2, 2, "2027 PRE-FLIGHT:", BOLD_CYAN)
        for i, label in enumerate(PREP_ITEMS):
            if i < done:
                put_str(g, 2, 4 + i, f"[x] {label}", BOLD_GREEN)
            elif i == done:
                put_str(g, 2, 4 + i, f"[{spin}] {label}", BOLD_YELLOW)
            else:
                put_str(g, 2, 4 + i, f"[ ] {label}", DIM)

        filled = int(round(prog * 12))
        bar = "#" * filled + "." * (12 - filled)
        put_str(g, 2, 10, f"FUEL [{bar}]", BOLD_GREEN if filled == 12 else CYAN)
        put_str(g, 2, 11, f"SYSTEMS: {int(prog * 100):3d}% READY", WHITE)

        put_str(g, 0, 12, "_" * W, DIM)
        put_str(g, 27, 12, "=====", YELLOW)
        for y in range(5, 12):
            put_str(g, 34, y, "H=", DIM)
        if prog < 0.85:
            put_str(g, 32, 7, "--", YELLOW)
            put_str(g, 32, 9, "--", YELLOW)

        draw_rocket(g, 29, 6, tick=f, rumble=(prog > 0.88))

        if prog > 0.35:
            spread = int((prog - 0.35) * 8)
            for dx in range(-spread, spread + 1):
                if abs(dx) >= 2 and (f + dx) % 2 == 0:
                    put(g, 29 + dx, 13, random.choice([".", "~", "o"]), DIM)

        render_frame(
            g,
            "SCENE 1/4 : PREPARING FOR 2027",
            f"PRE-FLIGHT CHECK : {int(prog * 100):3d}% READY",
            use_color,
        )
        time.sleep(0.095 / speed)


def scene_liftoff(use_color, speed):
    stars = [(random.randint(1, W - 2), random.randint(0, 4)) for _ in range(10)]
    dy_steps = [0, 1, 2, 3, 4, 6, 8, 10, 12, 14, 16]
    total = 27 + len(dy_steps)

    for f in range(total):
        g = new_grid()
        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "." if (f + i) % 3 else "*", DIM)

        put_str(g, 0, 12, "_" * W, DIM)
        put_str(g, 23, 12, "=====", YELLOW)

        if f < 27:
            digit = "3" if f < 9 else ("2" if f < 18 else "1")
            phase = f % 9
            d_col = [BOLD_CYAN, BOLD_YELLOW, BOLD_GREEN][f // 9]
            draw_big(g, digit, 8, 4, d_col)

            if phase < 3:
                put_str(g, 6, 6, ">", BOLD_WHITE)
                put_str(g, 14, 6, "<", BOLD_WHITE)
            elif phase < 6:
                put_str(g, 5, 6, ">>", CYAN)
                put_str(g, 13, 6, "<<", CYAN)

            rx = 25 + (random.choice([-1, 0, 1]) if f >= 18 else 0)
            draw_rocket(g, rx, 6, tick=f, rumble=(f >= 9))

            if f >= 9:
                reach = 4 if f < 18 else 9
                for dx in range(-reach, reach + 1):
                    if abs(dx) >= 2 and (f + abs(dx)) % 2 == 0:
                        put(g, 25 + dx, 12, random.choice(["~", "(", ")"]), WHITE if f >= 18 else DIM)
                        put(g, 25 + dx, 13, random.choice([".", "~"]), DIM)

            footer = f"T-MINUS 00:0{digit}  |  " + (
                "HOLDING" if digit == "3" else ("IGNITION" if digit == "2" else "FULL POWER")
            )
        else:
            step = f - 27
            ry = 6 - dy_steps[step]
            rx = 25 + (random.choice([-1, 1]) if step < 4 else 0)
            draw_rocket(g, rx, ry, tick=f, plume_to=12)

            for dx in range(-10, 11):
                if abs(dx) >= 1 and random.random() < 0.6:
                    put(g, 25 + dx, 12, random.choice(["~", "*", ")"]), YELLOW if abs(dx) < 5 else DIM)
                    put(g, 25 + dx, 13, random.choice(["~", "."]), DIM)

            put_str(g, 5, 6, "LIFTOFF!", BOLD_YELLOW if f % 2 == 0 else BOLD_WHITE)
            put_str(g, 5, 8, "2026->27", BOLD_CYAN)
            footer = "LIFTOFF! HEADING TO 2027"

        render_frame(g, "SCENE 2/4 : IGNITION & LIFTOFF", footer, use_color)
        time.sleep(0.095 / speed)


def scene_warp(use_color, speed):
    stars = [
        [random.randint(3, W - 4), random.randint(0, H - 1), random.choice([1, 1, 2])]
        for _ in range(24)
    ]
    total = 44

    for f in range(total):
        g = new_grid()

        # Pulsing tunnel borders
        for y in range(H):
            ch = "|" if (y + f) % 3 == 0 else ":"
            col = CYAN if (y + f) % 4 == 0 else DIM
            put(g, 2, y, ch, col)
            put(g, W - 3, y, ch, col)

        # Scrolling warp streaks
        for st in stars:
            st[1] += st[2]
            if st[1] >= H:
                st[1] = 0
                st[0] = random.randint(3, W - 4)
            ch = "|" if st[2] == 2 else "."
            col = BOLD_WHITE if st[2] == 2 and random.random() < 0.4 else (CYAN if st[2] == 2 else DIM)
            put(g, st[0], st[1], ch, col)

        # Leaving 2026 behind
        if f < 20:
            y26 = int(f * 0.75)
            put_center(g, y26, "-- 2026 --", DIM)

        # Rocket weaving upward through warp space
        rx = 19 + int(round(math.sin(f * 0.45) * 3))
        ry = 5 + (1 if (f // 4) % 2 == 0 else 0)

        # Approaching 2027 horizon gate
        if f >= 22:
            gp = (f - 22) / 21.0
            wing = int(gp * 11)
            gy = min(4, int(gp * 5))
            gate = ("=" * wing) + "[ 2027 ]" + ("=" * wing)
            put_center(g, gy, gate, BOLD_YELLOW if f % 2 == 0 else BOLD_CYAN)

        draw_rocket(g, rx, ry, tick=f, plume_to=H - 1)

        # Flash burst transition into Scene 4
        if f >= 38:
            rad = (f - 37) * 2.5
            for y in range(H):
                for x in range(W):
                    d = math.hypot((x - 19) / 1.9, y - 6)
                    if abs(d - rad) < 1.2:
                        put(g, x, y, random.choice(["*", "+"]), BOLD_WHITE)

        prog = f / (total - 1)
        blen = 20
        filled = int(round(prog * blen))
        bar = "=" * filled + "-" * (blen - filled)
        render_frame(
            g,
            "SCENE 3/4 : CROSSING TO 2027",
            f"2026 [{bar}] 2027",
            use_color,
        )
        time.sleep(0.085 / speed)


def scene_finale(use_color, speed, endless=False):
    stars = [(random.randint(0, W - 1), random.randint(0, H - 2)) for _ in range(18)]
    bursts = []
    f = 0
    limit = 58

    while endless or f < limit:
        g = new_grid()

        # Twinkling night sky
        for i, (sx, sy) in enumerate(stars):
            put(g, sx, sy, "*" if (f + i) % 6 == 0 else ".", DIM if (f + i) % 2 else WHITE)

        # Launch rising fireworks
        if f % 6 == 0:
            tx = random.choice(list(range(4, 11)) + list(range(27, 34)) + [18, 20])
            ty = random.randint(1, 5)
            bursts.append({
                "state": "rise",
                "x": float(tx),
                "y": float(H - 1),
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
                b["y"] -= 1.6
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

        # Shimmering 2027 wave banner
        wave = [BOLD_YELLOW, BOLD_CYAN, BOLD_GREEN, BOLD_MAGENTA]
        for idx, ch in enumerate("2027"):
            draw_big(g, ch, 7 + idx * 6, 2, wave[(f // 3 + idx) % len(wave)], gap=0)

        done, cd_str, footer = year_status()
        put_center(g, 8, "*  WELCOME TO 2027  *", BOLD_YELLOW if f % 2 == 0 else BOLD_WHITE, pad=1)
        put_center(g, 10, cd_str if done else f"{cd_str} -> 2027", CYAN, pad=1)
        put_center(g, 12, "A fresh chapter starts now.", GREEN, pad=1)

        for x in range(W):
            if x % 3 == 0:
                put(g, x, 13, "_" if (x + f) % 2 else ".", DIM)

        render_frame(g, "SCENE 4/4 : ARRIVAL IN 2027", footer, use_color)
        time.sleep(0.11 / speed)
        f += 1


def main():
    args = sys.argv[1:]
    use_color = "--no-color" not in args
    once = "--once" in args
    speed = 1.6 if "--fast" in args else 1.0

    only_scene = None
    for i, arg in enumerate(args):
        if arg == "--scene" and i + 1 < len(args) and args[i + 1] in {"1", "2", "3", "4"}:
            only_scene = int(args[i + 1])
        elif arg.startswith("--scene=") and arg.split("=", 1)[1] in {"1", "2", "3", "4"}:
            only_scene = int(arg.split("=", 1)[1])

    scenes = {
        1: lambda: scene_prep(use_color, speed),
        2: lambda: scene_liftoff(use_color, speed),
        3: lambda: scene_warp(use_color, speed),
        4: lambda: scene_finale(use_color, speed, endless=(only_scene == 4 and not once)),
    }

    sys.stdout.write("\033[2J\033[H\033[?25l")
    sys.stdout.flush()
    try:
        while True:
            if only_scene is not None:
                scenes[only_scene]()
            else:
                for num in (1, 2, 3, 4):
                    scenes[num]()
            if once:
                break
    except KeyboardInterrupt:
        pass
    finally:
        sys.stdout.write("\033[?25h\n")
        sys.stdout.flush()


if __name__ == "__main__":
    main()