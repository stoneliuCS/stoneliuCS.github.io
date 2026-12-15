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
OUT = ROOT / "_site"
CSS_FILE = CONTENT / "assets" / "css" / "styles.css"
CSS_HREF = "/assets/css/styles.css"

# Lora for the essays: a serif with a large x-height and true italics. The
# front page has no visible text at all, so it needs no other face.
FONTS_HREF = (
    "https://fonts.googleapis.com/css2"
    "?family=Lora:ital,wght@0,400;0,500;0,600;0,700;1,400;1,600"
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


def render_essay(p: dict) -> None:
    """Render one essay as a single long page and write it to its permalink."""
    w, h, variant = _geometry(p)
    article = (
        f'<article class="page paper" data-book="book--{variant}" data-w="{w}" data-h="{h}">'
        f'<h1 class="title">{html_escape(p["title"])}</h1>'
        f'<p class="byline">{p["date_list"]}</p>'
        f'{_md.render(p["body"])}'
        "</article>\n"
    )
    # Nothing but the page and a way off it: no wordmark, no footer.
    emit(p["out"], _OPEN_JS + _BACK + article + _BOOK_JS + _CLOSE_JS, p["title"],
         body_class="is-essay")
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
    sizes = [_geometry(p) for p in posts]
    room = sum(x1 - x0 for _, _, x0, x1 in pixelroom.SHELVES)
    need = sum(w for w, _, _ in sizes)
    if need > room:
        scale = room / need
        sizes = [(max(4, int(w * scale)), h, v) for w, h, v in sizes]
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
        f' title="{html_escape(label)}" aria-label="{html_escape(label)}"'
        f' style="--x:{x};--y:{y};--w:{w};--h:{h};--b:{b}"></a>'
    )


def _stirrer(name: str, box: tuple, frames: int) -> str:
    """A thing in the room that moves when pointed at (or tapped): a window
    onto its strip of frames, in both lights, stacked like the room's own
    two frames so it flickers in step with them."""
    x, y, w, h = box
    return (f'<span class="stir stir--{name}" style="--x:{x};--y:{y};--w:{w};--h:{h};--n:{frames}"'
            ' aria-hidden="true">'
            f'<i style="background-image:url(/assets/room/{name}-b.png)"></i>'
            f'<i class="lit" style="background-image:url(/assets/room/{name}-a.png)"></i></span>')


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
  for (const thing of document.querySelectorAll(".stir")) {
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


def render_library(posts: list) -> None:
    """The front page: a room in a circle of firelight, with every essay a
    book on its shelves."""
    pixelroom.write(OUT / "assets" / "room")
    books = "".join(_book(*b) for b in _shelve(posts))
    embers = "".join(f'<span class="ember ember--{c}" aria-hidden="true"></span>' for c in "abcd")
    fx, fy, fw, fh = pixelroom.FIRE_BOX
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
        f'{_stirrer("cat", pixelroom.CAT_BOX, len(pixelroom.CAT_POSES))}'
        f'{_stirrer("painting", pixelroom.PAINTING_BOX, len(pixelroom.PAINTING_TILTS))}'
        f'<nav class="books" aria-label="Essays">{books}</nav>'
        "</div>"
        "</main>\n"
        f"{_BOOK_JS}{_PICK_JS}"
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
