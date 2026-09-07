#!/usr/bin/env python3
"""Build the static site.

The source .typ files are PLAIN Typst documents — they contain no web-specific
markup and compile to PDF on their own. Everything needed for the web is
resolved here: for each essay this generates a tiny wrapper that applies
typst/lib/web.typ (header, paper styling, math/diagram -> SVG, heading levels),
passes metadata via --input, compiles to HTML, stitches inline-math paragraphs
back together, and injects <title>/<link> into <head>.

Essays live flat in typst/essays/*.typ. Each gets a permanent URL at
/essays/<slug>.html, and the newest one is also served as the front page.
Adding an essay means adding a file — nothing here needs to change.
"""

import datetime
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TYPST = ROOT / "typst"
ESSAYS = TYPST / "essays"
OUT = ROOT / "_site"
CSS_FILE = TYPST / "assets" / "css" / "styles.css"
CSS_HREF = "/assets/css/styles.css"
# Per-process filename: serve.py rebuilds in its own process while you may also
# run `python3 build.py` by hand. A single shared wrapper let one build overwrite
# the other's intermediate file mid-compile, producing pages with the right
# metadata but another essay's body.
WRAPPER = TYPST / f"__build_wrapper_{os.getpid()}__.typ"

# One pixel font for the whole site — chrome and body prose alike.
FONTS_HREF = (
    "https://fonts.googleapis.com/css2"
    "?family=Pixelify+Sans:wght@400;500;600;700"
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
# Essays are auto-discovered from typst/essays/*.typ: each carries a
# `#metadata((...)) <post-meta>` block that build.py reads (via `typst query`)
# and expands into the full manifest entry written here for web.typ to read.
POST_MANIFEST = TYPST / "_posts.json"

# Typst HTML export splits a paragraph at every inline equation, emitting
# <p>text</p><svg/><p>text</p>. Stitch those back into one paragraph so inline
# math flows within the prose. Block equations live in <div class="math-block">
# (a <div>, never a bare <svg> right after </p>), so they're left untouched.
# Typst <=0.14 tagged these `<svg class="typst-frame">`; 0.15 dropped the class
# and emits a bare `<svg style="...">`, so match on the tag, not the class.
# Block equations are safe from this: they sit inside <div class="math-block">,
# and every pattern below requires a `</p>` immediately before the SVG.
_INLINE_FRAME = r"<svg\b[^>]*>.*?</svg>"
# A real block element (block equations are <div class="math-block">; also
# headings, lists, code, etc.). Used to tell "inline math ends a paragraph before
# a block" apart from "inline math has more prose after it".
_BLOCK_AHEAD = r"(?=\s*<(?:div|pre|ul|ol|h[1-6]|table|blockquote|figure|/(?:article|li|blockquote)))"
# inline math between two paragraph fragments -> rejoin into one paragraph.
_INLINE_MATH = re.compile(rf"</p>\s*({_INLINE_FRAME})\s*<p>", re.S)
# inline math that genuinely ENDS a paragraph (a block follows) -> keep it inside
# the preceding paragraph and re-close after it.
_INLINE_MATH_BEFORE_BLOCK = re.compile(rf"</p>\s*({_INLINE_FRAME}){_BLOCK_AHEAD}", re.S)
# inline math followed by more prose Typst failed to re-wrap -> drop the spurious
# </p> so the paragraph flows on through the equation.
_INLINE_MATH_TRAIL = re.compile(rf"</p>\s*({_INLINE_FRAME})", re.S)
# inline math orphaned at a paragraph START (preceded by a block, not </p>)
# -> fold it into the following paragraph.
_INLINE_MATH_LEAD = re.compile(rf"({_INLINE_FRAME})\s*<p>", re.S)
_SVG_HEIGHT = re.compile(r"height:\s*([\d.]+)em")

# Inline-math SVGs taller than 1em (fractions, integrals, etc.) need math-axis
# centering because their content straddles both sides of the axis.  Shorter
# SVGs (numbers, single letters) already sit on the baseline at the bottom of
# the SVG and need no shift.
_MATH_AXIS_EM = 0.22
_TALL_INLINE = 1.0


def _align_inline(svg: str) -> str:
    """Make a Typst inline-math SVG actually flow inside its paragraph.

    Typst emits inline equations with `display: block`, which forces a line
    break even once the paragraph is stitched back together — so that is
    rewritten first, for every inline SVG regardless of height."""
    svg = svg.replace("display: block", "display: inline-block", 1)
    m = _SVG_HEIGHT.search(svg)
    if not m:
        return svg
    h = float(m.group(1))
    if h <= _TALL_INLINE:
        return svg
    valign = round(_MATH_AXIS_EM - h / 2, 3)
    return svg.replace(
        'style="overflow: visible;',
        f'style="overflow: visible; vertical-align: {valign}em;',
        1,
    )


def stitch_inline_math(html: str) -> str:
    # 1) inline math mid-paragraph: merge the two fragments back together.
    html = _INLINE_MATH.sub(lambda m: " " + _align_inline(m.group(1)) + " ", html)
    # 2) inline math that ends a paragraph right before a block: keep it in the
    #    preceding paragraph and re-close after it.
    html = _INLINE_MATH_BEFORE_BLOCK.sub(lambda m: " " + _align_inline(m.group(1)) + "</p>", html)
    # 3) inline math with more prose after it (Typst dropped the wrapping <p>):
    #    drop the spurious </p> so the paragraph flows on through the equation.
    html = _INLINE_MATH_TRAIL.sub(lambda m: " " + _align_inline(m.group(1)), html)
    # 4) inline math orphaned at a paragraph start (after a block): into next <p>.
    html = _INLINE_MATH_LEAD.sub(lambda m: "<p>" + _align_inline(m.group(1)) + " ", html)
    return html


def inject_head(html: str, title: str, canonical: str = "") -> str:
    extra = (
        f"    <title>{title}</title>\n"
        f'    <link rel="preconnect" href="https://fonts.googleapis.com">\n'
        f'    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>\n'
        f'    <link rel="stylesheet" href="{FONTS_HREF}">\n'
        f'    <link rel="stylesheet" href="{css_href()}">\n'
        f"{ga_snippet()}"
    )
    # The newest essay is served at both "/" and its permanent path; a canonical
    # link marks the permanent one as authoritative so the two aren't read as
    # duplicate pages.
    if canonical:
        extra += f'    <link rel="canonical" href="{canonical}">\n'
    # Typst >=0.15 emits minified HTML (no indentation), so match the bare tag.
    if "</head>" not in html:
        raise RuntimeError("expected '</head>' in Typst HTML output")
    return html.replace("</head>", extra + "</head>", 1)


def compile_wrapper(wrapper_src: str, inputs: dict) -> str:
    WRAPPER.write_text(wrapper_src)
    try:
        cmd = [
            "typst", "compile", "--features", "html", "--format", "html",
            "--root", str(TYPST),
            "--input", "web=true",  # lets lib/web.typ pick its HTML branch (e.g. aside)
        ]
        for key, value in inputs.items():
            cmd += ["--input", f"{key}={value}"]
        cmd += [str(WRAPPER), "-"]
        return subprocess.run(
            cmd, check=True, capture_output=True, text=True
        ).stdout
    finally:
        WRAPPER.unlink(missing_ok=True)


def emit(out_rel: str, html: str, title: str, canonical: str = "") -> None:
    dest = OUT / out_rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(inject_head(stitch_inline_math(html), title, canonical))


def read_post_meta(src: Path) -> dict:
    """Pull the <post-meta> dictionary out of a post via `typst query`."""
    proc = subprocess.run(
        ["typst", "query", "--root", str(TYPST), str(src),
         "<post-meta>", "--field", "value", "--one"],
        capture_output=True, text=True,
    )
    if proc.returncode != 0:
        hint = ""
        if "found 0" in proc.stderr:
            hint = (
                "\n  -> add a metadata block at the top:\n"
                '     #metadata((title: \"...\", date: \"YYYY-MM-DD\")) <post-meta>'
                "\n     (section/topic come from the folder, not metadata)"
            )
        raise RuntimeError(f"{src.name}: could not read <post-meta>{hint}\n{proc.stderr.strip()}")
    return json.loads(proc.stdout)


def post_entry(src: Path, meta: dict) -> dict:
    """Expand an essay's metadata into a full manifest entry, deriving the
    mechanical fields (url, output path, both date formats) so they can't drift
    out of sync. Essays live flat in typst/essays/ — no sections, no
    categories, so the folder layout carries no meaning."""
    try:
        date = datetime.date.fromisoformat(meta["date"])
    except (KeyError, ValueError):
        raise RuntimeError(f"{src.name}: <post-meta> needs a date as YYYY-MM-DD")

    slug = meta.get("slug")
    if not slug:
        # Derive a URL-safe slug from the title: spaces -> hyphens, then drop any
        # character that isn't alnum/hyphen (e.g. "?", "(", ")", ",") so the
        # filename/URL can't break (a literal "?" would be read as a query string).
        slug = re.sub(r"[^a-z0-9-]", "", meta["title"].lower().replace(" ", "-"))
        slug = re.sub(r"-+", "-", slug).strip("-")
    out_rel = f"essays/{slug}.html"
    entry = {
        "src": src.relative_to(TYPST).as_posix(),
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
    """Build the essay manifest from typst/essays/*.typ, newest first. Flat
    glob (not rglob): essays don't nest, so a folder carries no meaning."""
    srcs = sorted(ESSAYS.glob("*.typ"))
    posts = [post_entry(src, read_post_meta(src)) for src in srcs]
    posts.sort(key=lambda p: p["_date"], reverse=True)
    POST_MANIFEST.write_text(json.dumps(posts, indent=2) + "\n")
    return posts


def render_essay(p: dict, out_rel: str, canonical: str = "") -> None:
    """Compile one essay through lib/web.typ and write it to `out_rel`."""
    html = compile_wrapper(
        f'#import "/lib/web.typ": web-essay\n'
        f"#show: web-essay\n"
        f'#include "/{p["src"]}"\n',
        {
            "title": p["title"],
            "date": p["date_list"],
            # `self` lets other-essays() exclude the essay you're already reading.
            "self": p["url"],
        },
    )
    emit(out_rel, html, p["title"], canonical)
    print(f"  {p['src']} -> _site/{out_rel}")


def build() -> None:
    posts = discover_posts()
    if not posts:
        raise RuntimeError("no essays found — add one at typst/essays/<name>.typ")

    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    shutil.copytree(TYPST / "assets", OUT / "assets")

    # Every essay gets a permanent URL at /essays/<slug>.html, so links to it
    # keep working no matter what gets published later.
    for p in posts:
        render_essay(p, p["out"])

    # The newest essay is ALSO the front page. It points its canonical link at
    # the permanent URL above, so the two copies aren't read as duplicates.
    newest = posts[0]
    render_essay(newest, "index.html", canonical=newest["url"])

    print(f"Built site into {OUT}")


if __name__ == "__main__":
    try:
        build()
    except subprocess.CalledProcessError as exc:
        sys.stderr.write(exc.stderr or "")
        sys.exit(exc.returncode)
