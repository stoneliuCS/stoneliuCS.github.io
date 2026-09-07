// Web rendering library — used ONLY by build.py's generated wrappers.
//
// Your essays stay PLAIN Typst: normal headings, prose, math, images, code —
// nothing web-specific. Everything HTML needs is resolved here and in build.py:
//   - headings keep their level (<hN>) and gain an id, so sections deep-link;
//   - math and images/figures become embedded SVG (HTML can't represent them);
//   - page chrome (header, title, date) is added here.
//
// Per-document metadata (title, date) is passed in by build.py via `--input`,
// so the documents themselves carry none of it.

#let _input(key, default: "") = sys.inputs.at(key, default: default)

// ---------------------------------------------------------------------------
// Content primitives
// ---------------------------------------------------------------------------

// Margin aside for commentary that shouldn't interrupt the main line of
// thought. On the web it floats into the right margin as
// <aside class="sidenote">; compiled to PDF on its own (no `web` input) it
// degrades to an inline boxed callout, so an essay still compiles standalone.
#let aside(body) = {
  if _input("web") == "true" {
    html.elem("aside", attrs: (class: "sidenote"), body)
  } else {
    block(
      width: 100%,
      inset: (x: 10pt, y: 8pt),
      stroke: (left: 2pt + rgb("#b0b9a8")),
      text(size: 0.88em, body),
    )
  }
}

// A labelled term and its definition.
#let definition(term, body) = {
  if _input("web") == "true" {
    html.elem("div", attrs: (class: "definition"), {
      html.elem("p", attrs: (class: "def-term"), term)
      html.elem("div", attrs: (class: "def-body"), body)
    })
  } else {
    block(
      width: 100%,
      inset: (x: 10pt, y: 8pt),
      fill: rgb("#f3f0e8"),
      stroke: (left: 2pt + rgb("#606c5a")),
      {
        text(weight: "bold", style: "italic")[#term]
        parbreak()
        text(size: 0.95em, body)
      },
    )
  }
}

// ---------------------------------------------------------------------------
// Heading anchors
// ---------------------------------------------------------------------------

// Plain text of a heading body, so it can be slugified into an anchor id.
#let _text-of(it) = {
  if type(it) == str { it } else if it.func() == text { it.text } else if it.has(
    "children",
  ) { it.children.map(_text-of).join("") } else if it.has("body") {
    _text-of(it.body)
  } else { "" }
}

// "The Chain Rule" -> "the-chain-rule" (matches the #fragment in a link).
#let _slug(it) = {
  let s = lower(_text-of(it))
  s = s.replace(regex("[^a-z0-9\s-]"), "").trim()
  s.replace(regex("[\s-]+"), "-").trim("-")
}

// ---------------------------------------------------------------------------
// Optional table of contents
// ---------------------------------------------------------------------------

// A table of contents built from the essay's own headings (level 2+), linking
// to each section's anchor. Opt-in: drop `#toc()` near the top of an essay if
// it's long enough to want one. Standalone PDF falls back to Typst's outline().
#let toc(title: "Contents") = {
  if _input("web") != "true" {
    return outline(title: title, depth: 3, indent: auto)
  }
  context {
    // Nest headings (any depth, h2 > h3 > h4 > ...) using a stack keyed by
    // heading level: a heading closes out every open node at its level or
    // deeper, then attaches to whatever's left open above it.
    let roots = ()
    let stack = ()
    let close-one(roots, stack) = {
      let popped = stack.pop()
      let node = (h: popped.h, children: popped.children)
      if stack.len() > 0 {
        let parent = stack.pop()
        parent.children.push(node)
        stack.push(parent)
      } else {
        roots.push(node)
      }
      (roots, stack)
    }
    for h in query(heading).filter(h => h.level >= 2) {
      while stack.len() > 0 and stack.last().level >= h.level {
        let r = close-one(roots, stack)
        roots = r.at(0)
        stack = r.at(1)
      }
      stack.push((level: h.level, h: h, children: ()))
    }
    while stack.len() > 0 {
      let r = close-one(roots, stack)
      roots = r.at(0)
      stack = r.at(1)
    }
    if roots.len() == 0 { return }
    let link-to(h) = html.elem("a", attrs: (href: "#" + _slug(h.body)), h.body)
    let render(items) = html.elem("ol", items.map(it => html.elem("li", {
      link-to(it.h)
      if it.children.len() > 0 { render(it.children) }
    })).join())
    html.elem("nav", attrs: (class: "toc-box"), {
      html.elem("p", attrs: (class: "toc-title"))[#title]
      render(roots)
    })
  }
}

// ---------------------------------------------------------------------------
// Page assembly
// ---------------------------------------------------------------------------

// Lay content out as an SVG, rendering any math/images/figures inside it
// NATIVELY rather than re-applying the web rules (which would nest html.frame
// calls and crash — e.g. math labels inside a diagram).
#let _framed(it) = html.elem("div", attrs: (class: "math-block"), html.frame({
  show math.equation: e => e
  show image: e => e
  show figure: e => e
  it
}))

// The site header: pixel-font identity mark. There's no multi-section nav —
// the essay IS the front page, so there is nowhere else to go.
#let _header() = html.elem("header", attrs: (class: "site-head"), {
  html.elem("a", attrs: (href: "/", class: "site-name"))[stone zone]
  // Decorative pixel treeline; purely CSS (see .treeline), hidden from a11y.
  html.elem("div", attrs: (class: "treeline", role: "presentation"))[]
})

// Wrap content in <article class="paper">, applying the show rules that
// translate plain-Typst layout into web output. The rules must be active where
// `doc` is realized, so the wrapping happens here.
#let _article(head, doc) = {
  show heading: it => html.elem(
    "h" + str(it.level),
    attrs: (id: _slug(it.body)),
    it.body,
  )
  show math.equation: it => if it.block { _framed(it) } else { html.frame(it) }
  // Anything visual HTML export can't represent (images, and drawn diagrams
  // from diagraph/fletcher/cetz/...) is embedded as SVG by wrapping it in
  // #figure(...). We deliberately do NOT hook `image` directly: diagrams build
  // their own internal images, and reframing those crashes the layout.
  show figure: _framed
  html.elem("article", attrs: (class: "paper"), {
    head
    doc
  })
}

// A list of the OTHER essays, rendered beneath the one you're reading. build.py
// passes the current essay's url as `self` so it can be excluded. Emits nothing
// when this is the only essay — so today, with one essay, there is zero extra
// chrome. Defined before web-essay because Typst closures capture their scope
// at definition time.
#let other-essays() = {
  let posts = json("/_posts.json").filter(p => p.url != _input("self"))
  if posts.len() == 0 { return }
  html.elem("nav", attrs: (class: "more-writing"), {
    html.elem("p", attrs: (class: "more-title"))[more writing]
    html.elem("ul", posts.map(p => html.elem("li", {
      html.elem("a", attrs: (href: p.url))[#p.title]
      html.elem("span", attrs: (class: "date"))[#p.date_list]
    })).join())
  })
}

// An essay: title + date above the body, other essays (if any) beneath it.
#let web-essay(doc) = {
  _header()
  _article(
    {
      html.elem("h1", attrs: (class: "title"))[#_input("title")]
      html.elem("p", attrs: (class: "byline"))[#_input("date")]
    },
    doc,
  )
  other-essays()
  html.elem("footer", attrs: (class: "site-foot"))[stone liu]
}
