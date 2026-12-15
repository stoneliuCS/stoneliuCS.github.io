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
# The circle of light, and the fire inside it.
CIRCLE = (120, 98, 124)         # centre x, centre y, radius
FIRE = (77, 124)
FIRE_REACH = 64                 # distance at which the fire's light halves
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

# Where the animated layers go: the fire in the hearth, rain in the window.
FIRE_BOX = (68, 117, 18, 16)    # x, y, w, h
WINDOW_GLASS = (34, 55, 16, 36)  # x, y, w, h of the rectangle the arch sits in


# --- Light --------------------------------------------------------------------

def lux(x: float, y: float, reach: float = FIRE_REACH, circle: tuple = CIRCLE) -> float:
    """Light at an art-pixel position, 0..1: the fire's falloff, inside a
    circle whose rim fades to nothing over its last few pixels."""
    cx, cy, r = circle
    edge = math.hypot(x - cx, y - cy)
    mask = min(1.0, max(0.0, (r - edge) / 14))
    d = math.hypot(x - FIRE[0], y - FIRE[1])
    fire = 1 / (1 + (d / reach) ** 2)
    return mask * (0.22 + 0.78 * fire)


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
    # The bookcase shadows the wall beside it, away from the fire.
    a.shadow([(r, t), (r + 12, t + 4), (r + 12, b), (r, b)], 0.5)


def _chair(a: Art):
    """A wingback, side-on, facing left into the fire."""
    vel, vel_lt, vel_dk = (134, 44, 40), (182, 76, 58), (88, 28, 30)
    leg = (58, 34, 22)
    a.rect(105, 140, 107, 148, leg)
    a.rect(127, 140, 129, 148, leg)
    a.rect(104, 128, 132, 141, vel_dk)                       # skirt
    a.rect(121, 104, 133, 136, vel)                          # back
    a.ellipse(127, 105, 6, 4, vel)
    a.poly([(121, 104), (113, 107), (114, 122), (121, 122)], vel_lt)  # wing
    a.rect(106, 124, 124, 129, vel_lt)                       # cushion
    a.rect(102, 117, 116, 136, vel)                          # arm
    a.ellipse(109, 117, 7.5, 3, vel_lt)
    a.ellipse(103, 121, 2.5, 3.5, vel_lt)                    # arm scroll
    a.rect(102, 128, 116, 129, vel_dk)
    for by in (110, 117, 124):
        a.put(127, by, vel_dk)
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
    a.shadow([(104, 146), (130, 146), (168, 154), (150, 160), (110, 151)], 0.45)
    # A mug on the arm.
    a.rect(106, 110, 110, 114, (226, 214, 190))
    a.rect(109, 110, 110, 114, (176, 164, 140))
    a.put(110, 111, (226, 214, 190))
    a.put(110, 112, (226, 214, 190))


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
    rows = []
    for y in range(a.h):
        row = []
        for x in range(a.w):
            e = a.emit[y][x]
            if e is not None:
                row.extend(e)
                continue
            l = lux(x - OX + 0.5, y - OY + 0.5, reach) * a.occl[y][x]
            lvl = min(LEVELS - 1, int(l * (LEVELS - 1) + (BAYER[y % 4][x % 4] + 0.5) / 16))
            row.extend(_shade(a.base[y][x], lvl / (LEVELS - 1)))
        rows.append(row)
    return rows


def _flames(frames: int = 4) -> list:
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
                    ht = ht * (1 + 0.16 * math.sin(f * math.pi / 2 + i * 1.9))
                    if h >= ht:
                        continue
                    sway = math.sin(h * 0.45 + f * 1.57 + i) * 0.9 * (h / ht)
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
    for name, reach in (("a", FIRE_REACH), ("b", FIRE_REACH * 0.9)):
        _png(out_dir / f"room-{name}.png", _render(art, reach))
        cats = [_render(_paint(cat=p), reach) for p in CAT_POSES]
        _png(out_dir / f"cat-{name}.png", _strip(cats, CAT_BOX))
        tilts = [_render(_paint(tilt=t), reach) for t in PAINTING_TILTS]
        _png(out_dir / f"painting-{name}.png", _strip(tilts, PAINTING_BOX))
    _png(out_dir / "flames.png", _flames(), alpha=True)
    _png(out_dir / "rain.png", _rain(), alpha=True)
    _png(out_dir / "frame.png", _frame(), alpha=True)
