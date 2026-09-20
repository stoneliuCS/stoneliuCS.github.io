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

ROOT = Path(__file__).resolve().parent
CONTENT = ROOT / "content"
ESSAYS = CONTENT / "essays"
OUT = ROOT / "_site"
CSS_FILE = CONTENT / "assets" / "css" / "styles.css"
CSS_HREF = "/assets/css/styles.css"

# Lora throughout: a serif with a large x-height and true italics, which suits
# both an old book and a long essay. The pixel face is gone entirely now that
# the wordmark it was reserved for no longer appears anywhere.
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
# Spine widths, sized so roughly five books fill a shelf inside the carcass
# (see --shelf-inner in the stylesheet). Varied so a row isn't uniform.
# A spine's title runs vertically, so the spine must be tall enough to hold it.
# Roughly one pixel-font character per 8px at the spine's font size.
_TITLE_PX = 8
_SPINE_PAD_PX = 56
# Spine heights. Large, because the shelf is meant to read as zoomed in.
# _SPINE_MAX_PX must match --book-zone less its clearance in the stylesheet.
_SPINE_MIN_PX = 300
_SPINE_MAX_PX = 400
# Width is a fraction of height, never chosen independently — that is what
# keeps a spine looking like a book rather than a crate. Real bindings run
# about 1:5 (a fat volume) to 1:8 (a slim one).
_RATIO_MIN = 5.0
_RATIO_STEP = 0.75
_RATIO_STEPS = 5


def _geometry(p: dict) -> tuple[int, int, int]:
    """A book's spine width, height and colourway, as (w, h, variant).

    Seeded from the slug rather than from shelf position, so an essay keeps the
    same spine forever — publishing a new one doesn't reshuffle the bookcase.
    """
    seed = int(hashlib.sha1(p["slug"].encode()).hexdigest()[:8], 16)
    # Tall enough for its own title, with variation above that floor so a shelf
    # isn't a row of identical blocks.
    height = max(_SPINE_MIN_PX + seed % 100, _SPINE_PAD_PX + _TITLE_PX * len(p["title"]))
    height = min(height, _SPINE_MAX_PX)
    # Thickness follows height at a per-book ratio, so tall books are also
    # broad and short ones stay slim — the proportions of a real shelf.
    ratio = _RATIO_MIN + (seed >> 8) % _RATIO_STEPS * _RATIO_STEP
    width = round(height / ratio)
    # Snap both to the 3px pixel grid the rest of the design system uses.
    return width - width % 3, height - height % 3, seed % _SPINES + 1


def _book(p: dict) -> str:
    """One book on a shelf: a vertical spine, titled, linking to the essay.

    The outer <a> is a full tier-height box and the inner .spine is the visible
    book standing at the bottom of it. Uniform outer heights mean every wrapped
    row is exactly one tier tall, which is what lets the stylesheet paint the
    shelf planks as a repeating background that always lines up."""
    width, height, variant = _geometry(p)
    return (
        f'<a class="book book--{variant}" href="{p["url"]}"'
        f' title="{html_escape(p["title"])} ({p["date_list"]})"'
        f' style="--book-h:{height}px;--book-w:{width}px">'
        f'<span class="spine">'
        f'<span class="book-title">{html_escape(p["title"])}</span>'
        "</span>"
        "</a>"
    )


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
    ' title="Back to the library">&#8592;</a>\n'
)


def render_essay(p: dict) -> None:
    """Render one essay as a single long page and write it to its permalink."""
    article = (
        '<article class="page paper">'
        f'<h1 class="title">{html_escape(p["title"])}</h1>'
        f'<p class="byline">{p["date_list"]}</p>'
        f'{_md.render(p["body"])}'
        "</article>\n"
    )
    # Nothing but the page and a way off it: no wordmark, no footer.
    emit(p["out"], _BACK + article, p["title"], body_class="is-essay")
    print(f"  {p['src']} -> _site/{p['out']}")


def render_library(posts: list) -> None:
    """The front page: one bookcase, every writing a book standing on it.

    Books are emitted as one flat run in publication order, oldest at the
    left. Which of them land on which tier is left entirely to the stylesheet,
    so the rows repack against the real window width instead of a width
    guessed at build time — which also means the newest essay is always the
    last book, and so the one that leans into the empty space beside it."""
    # Just the bookshelf: no title, no blurb, no header, no footer. The books
    # are the only thing on the page, so they have to carry it alone.
    body = (
        '<main class="library">'
        '<div class="bookcase">'
        f'<div class="shelf-books">{"".join(_book(p) for p in posts)}</div>'
        "</div>"
        "</main>\n"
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
