#!/usr/bin/env python3
"""Build the static site.

The source files are PLAIN CommonMark documents with YAML frontmatter carrying
the title and date. Everything needed for the web is resolved here: the body is
rendered to HTML by markdown-it, wrapped in the page chrome (header, title,
date, footer, links to the other essays), and <title>/<link> are injected into
<head>.

Essays live flat in content/essays/*.md. Each gets a permanent URL at
/essays/<slug>.html, and the newest one is also served as the front page.
Adding an essay means adding a file — nothing here needs to change.

Frontmatter: title and date (YYYY-MM-DD) are required. Optional: slug,
description, and form, what the piece is in the room:
  form: book       a book on the shelf, read as an open two-page book (default)
  form: document   a sheaf of loose copy paper, read a sheet at a time
"""

import datetime
import hashlib
import re
import shutil
import sys
from html import escape as html_escape
from pathlib import Path

import yaml
from markdown_it import MarkdownIt

import pixelroom

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
ESSAYS = CONTENT / "essays"
FORMS = ("book", "document")
OUT = ROOT / "_site"
CSS_FILE = CONTENT / "assets" / "css" / "styles.css"
CSS_HREF = "/assets/css/styles.css"

# Lora for the essays: a serif with a large x-height and true italics.
# Pixelify Sans for the front page's hover labels, to match the pixel art.
FONTS_HREF = (
    "https://fonts.googleapis.com/css2"
    "?family=Lora:ital,wght@0,400;0,500;0,600;0,700;1,400;1,600"
    "&family=Pixelify+Sans:wght@400;600"
    "&display=swap"
)

# Google Analytics (GA4) Measurement ID, e.g. "G-XXXXXXXXXX". Find it under
# analytics.google.com -> Admin -> Data Streams -> your web stream. It is public
# (served in every page's HTML), so it's fine to commit. Leave "" to disable.
GA_MEASUREMENT_ID = "G-7SRSHNGC31"


def ga_snippet() -> str:
    """The standard gtag.js snippet, or "" when no Measurement ID is set."""
    if not GA_MEASUREMENT_ID:
        return ""
    return (
        f'    <script async src="https://www.googletagmanager.com/gtag/js?id={GA_MEASUREMENT_ID}"></script>\n'
        f"    <script>\n"
        f"      window.dataLayer = window.dataLayer || [];\n"
        f"      function gtag(){{dataLayer.push(arguments);}}\n"
        f"      gtag('js', new Date());\n"
        f"      gtag('config', '{GA_MEASUREMENT_ID}');\n"
        f"    </script>\n"
    )


def css_href() -> str:
    """CSS link with a content-hash query so browsers/CDNs can't serve a stale
    stylesheet: the URL changes whenever styles.css changes."""
    digest = hashlib.sha1(CSS_FILE.read_bytes()).hexdigest()[:8]
    return f"{CSS_HREF}?v={digest}"

# The markdown renderer. "commonmark" is the strict preset — no tables, no
# strikethrough, no arbitrary HTML — so what a source file means is exactly what
# CommonMark says it means, with no dialect surprises. Enable plugins here if an
# essay ever genuinely needs more.
_md = MarkdownIt("commonmark", {"typographer": True}).enable(
    # Typst applied smart typography automatically, so straight quotes came out
    # curly and "--" came out as an en dash. Keeping these on means converted
    # essays render exactly as they did before.
    ["smartquotes", "replacements"]
)


def page(body: str, title: str, canonical: str = "", body_class: str = "") -> str:
    """Wrap a rendered body in a complete HTML document. `body_class` lets the
    stylesheet tell the two kinds of page apart: the library is full-bleed, an
    essay is a centred column."""
    # The newest essay is served at both "/" and its permanent path; a canonical
    # link marks the permanent one as authoritative so the two aren't read as
    # duplicate pages.
    canon = f'    <link rel="canonical" href="{canonical}">\n' if canonical else ""
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en">\n'
        "  <head>\n"
        '    <meta charset="utf-8">\n'
        '    <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"    <title>{html_escape(title)}</title>\n"
        '    <link rel="preconnect" href="https://fonts.googleapis.com">\n'
        '    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        f'    <link rel="stylesheet" href="{FONTS_HREF}">\n'
        f'    <link rel="stylesheet" href="{css_href()}">\n'
        f"{ga_snippet()}"
        f"{canon}"
        "  </head>\n"
        f'  <body{f" class=\"{body_class}\"" if body_class else ""}>\n'
        f"{body}"
        "  </body>\n"
        "</html>\n"
    )




# Number of spine colourways defined in the stylesheet (.book--1 ... .book--6).
_SPINES = 6
# Spine sizes, in the room's art pixels (see pixelroom.py). A shelf is 30 art
# pixels high, so the tallest book leaves room to lift when pointed at.
_SPINE_W = (5, 8)
_SPINE_H = (20, 28)


def _doc_geometry(p: dict) -> tuple[int, int, int]:
    """A document lying flat on the shelf: a low sheaf of paper, its width
    (and how many sheets thick it looks) seeded from the slug like a spine."""
    seed = int(hashlib.sha1(p["slug"].encode()).hexdigest()[:8], 16)
    return 13 + seed % 4, 3 + (seed >> 4) % 2, 0


def _geometry(p: dict) -> tuple[int, int, int]:
    """A book's spine width, height and colourway, as (w, h, variant), in art
    pixels.

    Seeded from the slug rather than from shelf position, so an essay keeps the
    same spine forever — publishing a new one doesn't reshuffle the bookcase."""
    seed = int(hashlib.sha1(p["slug"].encode()).hexdigest()[:8], 16)
    height = _SPINE_H[0] + seed % (_SPINE_H[1] - _SPINE_H[0] + 1)
    width = _SPINE_W[0] + (seed >> 8) % (_SPINE_W[1] - _SPINE_W[0] + 1)
    return width, height, seed % _SPINES + 1


def emit(out_rel: str, body: str, title: str, canonical: str = "",
         body_class: str = "") -> None:
    dest = OUT / out_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(page(body, title, canonical, body_class))


# A leading `---` fence, the YAML inside it, a closing `---` on its own line,
# then the markdown body. Non-greedy so the first closing fence wins, and `.`
# matches newlines (re.S) so the two halves can span lines.
_FRONTMATTER = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*\r?\n?(.*)\Z", re.S)


def read_post(src: Path) -> tuple[dict, str]:
    """Split a markdown essay into its YAML frontmatter and its body."""
    m = _FRONTMATTER.match(src.read_text())
    if not m:
        raise RuntimeError(
            f"{src.name}: missing YAML frontmatter\n"
            "  -> add a block at the very top of the file:\n"
            "     ---\n"
            "     title: ...\n"
            "     date: YYYY-MM-DD\n"
            "     ---"
        )
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise RuntimeError(f"{src.name}: frontmatter must be a YAML mapping")
    return meta, m.group(2)


def post_entry(src: Path, meta: dict) -> dict:
    """Expand an essay's metadata into a full manifest entry, deriving the
    mechanical fields (url, output path, both date formats) so they can't drift
    out of sync. Essays live flat in content/essays/ — no sections, no
    categories, so the folder layout carries no meaning."""
    # YAML parses a bare `date: 2026-09-07` into a datetime.date already, but
    # quoting it in the frontmatter yields a plain string — accept both rather
    # than making the quoting style load-bearing.
    raw = meta.get("date")
    if isinstance(raw, datetime.datetime):
        date = raw.date()
    elif isinstance(raw, datetime.date):
        date = raw
    else:
        try:
            date = datetime.date.fromisoformat(str(raw))
        except ValueError:
            raise RuntimeError(f"{src.name}: frontmatter needs a date as YYYY-MM-DD")
    if not meta.get("title"):
        raise RuntimeError(f"{src.name}: frontmatter needs a title")

    slug = meta.get("slug")
    if not slug:
        # Derive a URL-safe slug from the title: spaces -> hyphens, then drop any
        # character that isn't alnum/hyphen (e.g. "?", "(", ")", ",") so the
        # filename/URL can't break (a literal "?" would be read as a query string).
        slug = re.sub(r"[^a-z0-9-]", "", meta["title"].lower().replace(" ", "-"))
        slug = re.sub(r"-+", "-", slug).strip("-")
    # What it is in the room: a book on the shelf (the default), or a
    # document, a sheaf of loose copy paper.
    form = str(meta.get("form", "book")).strip().lower()
    if form not in FORMS:
        raise RuntimeError(f"{src.name}: form must be one of {', '.join(FORMS)}, not {form!r}")
    out_rel = f"essays/{slug}.html"
    entry = {
        "src": src.relative_to(CONTENT).as_posix(),
        "out": out_rel,
        "url": "/" + out_rel,
        "slug": slug,
        "title": meta["title"],
        "date_meta": f"{date:%d %b %Y}",
        "date_list": f"{date:%B} {date.day}, {date:%Y}",
        "_date": date.isoformat(),
        "form": form,
    }
    if meta.get("description"):
        entry["description"] = meta["description"]
    return entry


def discover_posts() -> list:
    """Build the essay list from content/essays/*.md, oldest first — the order
    they go on the shelf, left to right by publication date, so each new essay
    is added at the right-hand end. Flat glob (not rglob): essays don't nest,
    so a folder carries no meaning. The body rides along on each entry so every
    source file is read exactly once."""
    posts = []
    for src in sorted(ESSAYS.glob("*.md")):
        meta, body = read_post(src)
        entry = post_entry(src, meta)
        entry["body"] = body
        posts.append(entry)
    posts.sort(key=lambda p: p["_date"])
    return posts


# The only chrome on a reading page: an arrow back to the shelf, no words.
# aria-label carries the name for screen readers, which would otherwise
# announce a bare arrow glyph; title gives sighted users the same on hover.
_BACK = (
    '<a class="back" href="/" aria-label="Back to the library"'
    ' title="Back to the library"><span class="back-arrow"></span></a>\n'
)


# Arriving from the shelf, the page steps up out of the dark. The shelf
# leaves a flag in sessionStorage; with nothing there (a direct visit, a
# reload) the page simply appears. Runs first thing in <body> so the page
# never paints before the class is on.
_OPEN_JS = """<script>
(() => {
  const key = "stone-zone:open";
  const picked = sessionStorage.getItem(key);
  sessionStorage.removeItem(key);
  if (!picked || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  document.documentElement.classList.add("arriving");
})();
</script>
"""


# Reading in the room: the essay page keeps the front page's room behind
# the words, dimmed, exactly as it was.
def _reading_room() -> str:
    """The front page's room, the very same picture at the same scale and
    place, alive as it is there (flames, embers, rain, steam), behind the
    words."""
    fx, fy, fw, fh = pixelroom.FIRE_BOX
    embers = "".join(f'<span class="ember ember--{c}" aria-hidden="true"></span>' for c in "abcd")
    return (
        '<div class="reading-room" aria-hidden="true">'
        f'<div class="scene" style="--W:{pixelroom.CW};--H:{pixelroom.CH};'
        f'--ox:{pixelroom.OX};--oy:{pixelroom.OY}">'
        '<img class="frame frame--a" src="/assets/room/room-a.png" alt=""'
        f' width="{pixelroom.CW}" height="{pixelroom.CH}">'
        f'{_place("flames", pixelroom.FIRE_BOX)}'
        f'<span class="embers" style="--x:{fx};--y:{fy};--w:{fw};--h:{fh}" aria-hidden="true">{embers}</span>'
        f'{_place("rain", pixelroom.WINDOW_GLASS)}'
        f'<span class="steam" style="--x:{pixelroom.STEAM[0]};--y:{pixelroom.STEAM[1]}" aria-hidden="true">'
        '<i></i><i></i><i></i></span>'
        '</div></div>\n'
    )


# As you read on past the fire, the room sinks further back into the dark,
# so the words keep standing out against it.
_ROOM_JS = """<script>
(() => {
  const root = document.documentElement;
  const dim = () => root.style.setProperty("--dim", Math.min(1, scrollY / (0.5 * innerHeight)).toFixed(3));
  dim();
  addEventListener("scroll", dim, { passive: true });
  addEventListener("resize", dim);
})();
</script>
"""


def render_essay(p: dict) -> None:
    """Render one essay as words in the firelight, and write it to its
    permalink: the room from the armchair behind, dark and out of focus,
    and the writing in one clean column over it, scrolling as a page does."""
    w, h, variant = _geometry(p)
    book = "doc" if p["form"] == "document" else f"book--{variant}"
    text = (
        f'<main class="reading reading--{p["form"]}">'
        f'<article class="page prose" data-book="{book}" data-w="{w}" data-h="{h}">'
        '<header class="opening">'
        f'<h1 class="title">{html_escape(p["title"])}</h1>'
        f'<p class="byline">{p["date_list"]}</p>'
        '</header>'
        f'{_md.render(p["body"])}'
        '<p class="fin" aria-hidden="true"></p>'
        '</article>'
        '</main>\n'
    )
    emit(p["out"], _OPEN_JS + _reading_room() + _BACK + text + _ROOM_JS + _BOOK_JS + _CLOSE_JS + _SYNC_JS,
         p["title"], body_class="is-reading")
    print(f"  {p['src']} -> _site/{p['out']}")


# --- The room ---------------------------------------------------------------
# The front page is a pixel-art room in a circle of firelight, painted by
# pixelroom.py into PNGs at build time. The books are real links laid over the
# bookcase in that picture, positioned and sized in its art pixels; the
# stylesheet multiplies every art-pixel number by --px, the whole-number scale
# the picture is shown at.


def _shelve(posts: list) -> list:
    """Stand the books on the shelves, oldest first, left to right, top shelf
    then bottom. Returns (post, x, y, w, h, variant) per book, in art pixels.
    If the books would overflow both shelves, every spine is thinned evenly
    (down to 4 art pixels) so all of them still fit."""
    sizes = [_doc_geometry(p) if p["form"] == "document" else _geometry(p) for p in posts]
    room = sum(x1 - x0 for _, _, x0, x1 in pixelroom.SHELVES)
    need = sum(w for w, _, _ in sizes)
    if need > room:
        scale = room / need
        sizes = [(w if not v else max(4, int(w * scale)), h, v) for w, h, v in sizes]
        if sum(w for w, _, _ in sizes) > room:
            print(f"  warning: {len(posts)} books overflow the bookcase; widen pixelroom.SHELVES")
    placed, shelf = [], 0
    top, bottom, x0, x1 = pixelroom.SHELVES[0]
    x = x0
    for p, (w, h, v) in zip(posts, sizes):
        if x + w > x1 and shelf + 1 < len(pixelroom.SHELVES):
            shelf += 1
            top, bottom, x0, x1 = pixelroom.SHELVES[shelf]
            x = x0
        placed.append((p, x, bottom - h, w, h, v))
        x += w
    return placed


def _book(p: dict, x: int, y: int, w: int, h: int, variant: int) -> str:
    """One book on a shelf: a bare spine linking to the essay, shaded by the
    same firelight as the picture behind it. Nothing is written on the page;
    the title is in the hover tooltip and the link's accessible name."""
    b = 0.62 + 0.5 * pixelroom.lux(x + w / 2, y + h / 2)
    b = round(min(1.0, b) * 20) / 20
    label = f'{p["title"]} · {p["date_list"]}'
    return (
        f'<a class="book book--{variant}" href="{p["url"]}"'
        f' aria-label="{html_escape(label)}" data-tip="{html_escape(p["title"])}"'
        f' data-sub="{html_escape(p["date_list"])}"'
        f' style="--x:{x};--y:{y};--w:{w};--h:{h};--b:{b}"></a>'
    )


def _doc(p: dict, x: int, y: int, w: int, h: int) -> str:
    """A document on a shelf: loose sheets lying in a little stack, lit by
    the fire like the books; the title in the tooltip."""
    b = 0.62 + 0.5 * pixelroom.lux(x + w / 2, y + h / 2)
    b = round(min(1.0, b) * 20) / 20
    label = f'{p["title"]} · {p["date_list"]}'
    return (
        f'<a class="doc" href="{p["url"]}"'
        f' aria-label="{html_escape(label)}" data-tip="{html_escape(p["title"])}"'
        f' data-sub="{html_escape(p["date_list"])}"'
        f' style="--x:{x};--y:{y};--w:{w};--h:{h};--b:{b}"><i></i></a>'
    )


def _shelf_item(p, x, y, w, h, v) -> str:
    return _doc(p, x, y, w, h) if p["form"] == "document" else _book(p, x, y, w, h, v)


def _stirrer(name: str, box: tuple, frames: int) -> str:
    """A thing in the room that moves when pointed at (or tapped): a window
    onto its strip of frames, in both lights, stacked like the room's own
    two frames so it flickers in step with them."""
    x, y, w, h = box
    return (f'<span class="stir stir--{name}" style="--x:{x};--y:{y};--w:{w};--h:{h};--n:{frames}"'
            ' aria-hidden="true">'
            f'<i style="background-image:url(/assets/room/{name}-b.png)"></i>'
            f'<i class="lit" style="background-image:url(/assets/room/{name}-a.png)"></i></span>')


# Where each poster on the cork board leads (pixelroom.POSTERS).
POSTER_LINKS = {
    "github": ("GitHub", "https://github.com/stoneliuCS"),
    "linkedin": ("LinkedIn", "https://www.linkedin.com/in/stone-liu"),
    "leetcode": ("LeetCode", "https://leetcode.com/u/qwantumstone/"),
}


def _poster(name: str, box: tuple) -> str:
    """A poster on the board, as a link: a window onto the room's own two
    lights at that spot, so at rest it's invisible and on hover it lifts
    off the cork."""
    label, url = POSTER_LINKS[name]
    x, y, w, h = box
    return (f'<a class="poster" href="{url}" target="_blank" rel="noopener me"'
            f' aria-label="{label} (opens in a new tab)" data-tip="{label}"'
            f' data-sub="opens in a new tab" style="--x:{x};--y:{y};--w:{w};--h:{h}">'
            '<i style="background-image:url(/assets/room/room-b.png)"></i>'
            '<i class="lit" style="background-image:url(/assets/room/room-a.png)"></i></a>')


def _place(cls: str, box: tuple) -> str:
    x, y, w, h = box
    return f'<span class="{cls}" style="--x:{x};--y:{y};--w:{w};--h:{h}" aria-hidden="true"></span>'


# The 3D book used by both animations, picking one off the shelf and putting
# it back, so the two pages build exactly the same object. A book is a box:
# spine T wide, H tall, covers C deep, in multiples of the art pixel u, and
# it is brought close by a whole-number scale s so it never distorts. pose()
# places and turns it; hinge() opens the front cover by an angle.
_BOOK_JS = """<script>
window.StoneBook = (() => {
  const unit = () =>
    parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--px")) || 2;
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  const plain = (e) => e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey;

  function make(variant, T, H, left, top) {
    const u = unit();
    const C = Math.round((H * 0.72) / u) * u;
    const s = Math.max(2, Math.floor(Math.min((innerHeight * 0.62) / H, (innerWidth * 0.44) / C)));
    const el = document.createElement("div");
    el.className = "pick-fx pick-book " + variant;
    el.style.cssText = `left:${left}px;top:${top}px;width:${T}px;height:${H}px;` +
      `--u:${u}px;--T:${T}px;--C:${C}px`;
    el.innerHTML = '<span class="pb pb-spine"></span><span class="pb pb-back"></span>' +
      '<span class="pb pb-edge"></span><span class="pb pb-page"></span>' +
      '<span class="pb pb-cover"><span class="pb-out"></span><span class="pb-in"></span></span>';
    const pose = (x, y, k, turn) =>
      `perspective(2400px) translate(${x}px, ${y}px) scale(${k}) rotateY(${turn}deg)`;
    const hinge = (a) =>
      `rotateY(90deg) translateZ(${T / 2}px) translateX(${-C / 2}px) rotateY(${a}deg) translateX(${C / 2}px)`;
    return { el, cover: el.querySelector(".pb-cover"), u, C, s, pose, hinge };
  }

  // A sheet of night over the page. (Fading the book itself would flatten
  // its 3D, so the dark is always a separate layer.)
  function veil(extra = "") {
    const d = document.createElement("div");
    d.className = "pick-fx pick-dim " + extra;
    document.body.append(d);
    return d;
  }

  function prefetch(href) {
    const l = document.createElement("link");
    l.rel = "prefetch";
    l.href = href;
    document.head.append(l);
  }

  return { unit, still, plain, make, veil, prefetch };
})();
</script>
"""


# Picking a book: it lifts off the shelf and comes toward you, growing by a
# whole-number scale so it keeps its shape; turns in 3D to show its cover;
# and opens to its first page, while the room goes dark. Then the essay loads
# and steps in (see _OPEN_JS). Coming back from an essay plays the end of
# _CLOSE_JS in reverse here: the closed book, spine out, shrinks back into
# its place on the shelf as the firelight returns. Without JavaScript, or
# with a modifier key held, a book is just a link.
_PICK_JS = """<script>
(() => {
  const B3 = window.StoneBook;
  const books = [...document.querySelectorAll(".book")];
  const variantOf = (b) => [...b.classList].find((c) => /^book--[1-6]$/.test(c));
  let busy = false;

  for (const book of books) {
    book.addEventListener("click", (e) => {
      if (B3.plain(e)) return;
      e.preventDefault();
      if (busy) return;
      busy = true;
      sessionStorage.setItem("stone-zone:open", variantOf(book));
      if (B3.still()) { location.href = book.href; return; }
      B3.prefetch(book.href);
      pick(book);
    });
  }

  function pick(book) {
    const r = book.getBoundingClientRect();
    const b = B3.make(variantOf(book), r.width, r.height, r.left, r.top);
    const { u, C, s, pose, hinge } = b;
    const dx = innerWidth / 2 - (r.left + r.width / 2);
    const dy = innerHeight / 2 - (r.top + r.height / 2);
    const dim = B3.veil();
    document.body.append(b.el);
    book.style.visibility = "hidden";

    const D = 2300;
    dim.animate([{ opacity: 0 }, { opacity: 0.92 }],
      { duration: 800, easing: "steps(5)", fill: "forwards" });
    b.el.animate([
      { transform: pose(0, 0, 1, 0), easing: "steps(2)" },
      { transform: pose(0, -4 * u, 1, 0), offset: 0.08, easing: "steps(8)" },
      { transform: pose(dx, dy, s, 0), offset: 0.4, easing: "steps(5)" },
      { transform: pose(dx, dy, s, -90), offset: 0.58, easing: "steps(1)" },
      { transform: pose(dx, dy, s, -90), offset: 0.62, easing: "steps(6)" },
      { transform: pose(dx + (C * s) / 2, dy, s, -90), offset: 0.82 },
      { transform: pose(dx + (C * s) / 2, dy, s, -90) },
    ], { duration: D, fill: "forwards" });
    b.cover.animate([{ transform: hinge(0) }, { transform: hinge(-176) }],
      { duration: D * 0.2, delay: D * 0.62, easing: "steps(6)", fill: "forwards" });
    B3.veil("pick-curtain").animate([{ opacity: 0 }, { opacity: 1 }],
      { duration: 350, delay: D, easing: "steps(4)", fill: "forwards" })
      .finished.then(() => { location.href = book.href; });
  }

  function land(book) {
    const r = book.getBoundingClientRect();
    const b = B3.make(variantOf(book), r.width, r.height, r.left, r.top);
    const { u, s, pose } = b;
    const dx = innerWidth / 2 - (r.left + r.width / 2);
    const dy = innerHeight / 2 - (r.top + r.height / 2);
    const dim = B3.veil();
    dim.style.opacity = 1;
    b.el.style.transform = pose(dx, dy, s, 0);
    document.body.append(b.el);
    book.style.visibility = "hidden";
    dim.animate([{ opacity: 1 }, { opacity: 0 }],
      { duration: 900, delay: 250, easing: "steps(6)", fill: "forwards" });
    b.el.animate([
      { transform: pose(dx, dy, s, 0), easing: "steps(8)" },
      { transform: pose(0, -4 * u, 1, 0), offset: 0.8, easing: "steps(2)" },
      { transform: pose(0, 0, 1, 0) },
    ], { duration: 1000, delay: 150, fill: "both" }).finished.then(() => {
      book.style.visibility = "";
      b.el.remove();
      dim.remove();
    });
  }

  // The cat and the painting stir when pointed at; on a touch screen, when
  // tapped, for a few seconds.
  for (const thing of document.querySelectorAll(".stir, .spider")) {
    let rest;
    thing.addEventListener("pointerdown", (e) => {
      if (e.pointerType === "mouse") return;
      thing.classList.remove("is-on");
      void thing.offsetWidth;
      thing.classList.add("is-on");
      clearTimeout(rest);
      rest = setTimeout(() => thing.classList.remove("is-on"), 4000);
    });
  }

  const back = sessionStorage.getItem("stone-zone:return");
  sessionStorage.removeItem("stone-zone:return");
  if (back && !B3.still()) {
    const book = books.find((b) => new URL(b.href).pathname === back);
    if (book) land(book);
  }

  // Coming back with the browser's back button can restore this page as it
  // was left, mid-animation; put the shelf back.
  addEventListener("pageshow", (e) => {
    if (!e.persisted) return;
    busy = false;
    document.querySelectorAll(".pick-fx").forEach((n) => n.remove());
    books.forEach((b) => { b.style.visibility = ""; });
  });
})();
</script>
"""


# Closing a book: the back arrow fades the page into the dark, where the
# open book waits; its cover swings shut, it turns its spine to you, and the
# shelf takes over (see land() in _PICK_JS). The article carries the book's
# colourway and spine size in art pixels so the book is the same one.
_CLOSE_JS = """<script>
(() => {
  const B3 = window.StoneBook;
  const link = document.querySelector(".back");
  const page = document.querySelector(".page");
  if (!link || !page) return;
  let busy = false;
  link.addEventListener("click", (e) => {
    if (B3.plain(e)) return;
    e.preventDefault();
    if (busy) return;
    busy = true;
    sessionStorage.setItem("stone-zone:return", location.pathname);
    if (B3.still()) { location.href = link.href; return; }
    B3.prefetch(link.href);
    if (page.dataset.book === "doc") {
      // Loose papers: just the light going down as you step away.
      B3.veil().animate([{ opacity: 0 }, { opacity: 1 }],
        { duration: 420, easing: "steps(5)", fill: "forwards" })
        .finished.then(() => { location.href = link.href; });
      return;
    }
    const u = B3.unit();
    const T = page.dataset.w * u, H = page.dataset.h * u;
    const b = B3.make(page.dataset.book, T, H, (innerWidth - T) / 2, (innerHeight - H) / 2);
    const { C, s, pose, hinge } = b;
    B3.veil().animate([{ opacity: 0 }, { opacity: 1 }],
      { duration: 320, easing: "steps(4)", fill: "forwards" });
    b.el.style.visibility = "hidden";
    document.body.append(b.el);
    setTimeout(() => { b.el.style.visibility = ""; }, 320);
    b.cover.animate([{ transform: hinge(-176) }, { transform: hinge(0) }],
      { duration: 480, delay: 420, easing: "steps(6)", fill: "both" });
    b.el.animate([
      { transform: pose((C * s) / 2, 0, s, -90), easing: "steps(6)" },
      { transform: pose(0, 0, s, -90), offset: 0.42, easing: "steps(1)" },
      { transform: pose(0, 0, s, -90), offset: 0.55, easing: "steps(5)" },
      { transform: pose(0, 0, s, 0), offset: 0.9 },
      { transform: pose(0, 0, s, 0) },
    ], { duration: 1150, delay: 420, fill: "both" })
      .finished.then(() => { location.href = link.href; });
  });
  addEventListener("pageshow", (e) => {
    if (!e.persisted) return;
    busy = false;
    document.querySelectorAll(".pick-fx").forEach((n) => n.remove());
  });
})();
</script>
"""


# Picking up a document from the shelf: the sheaf lifts a little off the
# shelf, then the room goes dark and the papers are on the table. Without
# JavaScript, or with a modifier key held, it's just a link.
_DOC_JS = """<script>
(() => {
  const B3 = window.StoneBook;
  let busy = false;
  for (const doc of document.querySelectorAll(".doc")) {
    doc.addEventListener("click", (e) => {
      if (B3.plain(e)) return;
      e.preventDefault();
      if (busy) return;
      busy = true;
      sessionStorage.setItem("stone-zone:open", "doc");
      if (B3.still()) { location.href = doc.href; return; }
      B3.prefetch(doc.href);
      doc.classList.add("is-lifted");
      B3.veil().animate([{ opacity: 0 }, { opacity: 0.92 }],
        { duration: 500, delay: 150, easing: "steps(5)", fill: "forwards" });
      B3.veil("pick-curtain").animate([{ opacity: 0 }, { opacity: 1 }],
        { duration: 300, delay: 650, easing: "steps(4)", fill: "forwards" })
        .finished.then(() => { location.href = doc.href; });
    });
  }
  addEventListener("pageshow", (e) => {
    if (!e.persisted) return;
    busy = false;
    document.querySelectorAll(".pick-fx").forEach((n) => n.remove());
    document.querySelectorAll(".doc.is-lifted").forEach((d) => d.classList.remove("is-lifted"));
  });
})();
</script>
"""


# A label over whatever the pointer (or keyboard focus) is on: a book's
# title and date, or where a poster goes. It sits centred above the thing,
# snapped to the art-pixel grid, kept inside the picture, and drops below
# when there's no room above. Touch screens don't get it: a tap there opens
# the book straight away.
_TIP_JS = """<script>
(() => {
  const scene = document.querySelector(".scene");
  const tip = scene && scene.querySelector(".tip");
  if (!tip) return;
  const [title, sub] = tip.children;
  let on = null;
  function show(el) {
    on = el;
    title.textContent = el.dataset.tip;
    sub.textContent = el.dataset.sub || "";
    tip.hidden = false;
    const u = window.StoneBook ? StoneBook.unit() : 2;
    const snap = (v) => Math.round(v / u) * u;
    const s = scene.getBoundingClientRect(), z = s.width / scene.offsetWidth;
    const r0 = el.getBoundingClientRect();
    const r = { left: (r0.left - s.left) / z, top: (r0.top - s.top) / z,
                width: r0.width / z, height: r0.height / z };
    r.bottom = r.top + r.height;
    const w = tip.offsetWidth, h = tip.offsetHeight;
    let x = r.left + r.width / 2 - w / 2;
    let y = r.top - h - 3 * u;
    if (y < Math.max(0, -s.top / z)) y = r.bottom + 3 * u;
    x = Math.max(4 * u, Math.min(scene.offsetWidth - w - 4 * u, x));
    tip.style.transform = `translate(${snap(x)}px, ${snap(y)}px)`;
  }
  function hide(el) {
    if (el && el !== on) return;
    on = null;
    tip.hidden = true;
  }
  for (const el of scene.querySelectorAll("[data-tip]")) {
    el.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") show(el); });
    el.addEventListener("pointerleave", () => hide(el));
    el.addEventListener("focus", () => show(el));
    el.addEventListener("blur", () => hide(el));
    el.addEventListener("click", () => hide());
  }
  addEventListener("pageshow", () => hide());
})();
</script>
"""


# The quote of the day, for the note pinned to the cork board: a random one
# on success or wisdom from API Ninjas (https://api-ninjas.com/api/quotes),
# drawn once a day. It's fetched here, at build
# time, so the API key never reaches the browser: set API_NINJAS_KEY in the
# environment (a repository secret in the deploy workflow, which also
# rebuilds the site every morning so the quote changes daily). Without a
# key, or if the API doesn't answer, the note keeps a quote of its own.
QUOTE_URL = "https://api.api-ninjas.com/v2/randomquotes?categories=success,wisdom"
QUOTE_FALLBACK = {"quote": "Not all those who wander are lost.", "author": "J. R. R. Tolkien"}
QUOTE_CACHE = ROOT / ".cache" / "quote.json"


def quote_of_the_day() -> dict:
    import json
    import os
    import urllib.request

    today = datetime.date.today().isoformat()
    try:
        cached = json.loads(QUOTE_CACHE.read_text())
        if cached.get("day") == today:
            return cached
    except (OSError, ValueError):
        pass
    key = os.environ.get("API_NINJAS_KEY", "").strip()
    if not key:
        return QUOTE_FALLBACK
    try:
        req = urllib.request.Request(QUOTE_URL, headers={"X-Api-Key": key, "User-Agent": "static-site-build"})
        with urllib.request.urlopen(req, timeout=8) as r:
            got = json.load(r)
        got = got[0] if isinstance(got, list) else got
        q = {"quote": str(got["quote"]).strip(), "author": str(got.get("author", "")).strip(), "day": today}
    except Exception as exc:  # any failure just means tomorrow's quote
        print(f"  quote of the day unavailable ({exc}); using the note's own")
        return QUOTE_FALLBACK
    QUOTE_CACHE.parent.mkdir(exist_ok=True)
    QUOTE_CACHE.write_text(json.dumps(q))
    return q


def _note(q: dict) -> str:
    """The note on the cork board, as a button, and the card it unfolds into
    with the day's quote. The full text is there for screen readers at once;
    the page types it out letter by letter for everyone else."""
    x, y, w, h = pixelroom.NOTE
    text, who = html_escape(q["quote"]), html_escape(q["author"])
    return (
        f'<button class="note" type="button" style="--x:{x};--y:{y};--w:{w};--h:{h}"'
        ' aria-label="Quote of the day" aria-expanded="false" aria-controls="quote"'
        '></button>'
        '<figure class="quote" id="quote" hidden>'
        f'<blockquote><span class="visually-hidden">{text}</span>'
        f'<span class="quote-typed" aria-hidden="true" data-text="{text}"></span></blockquote>'
        f'<figcaption>{"— " + who if who else ""}</figcaption></figure>'
    )


# The note unfolds into a card beside the board, a few rows at a time, and
# the quote is typed onto it. Pointed at, it opens, and it folds away when
# the pointer leaves; tapped or pressed, it toggles; Escape folds it away.
_QUOTE_JS = """<script>
(() => {
  const note = document.querySelector(".note");
  const card = document.getElementById("quote");
  if (!note || !card) return;
  const scene = note.closest(".scene");
  const typed = card.querySelector(".quote-typed");
  const text = typed.dataset.text;
  let timer = null, open = false;
  const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
  function place() {
    const u = window.StoneBook ? StoneBook.unit() : 2;
    const s = scene.getBoundingClientRect(), z = s.width / scene.offsetWidth;
    const r0 = note.getBoundingClientRect();
    const r = { left: (r0.left - s.left) / z, top: (r0.top - s.top) / z,
                width: r0.width / z, height: r0.height / z };
    const SW = scene.offsetWidth, SH = scene.offsetHeight;
    const w = card.offsetWidth, h = card.offsetHeight;
    let x = r.left + r.width + 4 * u, y = r.top - h / 2 + r.height / 2;
    if (x + w > SW - 4 * u) x = r.left - w - 4 * u;
    x = Math.max(4 * u, Math.min(SW - w - 4 * u, x));
    y = Math.max(4 * u, Math.min(SH - h - 4 * u, y));
    card.style.left = Math.round(x / u) * u + "px";
    card.style.top = Math.round(y / u) * u + "px";
  }
  function show() {
    if (open) return;
    open = true;
    note.setAttribute("aria-expanded", "true");
    card.hidden = false;
    typed.textContent = still() ? text : "";
    card.classList.remove("is-typed");
    place();
    card.classList.remove("unfold");
    void card.offsetWidth;
    card.classList.add("unfold");
    clearInterval(timer);
    if (still()) { card.classList.add("is-typed"); return; }
    let i = 0;
    setTimeout(() => {
      timer = setInterval(() => {
        i += 1;
        typed.textContent = text.slice(0, i);
        if (i >= text.length) { clearInterval(timer); card.classList.add("is-typed"); }
      }, 28);
    }, 380);
  }
  function hide() {
    if (!open) return;
    open = false;
    clearInterval(timer);
    note.setAttribute("aria-expanded", "false");
    card.hidden = true;
  }
  note.addEventListener("pointerenter", (e) => { if (e.pointerType === "mouse") show(); });
  note.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hide(); });
  note.addEventListener("click", (e) => {
    if (e.pointerType === "mouse") return;      // the pointer already opened it
    open ? hide() : show();
  });
  addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
  addEventListener("pointerdown", (e) => { if (open && e.target !== note) hide(); });
  addEventListener("resize", () => { if (open) place(); });
})();
</script>
"""


# Everything the fire lights flickers on one clock. CSS starts each element's
# animation when that element first renders (or when its animation list
# changes, as on a hover), so separate layers drift out of step: the cat's
# and the painting's patches of room would flicker on their own beat. This
# pins every fire-driven animation to the document's timeline at zero, now
# and whenever one (re)starts.
_SYNC_JS = """<script>
(() => {
  const fire = new Set(["flicker", "book-flicker", "burn"]);
  const pin = (root) => {
    for (const a of root.getAnimations ? root.getAnimations({ subtree: true }) : []) {
      if (fire.has(a.animationName) && a.startTime !== 0) a.startTime = 0;
    }
  };
  pin(document);
  addEventListener("animationstart", (e) => {
    if (fire.has(e.animationName)) pin(e.target);
  }, true);
})();
</script>
"""


# On a screen too small for the picture (a phone), the room can be pinched
# and dragged: it starts zoomed out so the whole circle of light fits, one
# finger moves around it, two fingers zoom (up to 4x), and it can't be lost
# off the screen. A drag is never mistaken for a tap on a book. The scene
# is moved with a transform; everything that measures it (the book picking,
# the label, the note) works from on-screen rectangles, so it all still fits.
_ZOOM_JS = """<script>
(() => {
  const stage = document.querySelector(".stage");
  const scene = stage && stage.querySelector(".scene");
  if (!scene) return;
  let on = false, k = 1, fit = 1, tx = 0, ty = 0;
  const pts = new Map();
  let start = null, moved = false;

  function clamp() {
    const W = scene.offsetWidth * k, H = scene.offsetHeight * k;
    const vw = stage.clientWidth, vh = stage.clientHeight;
    tx = W <= vw ? (vw - W) / 2 : Math.min(0, Math.max(vw - W, tx));
    ty = H <= vh ? (vh - H) / 2 : Math.min(0, Math.max(vh - H, ty));
  }
  function apply() {
    clamp();
    scene.style.transform = `translate(${tx}px, ${ty}px) scale(${k})`;
  }
  function setup() {
    stage.classList.remove("stage--zoom");
    scene.style.transform = "";
    const vw = innerWidth, vh = innerHeight;
    const w = scene.offsetWidth, h = scene.offsetHeight;
    on = w > vw || h > vh;
    if (!on) return;
    stage.classList.add("stage--zoom");
    fit = Math.min(vw / w, vh / h);
    k = fit;
    tx = (vw - w * k) / 2;
    ty = (vh - h * k) / 2;
    apply();
  }
  function zoomAt(nk, cx, cy) {
    nk = Math.max(fit, Math.min(fit * 4, nk));
    tx = cx - ((cx - tx) * nk) / k;
    ty = cy - ((cy - ty) * nk) / k;
    k = nk;
    apply();
  }
  const mid = () => {
    const [a, b] = [...pts.values()];
    return { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2, d: Math.hypot(a.x - b.x, a.y - b.y) };
  };

  stage.addEventListener("pointerdown", (e) => {
    if (!on || e.pointerType === "mouse") return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 1) { start = { x: e.clientX, y: e.clientY, tx, ty }; moved = false; }
    if (pts.size === 2) { start = { ...mid(), k, tx, ty }; moved = true; }
  });
  stage.addEventListener("pointermove", (e) => {
    if (!on || !pts.has(e.pointerId)) return;
    pts.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (pts.size === 1 && start) {
      const dx = e.clientX - start.x, dy = e.clientY - start.y;
      if (!moved && Math.hypot(dx, dy) < 8) return;
      moved = true;
      tx = start.tx + dx;
      ty = start.ty + dy;
      apply();
    } else if (pts.size === 2 && start) {
      // From where the pinch began: follow the fingers' midpoint, then
      // scale about it by how far apart they've moved.
      const m = mid();
      k = start.k;
      tx = start.tx + (m.x - start.x);
      ty = start.ty + (m.y - start.y);
      zoomAt(start.k * (m.d / Math.max(1, start.d)), m.x, m.y);
    }
  });
  const up = (e) => {
    pts.delete(e.pointerId);
    if (pts.size === 1) {
      const [p] = [...pts.values()];
      start = { x: p.x, y: p.y, tx, ty };
    } else if (pts.size === 0) start = null;
  };
  stage.addEventListener("pointerup", up);
  stage.addEventListener("pointercancel", up);
  // A drag or a pinch ends in a click on whatever was under the finger;
  // swallow it, so moving around the room never opens a book.
  stage.addEventListener("click", (e) => {
    if (moved) { e.preventDefault(); e.stopPropagation(); moved = false; }
  }, true);

  setup();
  addEventListener("resize", setup);
  addEventListener("orientationchange", setup);
  if (on && !sessionStorage.getItem("stone-zone:hint")) {
    sessionStorage.setItem("stone-zone:hint", "1");
    const hint = document.createElement("p");
    hint.className = "zoom-hint";
    hint.textContent = "pinch to zoom · drag to look around";
    stage.append(hint);
    setTimeout(() => hint.remove(), 4200);
  }
})();
</script>
"""


def render_library(posts: list) -> None:
    """The front page: a room in a circle of firelight, with every essay a
    book on its shelves."""
    pixelroom.write(OUT / "assets" / "room")
    books = "".join(_shelf_item(*b) for b in _shelve(posts))
    embers = "".join(f'<span class="ember ember--{c}" aria-hidden="true"></span>' for c in "abcd")
    fx, fy, fw, fh = pixelroom.FIRE_BOX
    sx, sy, sd = pixelroom.SPIDER
    body = (
        '<main class="stage">'
        # No words on the page: the name is for screen readers only.
        '<h1 class="visually-hidden">stone zone</h1>'
        f'<div class="scene" style="--W:{pixelroom.CW};--H:{pixelroom.CH};'
        f'--ox:{pixelroom.OX};--oy:{pixelroom.OY}">'
        '<img class="frame frame--a" src="/assets/room/room-a.png" alt=""'
        f' width="{pixelroom.CW}" height="{pixelroom.CH}">'
        '<img class="frame frame--b" src="/assets/room/room-b.png" alt=""'
        f' width="{pixelroom.CW}" height="{pixelroom.CH}">'
        f'{_place("flames", pixelroom.FIRE_BOX)}'
        f'<span class="embers" style="--x:{fx};--y:{fy};--w:{fw};--h:{fh}" aria-hidden="true">{embers}</span>'
        f'{_place("rain", pixelroom.WINDOW_GLASS)}'
        f'<span class="steam" style="--x:{pixelroom.STEAM[0]};--y:{pixelroom.STEAM[1]}" aria-hidden="true">'
        '<i></i><i></i><i></i></span>'
        f'{_stirrer("cat", pixelroom.CAT_BOX, len(pixelroom.CAT_POSES))}'
        f'{_stirrer("painting", pixelroom.PAINTING_BOX, len(pixelroom.PAINTING_TILTS))}'
        f'{_stirrer("sign", pixelroom.SIGN_BOX, len(pixelroom.SIGN_TILTS))}'
        f'<span class="spider" style="--x:{sx};--y:{sy};--drop:{sd}" aria-hidden="true"><i></i></span>'
        f'<nav class="books" aria-label="Essays">{books}</nav>'
        '<nav class="board" aria-label="Elsewhere">'
        f'{"".join(_poster(n, box) for n, box in pixelroom.POSTERS)}</nav>'
        f'{_note(quote_of_the_day())}'
        '<div class="tip" aria-hidden="true" hidden><b></b><small></small></div>'
        "</div>"
        "</main>\n"
        f"{_BOOK_JS}{_ZOOM_JS}{_PICK_JS}{_DOC_JS}{_TIP_JS}{_QUOTE_JS}{_SYNC_JS}"
    )
    emit("index.html", body, "stone zone", body_class="is-library")
    print(f"  {len(posts)} book(s) -> _site/index.html")


def build() -> None:
    posts = discover_posts()
    if not posts:
        raise RuntimeError("no essays found — add one at content/essays/<name>.md")

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copytree(CONTENT / "assets", OUT / "assets")

    # Every essay gets a permanent URL at /essays/<slug>.html, so links to it
    # keep working no matter what gets published later.
    for p in posts:
        render_essay(p)

    # The front page is the library itself — the shelves you pick a book from.
    render_library(posts)

    print(f"Built site into {OUT}")


if __name__ == "__main__":
    try:
        build()
    except RuntimeError as exc:
        # A bad essay (missing frontmatter, no date) is a normal authoring
        # mistake, not a crash — print it plainly instead of a traceback.
        sys.stderr.write(f"{exc}\n")
        sys.exit(1)
