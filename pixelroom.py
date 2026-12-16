"""The front page's room, drawn as pixel art at build time.

Everything is painted into a small grid of "art pixels" (W x H) and written
out as PNGs that the page scales up by a whole number with nearest-neighbour
sampling, so every art pixel stays a crisp square.

The light is the point. Each surface is painted in its base colour, then lit
by a single source, the fire, and quantised to a few brightness levels with
ordered (Bayer) dithering, the way old adventure games shaded a scene. The
lit area is a circle; outside it the room falls away into the night colour
the page itself is painted in, so the picture has no edge, only a pool of
firelight in the dark.

The books are not in these images: build.py lays them out as links on the
shelves, using SHELVES, and shades each with lux() so they sit in the same
light.
"""

import math
import struct
import zlib
from pathlib import Path

W, H = 240, 192                 # the painted room, in art pixels
# The picture is the room plus a margin of dark on every side, so the circle
# of light can reach past the room's own edges. Every coordinate in this file
# is in room space; the canvas is offset by (OX, OY).
OX, OY = 8, 34
CW, CH = W + 2 * OX, H + 2 * OY

NIGHT = (11, 10, 20)
# The chimney breast above the mantel, painting and all, holds its light
# steady instead of flickering: (left, top, right, bottom) in room space.
STEADY = (58, -40, 96, 96)

# The fire, and the pool of light it throws: how far the pool reaches from
# the fire to the right, left, up and down (see lux()).
FIRE = (77, 124)
POOL = (164, 84, 156, 100)
FIRE_REACH = 64                 # distance at which the fire's light halves
FIRE_LOW = 0.8                  # the dim frame of the flicker, as a share of the reach
# How strongly the fire burns in each frame of its flame animation, 0..1.
# The flames are drawn taller or lower to match, and the stylesheet's
# flicker keyframes fade the room's light through the same values in step,
# so the light rises and falls with the flames you see.
FLICKER = (1.0, 0.6, 0.85, 0.4, 0.7, 0.95, 0.5, 0.8)
FLAME_FRAME_S = 0.2             # seconds per flame frame (keep in step with styles.css)
LEVELS = 7
BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))

FLOOR_Y = 136

# Bookcase geometry, in art pixels. Each shelf: (top, bottom, left, right) of
# the space books stand in; bottom is the board they stand on.
CASE = (140, 46, 196, 138)      # left, top, right, bottom
SHELVES = ((54, 84, 144, 192), (88, 118, 144, 192))

# Things that move when pointed at, each a strip of frames cropped from full
# renders of the room (so their light and dither match it exactly):
# (x, y, w, h) in room space, and the poses drawn for each frame.
CAT_BOX = (58, 136, 36, 24)
CAT_POSES = (
    {},                                                   # asleep
    {"ear": 1},                                           # an ear twitches
    {"head": 1},                                          # lifts its head
    {"head": 1, "eyes": 2},                               # opens its eyes
    {"head": 1, "eyes": 2, "tail": 1},                    # flicks its tail
    {"head": 1, "eyes": 1, "tail": 1},                    # blinks
)
PAINTING_BOX = (60, 57, 34, 33)
PAINTING_TILTS = (0, 5, 3, -3, -2, 1.5, 0)                # degrees, a swing dying away

# A cork board on the wall between the hearth and the bookcase, and the
# posters pinned to it that build.py makes into links: (name, (x, y, w, h)).
BOARD = (104, 57, 136, 90)      # left, top, right, bottom
POSTERS = (
    ("github", (108, 61, 9, 11)),
    ("linkedin", (121, 61, 10, 10)),
    ("leetcode", (111, 75, 11, 11)),
)

# The note pinned beside the posters, which unfolds into the quote of the
# day (build.py): (x, y, w, h).
NOTE = (125, 74, 8, 9)

# Cobwebs in the shelves' empty top corners: (x, y) of the corner pixel and
# which way the shelf opens from it (+1 right, -1 left). Books fill the
# shelves from the left, so the right-hand corners stay empty longest.
WEBS = ((191, 54, -1), (191, 88, -1), (144, 88, 1))
# A spider that hangs on a thread from the lower right web: the thread's
# anchor (x, y) and how far it lets itself down, at most, in art pixels.
SPIDER = (185, 88, 16)
SPIDER_SPRITE = (
    "#.#.#",
    ".###.",
    "#####",
    "#.#.#",
)

# The side table's mug: where its steam rises from (x, y), in room space.
STEAM = (97, 139)

# The reading table (the essay pages): the hearth is cropped from the room's
# own render, so it's the same fireplace, with the flames laid over it at
# FIRE_BOX. (x, y, w, h) in room space.
HEARTH_BOX = (50, 86, 53, 54)

# Where the animated layers go: the fire in the hearth, rain in the window.
FIRE_BOX = (68, 117, 18, 16)    # x, y, w, h
WINDOW_GLASS = (34, 55, 16, 36)  # x, y, w, h of the rectangle the arch sits in


# --- Light --------------------------------------------------------------------

def lux(x: float, y: float, reach: float = FIRE_REACH) -> float:
    """Light at an art-pixel position, 0..1: the fire's falloff, inside a
    pool of light that spreads out from the fire itself and fades to nothing
    at its rim. The pool is egg-shaped, the fire off-centre in it: it reaches
    far to the right and up, to take in the bookcase, and less far left and
    down, where the picture ends. The pool's edge holds still as the fire
    flickers (a moving edge shimmers through the dithering); only how
    brightly the fire fills it changes."""
    dx, dy = x - FIRE[0], y - FIRE[1]
    rx = POOL[0] if dx > 0 else POOL[1]
    ry = POOL[2] if dy < 0 else POOL[3]
    edge = math.hypot(dx / rx, dy / ry)
    mask = min(1.0, max(0.0, (1 - edge) / 0.14))
    fire = 1 / (1 + (math.hypot(dx, dy) / reach) ** 2)
    return mask * (0.12 + 0.88 * fire)


def _shade(base: tuple, t: float) -> tuple:
    """A surface colour at light level t: warm and a touch brighter at full
    light, sinking into the night's blue as the light goes."""
    warm = (1.12, 0.98, 0.80)
    lit = [min(255, c * w) for c, w in zip(base, warm)]
    t = t ** 1.15
    return tuple(round(n + (l - n) * t) for n, l in zip(NIGHT, lit))


# --- Canvas -------------------------------------------------------------------

class Art:
    def __init__(self, w: int, h: int, fill=NIGHT):
        self.w, self.h = w, h
        self.base = [[fill] * w for _ in range(h)]
        self.emit = [[None] * w for _ in range(h)]   # self-lit: skips shading
        self.occl = [[1.0] * w for _ in range(h)]    # shadows: light multiplier

    def put(self, x, y, c, layer="base"):
        x, y = x + OX, y + OY
        if 0 <= x < self.w and 0 <= y < self.h:
            getattr(self, layer)[y][x] = c

    def get(self, x, y):
        return self.base[y + OY][x + OX]

    def fill(self, inside, box, colour, layer="base"):
        """Paint every pixel in box (x0, y0, x1, y1) whose centre satisfies
        inside(x, y); colour may be a function of (x, y)."""
        x0, y0, x1, y1 = box
        for y in range(max(-OY, y0), min(self.h - OY, y1)):
            for x in range(max(-OX, x0), min(self.w - OX, x1)):
                if inside(x + 0.5, y + 0.5):
                    c = colour(x, y) if callable(colour) else colour
                    if c is not None:
                        self.put(x, y, c, layer)

    def rect(self, x0, y0, x1, y1, colour, layer="base"):
        self.fill(lambda x, y: True, (x0, y0, x1, y1), colour, layer)

    def ellipse(self, cx, cy, rx, ry, colour, layer="base"):
        self.fill(lambda x, y: ((x - cx) / rx) ** 2 + ((y - cy) / ry) ** 2 <= 1,
                  (int(cx - rx) - 1, int(cy - ry) - 1, int(cx + rx) + 2, int(cy + ry) + 2),
                  colour, layer)

    def poly(self, pts, colour, layer="base"):
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]

        def inside(x, y):
            hit = False
            for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
                if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                    hit = not hit
            return hit
        self.fill(inside, (int(min(xs)), int(min(ys)), int(max(xs)) + 1, int(max(ys)) + 1),
                  colour, layer)

    def shadow(self, pts, amount):
        """Cut the light inside a polygon to `amount` of what it would be."""
        marks = []
        self.poly(pts, lambda x, y: marks.append((x, y)) or None)
        for x, y in marks:
            self.occl[y + OY][x + OX] = min(self.occl[y + OY][x + OX], amount)


def _hash(*n) -> float:
    """A stable pseudo-random number in [0, 1) for texture variation."""
    h = 2166136261
    for v in n:
        h = ((h ^ (v & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    return (h % 1000) / 1000


def _tone(c, k):
    return tuple(max(0, min(255, round(v * k))) for v in c)


# --- The room -------------------------------------------------------------------

def _paint(cat: dict | None = None, tilt: float = 0.0) -> Art:
    a = Art(CW, CH)

    # Wall: deep green paper, a fine stripe and a small gold diamond motif.
    paper, stripe, motif = (54, 82, 72), (62, 92, 80), (120, 108, 64)

    def wallpaper(x, y):
        if x % 12 in (0, 1):
            return stripe
        if x % 12 == 6 and y % 14 == 7:
            return motif
        if (x % 12 == 6 and y % 14 in (6, 8)) or (x % 12 in (5, 7) and y % 14 == 7):
            return _tone(motif, 0.8)
        return paper
    a.rect(-OX, -OY, W + OX, FLOOR_Y, wallpaper)

    # Wainscot: panelled wood below a rail.
    wood, wood_dk, wood_lt = (104, 62, 40), (76, 44, 28), (142, 92, 58)
    a.rect(-OX, 112, W + OX, FLOOR_Y, wood)
    a.rect(-OX, 110, W + OX, 113, wood_lt)
    a.rect(-OX, 113, W + OX, 114, wood_dk)
    for px in range(0, W, 22):
        a.rect(px + 3, 117, px + 19, 118, wood_dk)
        a.rect(px + 3, 118, px + 4, 130, wood_dk)
        a.rect(px + 4, 129, px + 19, 130, wood_lt)
        a.rect(px + 18, 118, px + 19, 129, wood_lt)
    a.rect(-OX, 131, W + OX, FLOOR_Y, (70, 40, 26))
    a.rect(-OX, 131, W + OX, 132, wood_lt)

    # Floor: boards running away from the eye toward a vanishing point
    # above the hearth, each board its own shade of oak.
    oak = (124, 76, 46)

    def floor(x, y):
        xb = 120 + (x + 0.5 - 120) * 120 / (y + 0.5 - 30)
        board = math.floor(xb / 14)
        if (xb % 14) < 1.1 * 120 / (y + 0.5 - 30) * 0.9:
            return (78, 46, 28)
        k = 0.9 + 0.2 * _hash(board, 7)
        if _hash(board, int((y - FLOOR_Y) / 9 + board % 3)) > 0.93 and y % 9 == 0:
            return (88, 52, 32)
        return _tone(oak, k)
    a.rect(-OX, FLOOR_Y, W + OX, H + OY, floor)

    # Rug before the hearth: nested ovals, a border and a medallion.
    a.ellipse(100, 160, 54, 11, (92, 34, 32))
    a.ellipse(100, 160, 51, 10, (176, 96, 52))
    a.ellipse(100, 160, 46, 8.6, (130, 46, 38))
    a.ellipse(100, 160, 41, 7.4, (198, 146, 78))
    a.ellipse(100, 160, 38, 6.6, (54, 86, 84))

    def rug_field(x, y):
        return (210, 168, 98) if (x + y * 2) % 8 == 0 else None
    a.fill(lambda x, y: ((x - 100) / 38) ** 2 + ((y - 160) / 6.6) ** 2 <= 1,
           (60, 152, 140, 168), rug_field)
    a.ellipse(100, 160, 14, 2.6, (198, 146, 78))
    a.ellipse(100, 160, 9, 1.6, (130, 46, 38))

    _hearth(a, tilt)
    _window(a)
    _bookcase(a)
    _board(a)
    _chair(a)
    _cat(a, cat or {})
    return a


def _inside(pts, x, y) -> bool:
    hit = False
    for (ax, ay), (bx, by) in zip(pts, pts[1:] + pts[:1]):
        if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
            hit = not hit
    return hit


def _painting(a: Art, tilt: float):
    """A moonless mountain at dusk in a gilt frame, hung from a nail, turned
    by `tilt` degrees about the nail (pixel by pixel, nearest neighbour)."""
    gold, gold_dk = (182, 142, 64), (120, 88, 40)
    mountain = [(2, 20), (7, 10), (11, 14), (16, 6), (22, 15), (22, 20)]
    snow = [(14, 8), (16, 6), (18, 9)]

    def pic(lx, ly):            # the unturned picture, 24 x 22, its own space
        if lx >= 23 or ly >= 21:
            return gold_dk
        if lx < 2 or ly < 2 or lx >= 22 or ly >= 20:
            return gold
        if _inside(snow, lx + 0.5, ly + 0.5):
            return (190, 190, 200)
        if _inside(mountain, lx + 0.5, ly + 0.5):
            return (36, 46, 58)
        return (70, 70, 104) if ly < 8 else (46, 58, 84)

    nx, ny = 77, 60             # the nail
    left, top = 65, 64          # where the picture's corner hangs untilted
    c, s = math.cos(math.radians(-tilt)), math.sin(math.radians(-tilt))

    def unturn(x, y):
        dx, dy = x - nx, y - ny
        return nx + dx * c - dy * s, ny + dx * s + dy * c

    for y in range(58, 90):
        for x in range(60, 95):
            sx, sy = unturn(x + 0.5, y + 0.5)
            lx, ly = math.floor(sx - left), math.floor(sy - top)
            if 0 <= lx < 24 and 0 <= ly < 22:
                a.put(x, y, pic(lx, ly))
    # The hanging wire, nail to the frame's top corners, and the nail.
    c2, s2 = math.cos(math.radians(tilt)), math.sin(math.radians(tilt))
    for cx in (67, 87):
        dx, dy = cx - nx, top - ny
        ex, ey = nx + dx * c2 - dy * s2, ny + dx * s2 + dy * c2
        for k in range(1, 12):
            t = k / 12
            px, py = int(nx + (ex - nx) * t), int(ny + (ey - ny) * t)
            if a.get(px, py) not in (gold, gold_dk):
                a.put(px, py, (60, 46, 34))
    a.put(nx, ny, (150, 150, 160))


def _hearth(a: Art, tilt: float = 0.0):
    stone, mortar = (128, 116, 106), (82, 74, 70)

    def masonry(x, y, x0=56):
        row = y // 7
        off = 0 if row % 2 else 6
        col = (x - x0 + off) // 12
        if y % 7 == 6 or (x - x0 + off) % 12 == 11:
            return mortar
        k = 0.82 + 0.3 * _hash(col, row)
        top = 1.12 if y % 7 == 0 else 1.0
        return _tone(stone, k * top)

    # Chimney breast, rising out of the light.
    a.rect(58, -OY, 96, 98, masonry)
    a.rect(58, -OY, 59, 98, mortar)
    a.rect(95, -OY, 96, 98, (70, 62, 58))
    _painting(a, tilt)
    _sign(a)
    # Mantel shelf, its underside catching the fire.
    a.rect(52, 96, 102, 101, (96, 58, 36))
    a.rect(52, 96, 102, 97, (156, 104, 64))
    a.rect(52, 100, 102, 101, (230, 140, 70))
    # Things on the mantel.
    a.rect(61, 90, 65, 96, (58, 92, 138))
    a.rect(62, 88, 64, 90, (58, 92, 138))
    a.rect(61, 90, 62, 96, (96, 132, 176))
    a.rect(88, 91, 94, 96, (74, 46, 30))
    a.rect(89, 92, 93, 95, (226, 214, 180))
    a.put(91, 93, (40, 30, 24))
    a.rect(80, 93, 86, 96, (150, 54, 46))
    a.rect(81, 92, 85, 93, (60, 96, 76))
    # The surround, the arch and the firebox.
    a.rect(56, 101, 98, 134, lambda x, y: masonry(x, y))
    a.ellipse(77, 118, 12, 12, (96, 52, 36))
    a.rect(65, 118, 89, 134, (96, 52, 36))

    def firebox(x, y):
        d = math.hypot((x + 0.5 - 77) / 1.0, (y + 0.5 - 131) / 1.3)
        heat = max(0.0, 1 - d / 16)
        q = heat * 4 + (BAYER[y % 4][x % 4] + 0.5) / 16 - 0.5
        ramp = ((34, 12, 12), (74, 22, 16), (132, 40, 20), (196, 78, 32), (236, 128, 50))
        return ramp[max(0, min(4, round(q)))]
    a.fill(lambda x, y: math.hypot(x - 77, y - 118) <= 10.5 or (66.5 <= x <= 87.5 and y >= 118),
           (66, 107, 89, 134), firebox, layer="emit")
    # Logs on the grate, rimmed in ember light.
    a.rect(68, 130, 87, 133, (40, 22, 18), layer="emit")
    a.rect(68, 130, 87, 131, (232, 120, 44), layer="emit")
    a.rect(71, 128, 83, 130, (52, 28, 20), layer="emit")
    a.rect(71, 128, 83, 129, (250, 170, 80), layer="emit")
    # Hearth slab.
    a.rect(50, 134, 104, 139, (112, 100, 92))
    a.rect(50, 134, 104, 135, (176, 160, 140))
    a.rect(50, 138, 104, 139, (70, 62, 58))
    # The mantel shades the wall straight above it from the fire below.
    a.shadow([(58, 60), (96, 60), (96, 96), (58, 96)], 0.72)


# The sign over the painting: (left, top, right, bottom) in room space.
SIGN = (64, 44, 90, 53)
# Its lettering: a 3x5 pixel face, "#" for ink.
_LETTERS = {
    "S": (".##", "#..", ".#.", "..#", "##."),
    "t": (".#.", "###", ".#.", ".#.", ".##"),
    "o": ("...", ".#.", "#.#", "#.#", ".#."),
    "n": ("...", "##.", "#.#", "#.#", "#.#"),
    "e": ("...", ".#.", "###", "#..", ".##"),
}


def _sign(a: Art):
    """A sign hung on the chimney breast above the painting: white canvas
    stretched in a thin dark frame, the name on it in ink, casting a little
    shadow down and to the right on the brick."""
    l, t, r, b = SIGN
    # Painted in its own fixed colours, not run through the light and its
    # dither, so the canvas stays a clean white and the letters crisp: a
    # warm white, as the firelight would leave it.
    frame, frame_lt, canvas, ink = (70, 44, 28), (122, 80, 50), (226, 218, 200), (36, 28, 26)
    a.shadow([(l + 1, b), (r + 1, b), (r + 1, t + 1), (r, t + 1), (r, b - 1), (l + 1, b - 1)], 0.55)
    a.rect(l, t, r, b, frame, layer="emit")
    a.rect(l, t, r, t + 1, frame_lt, layer="emit")
    a.rect(l + 1, t + 1, r - 1, b - 1, canvas, layer="emit")
    word = "Stone"
    width = 4 * len(word) - 1
    x = l + 1 + ((r - l - 2) - width) // 2
    y = t + 2
    for ch in word:
        for dy, row in enumerate(_LETTERS[ch]):
            for dx, c in enumerate(row):
                if c == "#":
                    a.put(x + dx, y + dy, ink, layer="emit")
        x += 4


def _window(a: Art):
    x, y, w, h = WINDOW_GLASS
    frame, frame_dk = (78, 50, 34), (54, 34, 24)
    cx, r = x + w / 2, w / 2 + 3
    a.ellipse(cx, y + r - 3, r, r, frame)
    a.rect(x - 3, int(y + r - 3), x + w + 3, y + h + 3, frame)

    def glass(px, py):
        t = (py - y) / h
        q = (1 - t) * 2 + (BAYER[py % 4][px % 4] + 0.5) / 16 - 0.5
        return ((20, 26, 50), (26, 34, 64), (34, 44, 80))[max(0, min(2, round(q)))]
    a.fill(lambda px, py: (math.hypot(px - cx, py - (y + w / 2)) <= w / 2) or py >= y + w / 2,
           (x, y, x + w, y + h), glass, layer="emit")
    a.rect(int(cx) - 1, y, int(cx) + 1, y + h, frame_dk, layer="emit")
    a.rect(x, y + h // 2, x + w, y + h // 2 + 2, frame_dk, layer="emit")
    a.rect(x - 5, y + h + 3, x + w + 5, y + h + 6, (120, 80, 52))
    a.rect(x - 5, y + h + 3, x + w + 5, y + h + 4, (164, 116, 74))
    a.rect(x - 5, y + h + 6, x + w + 5, y + h + 7, (60, 38, 26))


def _bookcase(a: Art):
    l, t, r, b = CASE
    wood, wood_lt, wood_dk = (92, 54, 34), (140, 90, 56), (60, 34, 22)
    back = (40, 24, 18)
    a.rect(l, t + 6, r, b, wood)
    # Crown and plinth, overhanging.
    a.rect(l - 3, t, r + 3, t + 6, wood)
    a.rect(l - 3, t, r + 3, t + 1, wood_lt)
    a.rect(l - 3, t + 5, r + 3, t + 6, wood_dk)
    for top, bottom, x0, x1 in SHELVES:
        a.rect(x0 - 1, top, x1 + 1, bottom, lambda x, y: _tone(back, 1.1) if x % 9 == 0 else back)
        a.rect(x0 - 1, bottom, x1 + 1, bottom + 3, wood)
        a.rect(x0 - 1, bottom, x1 + 1, bottom + 1, wood_lt)
        # Each shelf throws a shadow into the space beneath it.
        a.shadow([(x0 - 1, top), (x1 + 1, top), (x1 + 1, top + 5), (x0 - 1, top + 5)], 0.55)
    # Cupboard doors below the shelves.
    for x0 in (144, 169):
        a.rect(x0, 123, x0 + 23, 135, (104, 62, 40))
        a.rect(x0, 123, x0 + 23, 124, wood_lt)
        a.rect(x0 + 2, 125, x0 + 21, 133, wood_dk)
        a.rect(x0 + 3, 126, x0 + 20, 132, wood)
    a.put(166, 129, (210, 170, 90))
    a.put(171, 129, (210, 170, 90))
    a.rect(l - 2, b - 2, r + 2, b, wood_dk)
    a.rect(l, t + 6, l + 1, b - 2, wood_lt)
    # On top: a little plant and a jar.
    a.rect(150, 40, 158, 46, (168, 88, 56))
    a.rect(150, 40, 158, 41, (200, 120, 80))
    for lx, ly in ((151, 37), (153, 34), (155, 36), (157, 33), (149, 35), (154, 31), (156, 38)):
        a.rect(lx, ly, lx + 2, ly + 3, (66, 118, 70))
        a.put(lx, ly, (110, 160, 96))
    a.rect(180, 38, 186, 46, (196, 170, 120))
    a.rect(180, 38, 182, 46, (226, 206, 160))
    a.rect(181, 36, 185, 38, (120, 80, 52))
    for x, y, sx in WEBS:
        _cobweb(a, x, y, sx)
    # A spider keeps the top shelf's web.
    for y, row in enumerate(_spider()):
        for x in range(len(SPIDER_SPRITE[0])):
            px = row[4 * x:4 * x + 4]
            if px[3]:
                a.put(183 + x, 60 + y, tuple(px[:3]), layer="emit")
    # The bookcase shadows the wall beside it, away from the fire.
    a.shadow([(r, t), (r + 12, t + 4), (r + 12, b), (r, b)], 0.5)


def _cobweb(a: Art, cx: int, cy: int, sx: int, reach: int = 11):
    """A web strung across a corner: five threads fanning out from it, and
    three rings of silk between them that sag toward the corner. It's drawn
    self-lit, faintly catching the firelight, because one-pixel threads come
    apart under the dithering; a few pixels are left out so it reads as
    gossamer rather than wire."""
    silk = (214, 216, 228)
    angles = [math.radians(d) for d in (0, 30, 60, 90)]

    def at(r, ang):
        return cx + sx * r * math.cos(ang), cy + r * math.sin(ang)

    def line(p, q):
        n = int(max(abs(q[0] - p[0]), abs(q[1] - p[1]))) + 1
        for i in range(n + 1):
            t = i / n
            x, y = round(p[0] + (q[0] - p[0]) * t), round(p[1] + (q[1] - p[1]) * t)
            if _hash(x, y, 11) < 0.12:
                continue
            if a.emit[y + OY][x + OX] is not None:
                continue
            k = 0.42 * lux(x + 0.5, y + 0.5)
            a.put(x, y, _shade(silk, k), layer="emit")

    for ang in angles:
        line((cx, cy), at(reach, ang))
    for r in (5, 9.5):
        pts = [at(r, ang) for ang in angles]
        for p, q in zip(pts, pts[1:]):
            mid = at(r * 0.86, (math.atan2(p[1] - cy, sx * (p[0] - cx)) +
                                math.atan2(q[1] - cy, sx * (q[0] - cx))) / 2)
            line(p, mid)
            line(mid, q)


def _spider() -> list:
    """The hanging spider's sprite, dark with a warm rim where the fire
    catches its back, on a clear ground."""
    body, leg, rim = (74, 52, 56, 255), (110, 80, 74, 255), (196, 116, 70, 255)
    rows = []
    for y, row in enumerate(SPIDER_SPRITE):
        out = []
        for x, ch in enumerate(row):
            if ch != "#":
                out.extend((0, 0, 0, 0))
            elif (y, x) in ((1, 1), (2, 1)):
                out.extend(rim)
            elif x in (0, 4) or y in (0, 3):
                out.extend(leg)
            else:
                out.extend(body)
        rows.append(out)
    return rows


def _glyph(a: Art, x: int, y: int, rows: tuple, colours: dict):
    """Stamp a little picture drawn as strings, one character per pixel;
    characters not in `colours` are left alone."""
    for dy, row in enumerate(rows):
        for dx, ch in enumerate(row):
            if ch in colours:
                a.put(x + dx, y + dy, colours[ch])


def _board(a: Art):
    """A cork board in a thin oak frame, with posters pinned to it: a dark
    one with a cat's head, a blue one that says "in", a pale one with an
    orange-and-black bracket, and a jotted note that's just a note."""
    l, t, r, b = BOARD
    oak, oak_lt, oak_dk = (120, 78, 46), (166, 116, 70), (70, 42, 26)
    cork = (168, 120, 72)
    a.rect(l, t, r, b, oak)
    a.rect(l, t, r, t + 1, oak_lt)
    a.rect(l, t, l + 1, b, oak_lt)
    a.rect(l, b - 1, r, b, oak_dk)
    a.rect(r - 1, t, r, b, oak_dk)
    a.rect(l + 2, t + 2, r - 2, b - 2,
           lambda x, y: _tone(cork, 0.86 if _hash(x, y, 3) > 0.8 else 1.08 if _hash(x, y, 5) > 0.9 else 1.0))
    # The frame sits off the wall; the bookcase side of it is in its shadow.
    a.shadow([(r, t + 1), (r + 2, t + 2), (r + 2, b + 1), (r, b)], 0.6)

    def poster(box, paper, pin):
        x, y, w, h = box
        a.rect(x + 1, y + 1, x + w + 1, y + h + 1, _tone(cork, 0.62))  # its shadow
        a.rect(x, y, x + w, y + h, paper)
        a.rect(x, y + h - 1, x + w, y + h, _tone(paper, 0.82))          # the bottom curls
        a.put(x + w // 2, y + 1, pin)
        a.put(x + w // 2 + 1, y + 2, _tone(cork, 0.5))

    boxes = dict(POSTERS)
    # GitHub: a cat's head, ears up, on charcoal; a line of print beneath.
    x, y, _, _ = boxes["github"]
    poster(boxes["github"], (40, 44, 52), (214, 64, 52))
    _glyph(a, x + 1, y + 2, (
        ".#...#.",
        ".##.##.",
        ".#####.",
        "#######",
        "#######",
        ".#####.",
        "..#.#..",
    ), {"#": (226, 226, 232)})
    a.rect(x + 2, y + 9, x + 7, y + 10, (120, 124, 136))
    # LinkedIn: "in" in white on blue.
    x, y, _, _ = boxes["linkedin"]
    poster(boxes["linkedin"], (28, 102, 176), (236, 196, 80))
    _glyph(a, x + 2, y + 3, (
        "#....",
        ".....",
        "#.##.",
        "#.#.#",
        "#.#.#",
        "#.#.#",
    ), {"#": (240, 244, 250)})
    # LeetCode: a black bracket around an orange dash, on cream.
    x, y, _, _ = boxes["leetcode"]
    poster(boxes["leetcode"], (228, 216, 190), (70, 120, 190))
    _glyph(a, x + 2, y + 2, (
        "...##..",
        "..##...",
        ".##....",
        "##.ooo.",
        ".##....",
        "..##...",
        "...##..",
    ), {"#": (34, 32, 36), "o": (240, 150, 40)})
    a.rect(x + 2, y + 9, x + 9, y + 10, (150, 140, 124))
    # A note with a few lines written on it, pinned askew-ish.
    nx, ny, nw, nh = NOTE
    a.rect(nx + 1, ny + 1, nx + nw + 1, ny + nh + 1, _tone(cork, 0.62))
    a.rect(nx, ny, nx + nw, ny + nh, (236, 226, 150))
    for ly in (3, 5, 7):
        a.rect(nx + 1, ny + ly, nx + (7 if ly != 7 else 5), ny + ly + 1, (120, 110, 150))
    a.put(nx + 4, ny + 1, (214, 64, 52))
    # Paper this small is all speckle when dithered, so the posters are lit
    # smoothly instead: shaded here and kept out of the dithering pass.
    for x0, y0, w, h in [box for _, box in POSTERS] + [NOTE]:
        for y in range(y0, y0 + h):
            for x in range(x0, x0 + w):
                a.put(x, y, _shade(a.get(x, y), lux(x + 0.5, y + 0.5)), layer="emit")


def _chair(a: Art):
    """A wingback in three-quarter view, turned toward the fire: you see
    into its seat, its front and the inside of its back face the flames,
    and its near side is turned to you, in its own shade. Every surface is
    a plane at its own angle to the fire, so each takes its own colour."""
    vel, vel_lt, vel_dk = (150, 50, 44), (212, 100, 68), (84, 26, 30)
    vel_dd = (56, 16, 22)
    leg = (58, 34, 22)
    # Legs: the far back one first, then the two at the front.
    a.rect(131, 134, 133, 141, leg)
    a.rect(104, 136, 106, 144, leg)
    a.rect(115, 140, 117, 149, leg)
    a.rect(129, 136, 131, 144, leg)
    # The far wing's outside, just showing past the back.
    a.poly([(129, 97), (134, 100), (134, 120), (130, 122)], vel_dd)
    # The inside of the back, facing the fire, buttoned.
    a.poly([(116, 101), (129, 96), (130, 124), (117, 127)], vel)
    a.ellipse(122.5, 99, 7.5, 3.2, vel_lt)                   # its rounded top
    for bx, by in ((121, 106), (126, 104), (121, 114), (126, 112)):
        a.put(bx, by, vel_dk)
    # The near wing: its inner face, angled to the fire, catches the most.
    a.poly([(116, 101), (110, 105), (111, 119), (117, 121)], vel_lt)
    # The far arm, low behind the seat, its scroll facing the fire.
    a.poly([(103, 118), (116, 115), (117, 123), (104, 126)], vel)
    a.ellipse(103.5, 121, 2.2, 3.4, vel_lt)
    # The seat cushion, seen from above.
    a.poly([(104, 125), (118, 121), (129, 125), (115, 130)], vel_lt)
    a.rect(110, 126, 122, 127, vel)                          # its seam
    # The front of the seat, facing down toward the fire.
    a.poly([(104, 125), (115, 130), (115, 142), (104, 137)], vel)
    a.rect(104, 135, 115, 136, vel_dk)                       # the skirt's fold
    # The near side, turned to you and away from the fire.
    a.poly([(115, 130), (131, 124), (131, 135), (115, 142)], vel_dd)
    # The near arm along it, a long roll ending in a scroll at the front.
    a.poly([(114, 121), (130, 115), (131, 125), (115, 131)], vel_dk)
    a.poly([(114, 120), (130, 114), (131, 116), (115, 122)], vel)  # its top
    a.ellipse(114.5, 125, 2.4, 4.6, vel)                     # the scroll
    a.ellipse(114.5, 125, 1, 2.2, vel_dk)
    # Seams where the planes meet, so each reads as its own face.
    seam = (40, 12, 16)
    for p, q in (((104, 125), (114, 130)), ((115, 131), (115, 142)), ((117, 121), (128, 125))):
        n = max(abs(q[0] - p[0]), abs(q[1] - p[1]))
        for i in range(n + 1):
            a.put(round(p[0] + (q[0] - p[0]) * i / n), round(p[1] + (q[1] - p[1]) * i / n), seam)
    # Rim light where the fire catches the leading edges.
    rim = (246, 156, 96)
    for y in range(101, 141):
        for x in range(98, 136):
            if a.get(x, y) in (vel, vel_lt, vel_dk):
                if a.get(x - 1, y) not in (vel, vel_lt, vel_dk):
                    a.put(x, y, rim)
                break
    for x in range(100, 136):
        for y in range(98, 140):
            if a.get(x, y) in (vel, vel_lt, vel_dk, rim):
                if a.get(x, y) != rim:
                    a.put(x, y, _tone(rim, 0.9))
                break
    # Its shadow, thrown right across the floor.
    a.shadow([(105, 144), (132, 138), (172, 146), (152, 157), (116, 151)], 0.45)
    _table(a)


def _table(a: Art):
    """A little round pedestal table in front of the chair, on the fire
    side, with a mug on it (its steam is drawn by the page)."""
    wood, wood_lt, wood_dk = (124, 74, 44), (190, 128, 78), (66, 38, 24)
    cx, ty = STEAM[0], STEAM[1] + 7          # centre, and the table top's level
    a.shadow([(cx - 2, ty + 12), (cx + 7, ty + 10), (cx + 24, ty + 15), (cx + 10, ty + 18)], 0.5)
    a.ellipse(cx, ty + 12, 6, 1.4, wood_dk)                  # the foot
    a.rect(cx - 1, ty + 1, cx + 1, ty + 12, wood)            # the pedestal
    a.rect(cx - 1, ty + 3, cx, ty + 9, wood_lt)
    a.ellipse(cx, ty + 1, 9, 1.8, wood_dk)                   # the top's edge
    a.ellipse(cx, ty, 9, 2, wood)                            # the top
    a.ellipse(cx - 2, ty - 0.2, 5, 1, wood_lt)               # firelight on it
    # The mug: cream, its shadowed side away from the fire, a handle.
    mx, my = cx - 3, STEAM[1] + 1
    a.rect(mx, my, mx + 5, my + 6, (234, 222, 198))
    a.rect(mx + 4, my, mx + 5, my + 6, (172, 158, 134))
    a.rect(mx, my, mx + 5, my + 1, (96, 60, 40))            # the tea
    for hx, hy in ((5, 1), (6, 2), (6, 3), (5, 4)):
        a.put(mx + hx, my + hy, (204, 190, 166))


def _cat(a: Art, pose: dict):
    """A black cat on the rug: asleep, curled nose to tail, unless `pose`
    says otherwise (head 1: raised; eyes 1 half, 2 open; ear 1: twitched;
    tail 1: flicked up). Open eyes catch the firelight."""
    fur, rim = (26, 22, 32), (190, 116, 80)
    a.ellipse(80, 154, 9, 3.8, fur)
    if pose.get("head"):
        a.ellipse(74, 151, 3, 3.5, fur)                    # neck
        hx, hy = 71, 148
    else:
        hx, hy = 72, 153
    a.ellipse(hx, hy, 3.6, 3.2, fur)
    ear = pose.get("ear", 0)
    a.poly([(hx - 3, hy - 2), (hx - 2 - ear, hy - 5.5), (hx, hy - 3)], fur)
    a.poly([(hx + 1, hy - 3), (hx + 3, hy - 5.5), (hx + 3.5, hy - 2)], fur)
    if pose.get("tail"):
        a.ellipse(88, 155, 4, 1.6, fur)
        a.rect(91, 149, 93, 155, fur)
        a.rect(92, 147, 94, 150, fur)
    else:
        a.ellipse(86, 156, 6, 1.6, fur)
    for x in range(60, 96):
        for y in range(140, 160):
            if a.get(x, y) == fur:
                a.put(x, y, rim)
                break
    eyes = pose.get("eyes", 0)
    for ex in (hx - 1, hx + 1):
        if eyes == 2:
            a.put(ex, hy, (236, 196, 80), layer="emit")
            a.put(ex, hy - 1, (120, 96, 40), layer="emit")
        elif eyes == 1:
            a.put(ex, hy, (170, 130, 60), layer="emit")
        else:
            a.put(ex, hy, (90, 70, 80))


# --- Output ----------------------------------------------------------------------

def _render(a: Art, reach: float) -> list:
    """Light and dither the room. The dither pattern always comes from the
    fire at full strength; a weaker fire (smaller reach) keeps that same
    pattern and only dims each pixel by how much less light reaches it. So
    the room's two flicker frames differ in brightness alone, and fading
    between them reads as the light dimming, not as two checkerboards
    swimming against each other."""
    rows = []
    for y in range(a.h):
        row = []
        for x in range(a.w):
            e = a.emit[y][x]
            if e is not None:
                row.extend(e)
                continue
            px, py = x - OX + 0.5, y - OY + 0.5
            full = lux(px, py)
            l = full * a.occl[y][x]
            lvl = min(LEVELS - 1, int(l * (LEVELS - 1) + (BAYER[y % 4][x % 4] + 0.5) / 16))
            steady = STEADY[0] <= px < STEADY[2] and STEADY[1] <= py < STEADY[3]
            dim = 1.0 if steady or full <= 0 else lux(px, py, reach) / full
            row.extend(_shade(a.base[y][x], lvl / (LEVELS - 1) * dim))
        rows.append(row)
    return rows


def _flames(frames: int = len(FLICKER)) -> list:
    """Flat flame frames: five tongues, each swaying and stretching on its
    own beat, coloured by heat from a white-gold core out to a red edge."""
    fw, fh = FIRE_BOX[2], FIRE_BOX[3]
    tongues = ((3.5, 6, 2.2), (6.5, 11, 3.2), (9.5, 15, 3.8), (12.5, 11, 3.2), (15, 7, 2.2))
    ramp = ((196, 52, 26, 255), (246, 118, 40, 255), (255, 186, 76, 255), (255, 238, 170, 255))
    rows = []
    for y in range(fh):
        row = []
        for f in range(frames):
            for x in range(fw):
                h = fh - 0.5 - y
                heat = 0.0
                for i, (cx, ht, wd) in enumerate(tongues):
                    ht = ht * (0.72 + 0.3 * FLICKER[f]) * (1 + 0.1 * math.sin(f * math.pi / 4 + i * 1.9))
                    if h >= ht:
                        continue
                    sway = math.sin(h * 0.45 + f * math.pi / 4 + i) * 0.9 * (h / ht)
                    width = wd * (1 - h / ht) ** 0.75
                    inside = 1 - abs(x + 0.5 - cx - sway) / max(width, 0.01)
                    if inside > 0:
                        heat = max(heat, inside * (1 - h / ht) ** 0.35)
                q = heat * 4.2 + (BAYER[y % 4][x % 4] + 0.5) / 16 - 0.5
                lvl = int(q)
                row.extend(ramp[min(3, lvl - 1)] if lvl >= 1 else (0, 0, 0, 0))
        rows.append(row)
    return rows


def _rain() -> list:
    tw, th = 12, 24
    drops = {(2, 0), (2, 1), (2, 2), (8, 9), (8, 10), (8, 11), (5, 16), (5, 17), (5, 18), (10, 20), (10, 21)}
    return [[v for x in range(tw) for v in ((150, 172, 232, 150) if (x, y) in drops else (0, 0, 0, 0))]
            for y in range(th)]


def _desk() -> list:
    """A tile of the reading table's top, seen from above: three long oak
    boards, each its own shade, with streaks of grain running along them and
    a dark seam between; one board has a joint. Tiles seamlessly both ways."""
    tw, bh = 160, 12
    boards = ((108, 66, 40), (98, 60, 36), (114, 72, 44))
    rows = []
    for y in range(3 * bh):
        b, by = divmod(y, bh)
        row = []
        for x in range(tw):
            c = boards[b]
            if by == bh - 1:
                c = (56, 34, 22)
            elif b == 1 and x == 97:
                c = (62, 38, 24)
            elif _hash(x // 11 + b * 7, by, b) > 0.8:
                c = _tone(c, 0.88)
            elif _hash(x // 17 + b * 3, by, b + 5) > 0.9:
                c = _tone(c, 1.08)
            elif by == 0:
                c = _tone(c, 1.1)
            row.extend(c)
        rows.append(row)
    return rows


def _tabletop() -> list:
    """The side table's round top seen up close, as if you were standing at
    it: the far curve of its edge, and its boards running toward you, lit
    from the left by the fire and dithered like the room. Clear outside the
    table, and it runs off the bottom of the image (and of the screen)."""
    w, h = 200, 50
    cx, cy, rx, ry = 100, 64, 104, 60
    boards = ((124, 76, 46), (114, 70, 42), (130, 82, 50), (118, 72, 44))
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            e = math.hypot((x + 0.5 - cx) / rx, (y + 0.5 - cy) / ry)
            if e > 1:
                row.extend((0, 0, 0, 0))
                continue
            # Boards converge a little toward the far edge.
            xb = cx + (x + 0.5 - cx) * (1.25 - 0.25 * y / h)
            b = int(xb // 26)
            c = boards[b % len(boards)]
            if xb % 26 < 1.2:
                c = (70, 42, 26)
            elif _hash(int(xb) // 3, y // 4 + b, 21) > 0.86:
                c = _tone(c, 0.88)
            if e > 0.965:
                c = (176, 118, 72) if y < cy - ry * 0.7 else (84, 50, 30)   # the rim
            light = 0.3 + 0.42 * (1 - x / w) + 0.12 * (y / h)
            lvl = min(LEVELS - 1, int(light * (LEVELS - 1) + (BAYER[y % 4][x % 4] + 0.5) / 16))
            row.extend((*_shade(c, lvl / (LEVELS - 1)), 255))
        rows.append(row)
    return rows


# The open book seen from above (drawn by build.py's _READ_JS): the room it
# needs round the page, in art pixels (top, right, bottom, left): the
# block's depth below, the spine to the left.
BOOK_FRAME = (2, 2, 10, 6)
# Round a loose document on the table: the sheets under the top one peek
# out a little on every side, most toward the bottom right (top, right,
# bottom, left), in art pixels.
DOC_FRAME = (2, 5, 6, 3)


def _mug_side(k: int = 2) -> list:
    """The mug in three-quarter view from above, to match the book: you
    look down into it, so its mouth is a wide ellipse, the rim lit on the
    fire's side, tea inside catching the fire; below, the body is a short
    cylinder, bright on the fire's side and falling into shadow on the
    other, with a red band round it; the handle in shadow on the right.
    Drawn k times as finely as the room's own mug, so it's in proportion
    with the book lying next to it."""
    w, h = 17 * k, 18 * k
    cx, top, bot, rx, ry = 7 * k, 4.5 * k, 13.5 * k, 6 * k, 3.6 * k
    clear, line = (0, 0, 0, 0), (52, 34, 26, 255)
    cream = (240, 228, 204)
    band = (176, 58, 46)
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            px, py = x + 0.5, y + 0.5
            e_top = ((px - cx) / rx) ** 2 + ((py - top) / ry) ** 2
            e_bot = ((px - cx) / rx) ** 2 + ((py - bot) / ry) ** 2
            body = abs(px - cx) <= rx and top <= py <= bot or e_bot <= 1
            c = clear
            nx = max(-1.0, min(1.0, (px - cx) / rx))
            if e_top <= 1:
                # Looking in: the tea sits well down, so the far wall shows
                # above it; that wall is lit across from the fire, the near
                # one in the rim's shadow, as is the tea's fire-side edge.
                inner = ((px - cx) / (rx - 1.3 * k)) ** 2 + ((py - top - 0.9 * k) / (ry - 1.4 * k)) ** 2
                if e_top > 0.84:
                    lip = 1.12 if px < cx and py < top + 0.5 * k else 0.98 if px < cx else 0.78
                    c = line if py > top + 0.6 * k and px > cx + 1.5 * k else (*_tone(cream, lip), 255)
                elif inner <= 1:
                    glint = ((px - (cx + 1.6 * k)) / (1.1 * k)) ** 2 + ((py - (top + 0.4 * k)) / (0.45 * k)) ** 2 <= 1
                    shade = 0.62 if nx < -0.45 else 1.0 if py > top + 0.6 * k else 0.82
                    c = (226, 156, 88, 255) if glint else (*_tone((100, 56, 30), shade), 255)
                    if inner > 0.78 and py < top + 0.9 * k:
                        c = (*_tone((100, 56, 30), 0.55), 255)   # the edge where tea meets wall
                else:
                    c = (*_tone(cream, 0.62 if px < cx else 0.95), 255)   # the inside wall
            elif body:
                # A cylinder lit from the fire's side: diffuse light falling
                # round it, a highlight near the lit edge, the core of the
                # shadow, then a little light bounced back at the far edge;
                # stepped, as pixel art is, and dithered between steps.
                diffuse = max(0.0, -nx * 0.75 + math.sqrt(max(0.0, 1 - nx * nx)) * 0.62)
                tone = 0.4 + 0.66 * diffuse
                if -0.78 < nx < -0.5:
                    tone += 0.16
                if nx > 0.82:
                    tone += 0.1
                if py > bot + 0.2 * ry:
                    tone *= 0.82                                  # where it meets the table
                step = 0.11
                tone = (math.floor(tone / step + (BAYER[y % 4][x % 4] + 0.5) / 16)) * step
                off = 0.6 * ry * math.sqrt(max(0.0, 1 - nx * nx))  # bands follow the curve round
                base = band if 7.2 * k + off <= py < 9.2 * k + off else cream
                c = (*_tone(base, tone), 255)
                if abs(px - cx) > rx - 0.7 or (e_bot > 0.8 and py > bot):
                    c = line
            elif 13 * k <= x < 16 * k and 7 * k <= y < 14 * k:
                hole = 13 * k + 1 <= x < 15 * k - 1 and 8.5 * k <= y < 12.5 * k
                edge = x >= 16 * k - 1 or y < 7 * k + 1 or y >= 14 * k - 1
                if hole:
                    c = clear
                elif edge:
                    c = line
                else:
                    # the handle: its top catches light, its outer side less,
                    # its underside in shadow
                    t = 0.92 if y < 8.5 * k else 0.5 if y >= 12.5 * k else 0.72 if x < 15 * k - 1 else 0.6
                    c = (*_tone(cream, t), 255)
            row.extend(c)
        rows.append(row)
    return rows


# --- The table from above (the essay pages) ------------------------------------
# The same corner of the room seen from overhead, as if you were standing
# over the side table: the table in the middle, on the rug; the hearth at
# the top left with the fire at its back; the cat curled on the rug toward
# the fire; a corner of the armchair at the top right. Lit by the same model
# as the room, from the fire. Coordinates are its own art pixels.
AERIAL = (240, 150)             # width, height
AERIAL_FIRE = (30, 6)           # the fire, at the back of the hearth
AERIAL_REACH = 96               # the fire's reach here (the view is closer)
AERIAL_TABLE = (150, 86, 100)   # centre x, y and radius of the table's top


def _cat_part(px, py):
    """Which part of the overhead cat (as an ellipse cx, cy, rx, ry) a point
    is on, the head over the body over the tail, or None."""
    if math.hypot((px - 32) / 5, (py - 68) / 4.5) <= 1:
        return (32, 68, 5, 4.5)
    if (int(px), int(py)) in ((29, 63), (30, 63), (35, 63), (36, 63), (29, 64), (30, 64), (35, 64), (36, 64)):
        return (32, 68, 5, 4.5)
    if math.hypot((px - 40) / 11, (py - 74) / 9) <= 1:
        return (40, 74, 11, 9)
    if 1.0 < math.hypot((px - 42) / 13, (py - 76) / 10) <= 1.2 and py > 76:
        return (42, 76, 13.6, 11)
    return None


def _aerial_paint():
    """Base colours, self-lit pixels and shadows for the overhead view."""
    aw, ah = AERIAL
    base = [[(0, 0, 0)] * aw for _ in range(ah)]
    emit = [[None] * aw for _ in range(ah)]
    occl = [[1.0] * aw for _ in range(ah)]
    tx, ty, tr = AERIAL_TABLE

    oak = (124, 76, 46)
    rug_rings = ((1.0, (92, 34, 32)), (0.95, (176, 96, 52)), (0.86, (130, 46, 38)),
                 (0.79, (198, 146, 78)), (0.73, (54, 86, 84)))
    stone = (128, 116, 106)
    vel, vel_lt, vel_dk = (150, 50, 44), (212, 100, 68), (84, 26, 30)
    fur, fur_rim = (26, 22, 32), (190, 116, 80)
    for y in range(ah):
        for x in range(aw):
            px, py = x + 0.5, y + 0.5
            # Floorboards, running across, each its own shade, ends staggered.
            row = y // 8
            off = (row * 37) % 60
            c = _tone(oak, 0.88 + 0.22 * _hash(row, (x + off) // 60, 2))
            if y % 8 == 7 or (x + off) % 60 == 0:
                c = (78, 46, 28)
            # The rug: an oval of rings with a patterned field.
            e = math.hypot((px - 140) / 150, (py - 110) / 90)
            for k, ring in rug_rings:
                if e <= k:
                    c = ring
            if e <= 0.73 and (x + 2 * y) % 8 == 0:
                c = (210, 168, 98)
            # The hearth, seen from above and in front: a raised stone slab
            # of bevelled stones (each lit on its fire side, shadowed on the
            # other), darker where it tucks in against the wall, warmed by
            # the glow spilling out of the firebox; its front and side faces
            # drop to the floor, darkening as they go down. Two pilasters
            # stand up either side of the firebox, their inner faces lit by
            # the fire; the firebox is recessed, its walls angling in.
            if x < 66 and y < 22:
                sx_, sy_ = (x + (y // 6) % 2 * 4) % 9, y % 6
                c = _tone(stone, 0.86 + 0.3 * _hash(x // 9 + (y // 6) % 2, y // 6, 5))
                if sy_ == 0 or sx_ == 0:
                    c = _tone(c, 1.16)                   # the bevel's lit edge
                elif sy_ == 4 or sx_ == 7:
                    c = _tone(c, 0.74)                   # its shadowed edge
                if sy_ == 5 or sx_ == 8:
                    c = (64, 56, 52)                     # mortar
                c = _tone(c, 0.72 + 0.28 * min(1, y / 8))   # tucked under the wall, less light
                glow = max(0.0, 1 - math.hypot((px - 30) / 26, (py - 10) / 10))
                c = tuple(round(ch + (t - ch) * 0.45 * glow) for ch, t in zip(c, (236, 150, 80)))
            if x < 66 and 22 <= y < 27:                  # the slab's front face
                c = _tone(stone, (1.12, 0.78, 0.68, 0.58, 0.48)[y - 22])
                if y > 22 and (x + 4 * (y > 24)) % 11 == 10:
                    c = (52, 46, 42)
                if y == 26:
                    c = (40, 34, 32)
            if 62 <= x < 66 and y < 27:                  # its side face, the fire's far side
                c = _tone(stone, (1.0, 0.62, 0.52, 0.42)[x - 62])
                if y >= 22:
                    c = _tone(c, 0.8)
            for p0 in (2, 50):                           # the pilasters
                if p0 <= x < p0 + 8 and y < 15:
                    if y < 10:                           # the top, bevelled
                        c = _tone(stone, 1.2)
                        if y == 9 or x == p0 or x == p0 + 7:
                            c = _tone(stone, 0.95)
                        if y == 0:
                            c = _tone(stone, 0.7)
                    else:                                # the face, falling to the slab
                        c = _tone(stone, (0.8, 0.68, 0.6, 0.52, 0.44)[y - 10])
                    inner = x == p0 + 7 if p0 == 2 else x == p0
                    if inner and y < 15:
                        c = (196, 140, 96)               # the side that faces the fire
            if y < 3 and 10 <= x < 50:                   # the wall above the opening
                c = (56, 48, 46)
            fire_x0 = 10 + max(0, 3 - y // 2)            # the opening narrows toward the back
            fire_x1 = 50 - max(0, 3 - y // 2)
            if 10 <= x < 50 and 3 <= y < 10:
                if x < fire_x0 or x >= fire_x1:
                    c = (150, 104, 76) if x < 30 else (118, 82, 62)   # the inner walls, firelit
                else:
                    fx, fy = AERIAL_FIRE
                    heat = max(0.0, 1 - math.hypot((px - fx) / 18, (py - fy) / 5))
                    q = heat * 4 + (BAYER[y % 4][x % 4] + 0.5) / 16 - 0.5
                    ramp = ((34, 12, 12), (74, 22, 16), (132, 40, 20), (196, 78, 32), (236, 128, 50))
                    emit[y][x] = ramp[max(0, min(4, round(q)))] if y > 3 else (30, 20, 20)
                    if y in (7, 8) and 16 <= x < 44 or y == 5 and 20 <= x < 40:
                        emit[y][x] = (52, 28, 20) if (x + y) % 5 else (250, 170, 80)   # the logs
            # The armchair's corner, top right: its back along the top, an
            # arm down the side, the seat between.
            if x >= 228 and y < 24:
                c = vel_lt
                if y < 9:
                    c = vel_dk
                elif x < 234:
                    c = vel
                if x == 228 or y == 23:
                    c = (246, 156, 96) if x == 228 else vel_dk
            # The cat, curled on the rug toward the fire: shaded as a round
            # form, after the rest (see below).
            if _cat_part(px, py):
                c = fur
            base[y][x] = c
    # The cat, modelled: each part a dome, lightest where it faces up and
    # toward the fire, sinking to near black at its far, lower edge; the
    # head set off from the body by a dark crease; pink in the ears; the
    # tail a lit ridge; the fire's rim along its edge; its shadow on the rug.
    tones = ((10, 9, 16), (24, 20, 30), (42, 35, 48), (68, 56, 68), (104, 84, 90))
    for y in range(56, 92):
        for x in range(20, 60):
            px, py = x + 0.5, y + 0.5
            part = _cat_part(px, py)
            if not part:
                if _cat_part(px - 3, py - 3):
                    occl[y][x] = min(occl[y][x], 0.5)
                continue
            cx, cy, rx, ry = part
            dx, dy = (px - cx) / rx, (py - cy) / ry
            dome = math.sqrt(max(0.0, 1 - min(1.0, dx * dx + dy * dy)))
            lit = 0.55 * dome + 0.45 * max(0.0, -(dx * 0.35 + dy * 0.95))   # up, toward the fire
            q = lit * 4 + (BAYER[y % 4][x % 4] + 0.5) / 16 - 0.5
            base[y][x] = tones[max(0, min(4, round(q)))]
            if part[0] == 40 and math.hypot((px - 32) / 6.2, (py - 68) / 5.6) <= 1:
                base[y][x] = tones[0]                      # the crease round the head
            if dx * dx + dy * dy > 0.72 and dy < -0.2:
                base[y][x] = fur_rim                       # the fire on its edge
    for x, y in ((30, 64), (35, 64)):
        base[y][x] = (150, 84, 96)                         # inside the ears
    for x, y in ((31, 69), (32, 69), (34, 69), (35, 69)):
        base[y][x] = (90, 74, 62)                          # closed eyes
    for y in range(ah):
        for x in range(aw):
            px, py = x + 0.5, y + 0.5
            # The table's shadow on the rug, thrown away from the fire.
            if math.hypot(px - tx - 7, py - ty - 6) <= tr:
                occl[y][x] = 0.5
            # The hearth's shadow on the floor, below and right of the slab,
            # dense against it and thinning out (dithered, like the light).
            dist = max(y - 27 if x < 66 else -1, x - 66 if y < 27 else -1,
                       min(y - 27, x - 66) if x >= 66 and y >= 27 else -1)
            if 0 <= dist < 6 and x < 72 and y < 33:
                if dist < 3 or BAYER[y % 4][x % 4] < (6 - dist) * 3:
                    occl[y][x] = min(occl[y][x], 0.35 + 0.08 * dist)
            # The chair's shadow on the floor below it.
            if 222 <= x < 228 and y < 28 or x >= 222 and 24 <= y < 30:
                occl[y][x] = min(occl[y][x], 0.55)
            # The table's top: boards running toward you, a rim round it.
            d = math.hypot(px - tx, py - ty)
            if d <= tr:
                b = int((px - tx + tr) // 22)
                c = _tone((132, 82, 50), 0.9 + 0.2 * _hash(b, 9))
                if (px - tx + tr) % 22 < 1:
                    c = (74, 44, 28)
                elif _hash(x // 2, y // 9 + b, 4) > 0.9:
                    c = _tone(c, 0.9)
                if d > tr - 2:
                    c = (176, 118, 72) if py < ty else (88, 52, 32)
                base[y][x] = c
                occl[y][x] = 1.0
    return base, emit, occl


def _aerial_render(paint, reach: float) -> list:
    """Light the overhead view the way _render lights the room: dither from
    the full fire, dim the weaker frame without changing the pattern."""
    base, emit, occl = paint
    aw, ah = AERIAL
    fx, fy = AERIAL_FIRE

    def lux_a(x, y, r):
        return 0.12 + 0.88 / (1 + (math.hypot(x - fx, y - fy) / r) ** 2)
    rows = []
    for y in range(ah):
        row = []
        for x in range(aw):
            if emit[y][x] is not None:
                row.extend(emit[y][x])
                continue
            full = lux_a(x + 0.5, y + 0.5, AERIAL_REACH)
            l = full * occl[y][x]
            lvl = min(LEVELS - 1, int(l * (LEVELS - 1) + (BAYER[y % 4][x % 4] + 0.5) / 16))
            dim = lux_a(x + 0.5, y + 0.5, reach) / full
            row.extend(_shade(base[y][x], lvl / (LEVELS - 1) * dim))
        rows.append(row)
    return rows


def _mug_top() -> list:
    """The mug from above: a cream rim around a disc of tea with the fire
    caught in it, and its handle."""
    w, h, cx, cy, r = 18, 14, 7, 7, 6.2
    clear, line = (0, 0, 0, 0), (58, 38, 28, 255)
    rows = []
    for y in range(h):
        row = []
        for x in range(w):
            d = math.hypot(x + 0.5 - cx, y + 0.5 - cy)
            if d <= r - 2:
                c = (210, 140, 80, 255) if (x, y) in ((5, 5), (6, 5), (5, 6)) else (84, 48, 28, 255)
            elif d <= r - 0.9:
                c = (238, 226, 200, 255) if x < cx + 2 else (196, 182, 156, 255)
            elif d <= r:
                c = line
            elif 13 <= x <= 16 and 4 <= y <= 9:
                hole = 14 <= x <= 15 and 6 <= y <= 7
                edge = x == 16 or y in (4, 9)
                c = clear if hole else line if edge else (214, 200, 174, 255)
            else:
                c = clear
            row.extend(c)
        rows.append(row)
    return rows


def _png(path: Path, rows: list, alpha: bool = False) -> None:
    channels = 4 if alpha else 3
    h, w = len(rows), len(rows[0]) // channels
    raw = b"".join(b"\x00" + bytes(r) for r in rows)

    def chunk(kind, data):
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6 if alpha else 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 9))
        + chunk(b"IEND", b""))


def _frame() -> list:
    """A 12 x 12 nine-slice for the reading page's border: a dark outline,
    two pixels of lit walnut, a shadow line, gold studs at the corners, and
    clipped outer corners so it reads as drawn rather than boxed."""
    size, clear = 12, (0, 0, 0, 0)
    outline, wood, wood_lt, inner = (34, 20, 16, 255), (96, 58, 36, 255), (150, 98, 60, 255), (52, 30, 20, 255)
    gold, gold_lt = (214, 170, 84, 255), (252, 226, 150, 255)
    rows = []
    for y in range(size):
        row = []
        for x in range(size):
            d = min(x, y, size - 1 - x, size - 1 - y)
            cx, cy = min(x, size - 1 - x), min(y, size - 1 - y)
            if cx == 0 and cy == 0:
                c = clear
            elif cx <= 2 and cy <= 2 and cx >= 1 and cy >= 1:
                c = gold_lt if (cx, cy) == (1, 1) else gold
            elif d == 0:
                c = outline
            elif d == 1:
                c = wood_lt if (x < size / 2 or y < size / 2) and x <= y + 6 else wood
            elif d == 2:
                c = wood
            elif d == 3:
                c = inner
            else:
                c = clear
            row.extend(c)
        rows.append(row)
    return rows


def _strip(frames: list, box: tuple) -> list:
    """Crop the same box out of several full renders and lay the crops side
    by side, left to right, as one strip of animation frames."""
    x, y, w, h = box
    x, y = x + OX, y + OY
    return [sum((f[row][3 * x:3 * (x + w)] for f in frames), []) for row in range(y, y + h)]


def write(out_dir: Path) -> None:
    """Paint the room and write room-a.png and room-b.png (the same room at
    two strengths of firelight, alternated to make it flicker), flames.png
    (a strip of animation frames), rain.png (a tile), frame.png (the
    reading page's border), and cat-*.png and painting-*.png (strips of
    frames for the things that move when pointed at, in both lights)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    art = _paint()
    for name, reach in (("a", FIRE_REACH), ("b", FIRE_REACH * FIRE_LOW)):
        _png(out_dir / f"room-{name}.png", _render(art, reach))
        cats = [_render(_paint(cat=p), reach) for p in CAT_POSES]
        _png(out_dir / f"cat-{name}.png", _strip(cats, CAT_BOX))
        tilts = [_render(_paint(tilt=t), reach) for t in PAINTING_TILTS]
        _png(out_dir / f"painting-{name}.png", _strip(tilts, PAINTING_BOX))
    _png(out_dir / "flames.png", _flames(), alpha=True)
    _png(out_dir / "rain.png", _rain(), alpha=True)
    _png(out_dir / "frame.png", _frame(), alpha=True)
    _png(out_dir / "spider.png", _spider(), alpha=True)
    _png(out_dir / "desk.png", _desk())
    _png(out_dir / "mug-top.png", _mug_top(), alpha=True)
    _png(out_dir / "tabletop.png", _tabletop(), alpha=True)
    _png(out_dir / "mug-side.png", _mug_side(), alpha=True)
    _png(out_dir / "hearth.png", _strip([_render(_paint(), FIRE_REACH)], HEARTH_BOX))
