"""Tests for doxtr-html-theme-core (Sphinx HTML theme + modern web standards)."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from doxtr_theme_core import (
    BrandConfig,
    ColorPalette,
    FontSpec,
    ThemeSpec,
    get_brand_theme,
    get_contrast_ratio,
    register_brand_theme,
)


def _run_sphinx(srcdir: Path, outdir: Path) -> None:
    doctreedir = outdir.parent / "doctrees"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "sphinx",
            "-b",
            "html",
            "-d",
            str(doctreedir),
            str(srcdir),
            str(outdir),
        ],
        check=True,
        capture_output=True,
        text=True,
    )


def test_html_theme_core_build_and_tokens(tmp_path: Path) -> None:
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    (src / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Core Demo"
doxtr_semantic_palette = {
    "primary": "#123456",
    "secondary": "#0E7490",
}
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
Core Documentation
==================

Introductory copy with a link to `Sphinx <https://www.sphinx-doc.org/>`_.

.. toctree::
   :maxdepth: 2

   subpage

Section One
-----------

.. stylebox:: custom-card
   :title: Guarded Callout
   :tone: success

   Stylebox content renders inside **doxtr-core**.

.. code-block:: python

   def greet(name: str) -> str:
       return f"hello {name}"

+-------+-------+
| Col A | Col B |
+=======+=======+
| 1     | 2     |
+-------+-------+
""",
        encoding="utf-8",
    )
    (src / "subpage.rst").write_text(
        """
Subpage Title
=============

Second page body text.
""",
        encoding="utf-8",
    )

    _run_sphinx(src, out)

    index_html = (out / "index.html").read_text(encoding="utf-8")
    tokens_css = (out / "_static" / "doxtr-tokens.css").read_text(encoding="utf-8")
    core_css = (out / "_static" / "doxtr-core.css").read_text(encoding="utf-8")
    core_js = (out / "_static" / "doxtr-core.js").read_text(encoding="utf-8")

    # Inline FOUC script & meta color-scheme must appear in <head> BEFORE stylesheets
    meta_pos = index_html.find('id="doxtr-color-scheme-meta"')
    script_pos = index_html.find('window.localStorage.getItem(KEY)')
    css_pos = index_html.find("doxtr-core.css")
    assert 0 < meta_pos < script_pos < css_pos

    # Accessible landmarks & native dialog drawer (without redundant role/aria-modal)
    assert '<a class="doxtr-skip-link" href="#main-content">' in index_html
    assert '<main id="main-content"' in index_html
    drawer_match = re.search(r"<dialog\b[^>]*doxtr-mobile-drawer[^>]*>", index_html, re.DOTALL)
    assert drawer_match is not None
    drawer_tag = drawer_match.group(0)
    assert 'closedby="any"' in drawer_tag
    assert 'role="dialog"' not in drawer_tag
    assert "aria-modal" not in drawer_tag

    # Stylebox rendering
    assert "doxtr-stylebox" in index_html
    assert "doxtr-tone-success" in index_html
    assert "Guarded Callout" in index_html

    # Live palette tokens written from conf.py overrides
    assert "--dd-primary: #123456;" in tokens_css
    assert "light-dark(" in tokens_css
    assert 'html:has(> head > meta[name="color-scheme"][content="dark"])' in tokens_css
    assert "in oklch" not in tokens_css

    # Modern web CSS/JS compliance checks
    assert core_css.startswith("@layer reset, base, theme, components, utilities;")
    assert "color-mix(in oklab," in core_css
    assert "in oklch" not in core_css
    assert "overscroll-behavior: contain;" in core_css
    assert "scroll-target-group: auto;" in core_css
    assert "isComposing" in core_js and "229" in core_js
    assert "pygments_dark_css" in core_js and "pygments_dark_css" in index_html
    assert 'command", "--copy"' in core_js or "--copy" in core_js
    assert 'setAttribute("role", "status")' in core_js

    # WCAG AA contrast enforcement on CSS tokens & Pygments light/dark codeblocks
    assert "--dd-code-bg:" in tokens_css
    assert "--dd-code-fg:" in tokens_css
    pyg_light = (out / "_static" / "pygments.css").read_text(encoding="utf-8")
    assert "var(--dd-code-bg, var(--dd-surface))" in pyg_light
    for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", pyg_light):
        if sel.strip() == ".highlight":
            continue
        bg_m = re.search(r"background(?:-color)?:\s*(#[0-9A-Fa-f]{3,6})", body)
        bg = bg_m.group(1) if bg_m else "#F8FAFC"
        for fg in re.findall(r"(?<![-\w])color:\s*(#[0-9A-Fa-f]{3,6})", body):
            assert get_contrast_ratio(fg, bg) >= 4.5, f"{sel} {fg} on {bg}"

    pyg_dark_path = out / "_static" / "pygments_dark.css"
    if pyg_dark_path.is_file():
        pyg_dark = pyg_dark_path.read_text(encoding="utf-8")
        for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", pyg_dark):
            if sel.strip() == ".highlight":
                continue
            bg_m = re.search(r"background(?:-color)?:\s*(#[0-9A-Fa-f]{3,6})", body)
            bg = bg_m.group(1) if bg_m else "#2D2D2D"
            for fg in re.findall(r"(?<![-\w])color:\s*(#[0-9A-Fa-f]{3,6})", body):
                assert get_contrast_ratio(fg, bg) >= 4.5, f"{sel} {fg} on {bg}"


def test_custom_user_brand_flows_into_html_core_tokens(tmp_path: Path) -> None:
    # Verify a user brand defined cleanly via ThemeSpec flows into _static/doxtr-tokens.css
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    spec = ThemeSpec(
        name="acme-user",
        light=ColorPalette(primary="#654321", secondary="#224466", page="#FFFFFF"),
        dark=ColorPalette(primary="#FED9B7", secondary="#99CCFF", page="#121417"),
        fonts=FontSpec(css_body_stack="'Custom Sans', sans-serif"),
        branding=BrandConfig(name="acme-user", display_name="Acme User Brand"),
    )
    register_brand_theme(spec)
    assert get_brand_theme("acme-user") is not None

    (src / "conf.py").write_text(
        """
from doxtr_theme_core import BrandConfig, ColorPalette, FontSpec, ThemeSpec, register_brand_theme

extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
doxtr_theme_brand = "acme-user"

register_brand_theme(
    ThemeSpec(
        name="acme-user",
        light=ColorPalette(primary="#654321", secondary="#224466", page="#FFFFFF"),
        dark=ColorPalette(primary="#FED9B7", secondary="#99CCFF", page="#121417"),
        fonts=FontSpec(css_body_stack="'Custom Sans', sans-serif"),
        branding=BrandConfig(name="acme-user", display_name="Acme User Brand"),
    )
)
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text("Brand Test\n==========\n\nHello.\n", encoding="utf-8")

    _run_sphinx(src, out)

    html = (out / "index.html").read_text(encoding="utf-8")
    tokens_css = (out / "_static" / "doxtr-tokens.css").read_text(encoding="utf-8")
    assert "Acme User Brand" in html
    assert 'data-doxtr-brand="acme-user"' in html
    assert "--dd-primary: #654321;" in tokens_css
    assert "'Custom Sans', sans-serif" in tokens_css


def test_html_theme_light_dark_images_and_variants(tmp_path: Path) -> None:
    from PIL import Image
    from doxtr_html_theme_core.images import rewrite_html_files

    src = tmp_path / "src"
    out = tmp_path / "out"
    img_src = src / "img"
    img_src.mkdir(parents=True)

    # 1. Grayscale transparent line-art PNG -> auto -light & -dark
    line = Image.new("RGBA", (80, 80), (0, 0, 0, 0))
    for x in range(15, 65):
        for y in range(15, 65):
            line.putpixel((x, y), (12, 12, 12, 255))
    line.save(img_src / "lineart.png")

    # 2. Bright color diagram on white background -> auto -light & -dark
    diag = Image.new("RGB", (80, 80), (255, 255, 255))
    for x in range(20, 60):
        for y in range(20, 60):
            diag.putpixel((x, y), (30, 90, 210))
    diag.save(img_src / "diagram.png")

    # 3. Dark full-color artwork -> stays untouched (no distorted -dark variant)
    photo = Image.new("RGB", (80, 80), (40, 75, 115))
    photo.save(img_src / "photo.png")

    # 4. User-provided custom-dark.png and under_dark.png -> copied verbatim
    Image.new("RGB", (40, 40), (240, 240, 240)).save(img_src / "custom.png")
    Image.new("RGB", (40, 40), (10, 200, 10)).save(img_src / "custom-dark.png")
    Image.new("RGB", (40, 40), (240, 240, 240)).save(img_src / "under.png")
    Image.new("RGB", (40, 40), (20, 180, 30)).save(img_src / "under_dark.png")

    # 5. Explicitly paired -light / -dark images referenced via -light.png
    Image.new("RGB", (40, 40), (250, 250, 250)).save(img_src / "paired-light.png")
    Image.new("RGB", (40, 40), (25, 20, 35)).save(img_src / "paired-dark.png")

    # 6. Opt-out image with :class: no-auto-image-adapt
    Image.new("RGB", (40, 40), (255, 255, 255)).save(img_src / "skipme.png")

    # 7. Draw.io-style light-dark(...) SVG
    (img_src / "drawio.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" style="color-scheme: light dark;">'
        '<rect style="fill: light-dark(rgb(240, 240, 240), rgb(18, 24, 38));" />'
        "</svg>",
        encoding="utf-8",
    )

    # 8. Static D2-style SVG with mask + embedded data URI
    (img_src / "static.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg">'
        '<rect x="0" y="0" width="10" height="10" fill="#FFFFFF"/>'
        '<text fill="#000000">hi</text>'
        '<mask id="m"><rect width="10" height="10" fill="white"/></mask>'
        '<image xlink:href="data:image/png;base64,AAAAAA"/>'
        "</svg>",
        encoding="utf-8",
    )

    (src / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Images Demo"
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
Image Switching Demo
====================

.. image:: img/lineart.png

.. image:: img/diagram.png

.. image:: img/photo.png

.. image:: img/custom.png

.. image:: img/under.png

.. image:: img/paired-light.png

.. image:: img/skipme.png
   :class: no-auto-image-adapt

.. image:: img/drawio.svg

.. image:: img/static.svg
""",
        encoding="utf-8",
    )

    _run_sphinx(src, out)

    out_imgs = out / "_images"
    html = (out / "index.html").read_text(encoding="utf-8")

    # Lineart remapped from black ink to light text while keeping transparent border
    assert (out_imgs / "lineart-light.png").is_file()
    assert (out_imgs / "lineart-dark.png").is_file()
    with Image.open(out_imgs / "lineart-dark.png") as dark_line:
        assert dark_line.getpixel((0, 0))[3] == 0
        center_r, center_g, center_b, _ = dark_line.getpixel((40, 40))
        assert (center_r + center_g + center_b) / 3 > 150

    # Bright white diagram became dark background
    with Image.open(out_imgs / "diagram-dark.png") as dark_diag:
        bg_px = dark_diag.getpixel((2, 2))
        assert sum(bg_px[:3]) / (3 * 255) < 0.25

    # Full-color dark photo stayed untouched
    assert not (out_imgs / "photo-dark.png").exists()

    # User-provided dark variants kept verbatim
    with Image.open(out_imgs / "custom-dark.png") as c_dark:
        assert c_dark.getpixel((10, 10))[:3] == (10, 200, 10)
    with Image.open(out_imgs / "under-dark.png") as u_dark:
        assert u_dark.getpixel((10, 10))[:3] == (20, 180, 30)

    # Explicitly paired -light/-dark produced no double suffixes
    assert (out_imgs / "paired-dark.png").is_file()
    assert not (out_imgs / "paired-light-light.png").exists()
    assert not (out_imgs / "paired-light-dark.png").exists()

    # Opt-out skipped
    assert not (out_imgs / "skipme-dark.png").exists()
    assert re.search(r'<img[^>]*skipme\.png[^>]*>', html)
    assert "skipme-dark.png" not in html

    # Draw.io light-dark(...) SVG resolved cleanly for both modes
    drawio_light = (out_imgs / "drawio-light.svg").read_text(encoding="utf-8")
    drawio_dark = (out_imgs / "drawio-dark.svg").read_text(encoding="utf-8")
    assert "rgb(240, 240, 240)" in drawio_light and "light-dark(" not in drawio_light
    assert "rgb(18, 24, 38)" in drawio_dark and "light-dark(" not in drawio_dark

    # Static SVG inverted outer colors while preserving mask white & data URI
    static_dark = (out_imgs / "static-dark.svg").read_text(encoding="utf-8")
    assert 'fill="#242424"' in static_dark
    assert 'fill="#FFFFFF"' not in static_dark
    assert '<mask id="m"><rect width="10" height="10" fill="white"/></mask>' in static_dark
    assert "data:image/png;base64,AAAAAA" in static_dark

    # Built HTML contains data-doxtr-light-src / data-doxtr-dark-src & inline sync script
    for stem, ext in (("lineart", ".png"), ("custom", ".png"), ("paired", ".png"), ("drawio", ".svg")):
        assert f'data-doxtr-light-src="_images/{stem}-light{ext}"' in html
        assert f'data-doxtr-dark-src="_images/{stem}-dark{ext}"' in html
    assert "data-doxtr-dark-src" in html
    assert 'document.querySelectorAll("[data-doxtr-dark-src]")' in html

    # Verify idempotency across incremental rebuild
    (src / "index.rst").write_text(
        (src / "index.rst").read_text(encoding="utf-8") + "\nExtra line.\n",
        encoding="utf-8",
    )
    _run_sphinx(src, out)
    assert not (out_imgs / "paired-light-light.png").exists()
    assert 'data-doxtr-dark-src="_images/paired-dark.png"' in (out / "index.html").read_text(encoding="utf-8")

    # Verify <object> rewriting + runtime JS switching via Node vm
    sample_html = out / "object_test.html"
    sample_html.write_text(
        '<object type="image/svg+xml" data="_images/static.svg">fallback</object>',
        encoding="utf-8",
    )
    rewrite_html_files(out, {"static.svg": ("static-light.svg", "static-dark.svg")})
    obj_html = sample_html.read_text(encoding="utf-8")
    assert 'data="_images/static-light.svg"' in obj_html
    assert 'data-doxtr-dark-src="_images/static-dark.svg"' in obj_html

    core_js = (out / "_static" / "doxtr-core.js").resolve()
    node_check = """
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

function makeNode(tag, attrs) {
  const listeners = {};
  return {
    tagName: tag,
    attrs: { ...attrs },
    dataset: {},
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
  };
}

const img = makeNode("IMG", { src: "_images/lineart-light.png", "data-doxtr-light-src": "_images/lineart-light.png", "data-doxtr-dark-src": "_images/lineart-dark.png" });
const obj = makeNode("OBJECT", { data: "_images/static-light.svg", "data-doxtr-light-src": "_images/static-light.svg", "data-doxtr-dark-src": "_images/static-dark.svg" });
const anchor = makeNode("A", { href: "_images/lineart-light.png", "data-doxtr-light-href": "_images/lineart-light.png", "data-doxtr-dark-href": "_images/lineart-dark.png" });
const meta = makeNode("META", { content: "light dark" });

const doc = {
  documentElement: { dataset: {} },
  getElementById(id) { return id === "doxtr-color-scheme-meta" ? meta : null; },
  querySelector() { return null; },
  querySelectorAll(sel) {
    if (sel === "[data-doxtr-dark-src]") return [img, obj];
    if (sel === "[data-doxtr-dark-href]") return [anchor];
    return [];
  },
  addEventListener() {},
};

const win = {
  document: doc,
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
  HTMLDialogElement: function() {},
};
win.window = win;
vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), win);

win.DoxtrCore.applyColorScheme("dark", false);
assert.equal(img.getAttribute("src"), "_images/lineart-dark.png");
assert.equal(obj.getAttribute("data"), "_images/static-dark.svg");
assert.equal(anchor.getAttribute("href"), "_images/lineart-dark.png");

win.DoxtrCore.applyColorScheme("light", false);
assert.equal(img.getAttribute("src"), "_images/lineart-light.png");
assert.equal(obj.getAttribute("data"), "_images/static-light.svg");
assert.equal(anchor.getAttribute("href"), "_images/lineart-light.png");
"""
    subprocess.run(["node", "-e", node_check, str(core_js)], check=True)


def test_html_theme_core_sidebar_folding_and_full_width_persistence(tmp_path: Path) -> None:
    src = tmp_path / "src"
    out = tmp_path / "out"
    src.mkdir()

    (src / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Layout Demo"
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
Home Page
=========

Welcome.

.. toctree::
   :maxdepth: 2

   details
   plain
""",
        encoding="utf-8",
    )
    (src / "details.rst").write_text(
        """
Details Page
============

Section One
-----------

Body paragraph.

Section Two
-----------

More text.
""",
        encoding="utf-8",
    )
    (src / "plain.rst").write_text(
        """
Plain Page
==========

No subsections here so ``display_toc`` stays false unless page title only.
""",
        encoding="utf-8",
    )

    _run_sphinx(src, out)

    details_html = (out / "details.html").read_text(encoding="utf-8")
    search_html = (out / "search.html").read_text(encoding="utf-8")
    core_css = (out / "_static" / "doxtr-core.css").read_text(encoding="utf-8")
    core_js = (out / "_static" / "doxtr-core.js").resolve()

    # Pre-paint head script restores layout state BEFORE doxtr-core.css
    css_pos = details_html.find("doxtr-core.css")
    assert 0 < details_html.find("doxtr-full-width") < css_pos
    assert 0 < details_html.find("doxtr-sidebar-left-collapsed") < css_pos
    assert 0 < details_html.find("doxtr-sidebar-right-collapsed") < css_pos

    # Shell markers + toggles + inner sidebar fold buttons
    assert 'class="doxtr-shell" data-has-left="true" data-has-right="true"' in details_html
    assert 'id="doxtr-sidebar-left"' in details_html
    assert 'id="doxtr-sidebar-right"' in details_html
    assert "data-doxtr-width-toggle" in details_html
    assert "data-doxtr-toggle-left-sidebar" in details_html
    assert "data-doxtr-toggle-right-sidebar" in details_html
    assert "data-doxtr-sidebar-inner-fold" in details_html

    # Search page has no right TOC sidebar and omits right-sidebar toggle
    assert 'class="doxtr-shell" data-has-left="true" data-has-right="false"' in search_html
    assert "data-doxtr-toggle-left-sidebar" in search_html
    assert "data-doxtr-toggle-right-sidebar" not in search_html

    # CSS contains collapse & full-width grid rules without oklch
    assert "in oklch" not in core_css
    assert 'html[data-doxtr-left-collapsed="true"] .doxtr-sidebar-left' in core_css
    assert 'html[data-doxtr-right-collapsed="true"] .doxtr-sidebar-right' in core_css
    assert 'html[data-doxtr-full-width="true"] .doxtr-shell' in core_css

    # Extract exact head inline script & verify head restore + doxtr-core.js persistence in Node
    head_script_match = re.search(
        r'<meta name="color-scheme" id="doxtr-color-scheme-meta"[^>]*>\s*<script>(.*?)</script>',
        details_html,
        re.DOTALL,
    )
    assert head_script_match is not None
    head_script = head_script_match.group(1)

    node_layout_check = """
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

const headScript = process.argv[1];
const coreJs = fs.readFileSync(process.argv[2], "utf8");

function makeBtn(attrs = {}) {
  const listeners = {};
  return {
    attrs: { ...attrs },
    focused: false,
    setAttribute(k, v) { this.attrs[k] = String(v); },
    getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
    hasAttribute(k) { return k in this.attrs; },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    focus() { this.focused = true; },
    click() {
      for (const fn of listeners.click || []) fn({});
    },
  };
}

const storage = {
  "doxtr-full-width": "true",
  "doxtr-sidebar-left-collapsed": "true",
  "doxtr-sidebar-right-collapsed": "true",
};
const meta = makeBtn({ content: "light dark" });
const widthBtn = makeBtn({ "data-doxtr-width-toggle": "" });
const leftHeaderBtn = makeBtn({ "data-doxtr-toggle-left-sidebar": "" });
const leftInnerBtn = makeBtn({ "data-doxtr-toggle-left-sidebar": "", "data-doxtr-sidebar-inner-fold": "" });
const rightHeaderBtn = makeBtn({ "data-doxtr-toggle-right-sidebar": "" });
const rightInnerBtn = makeBtn({ "data-doxtr-toggle-right-sidebar": "", "data-doxtr-sidebar-inner-fold": "" });

const docListeners = {};
const eventsDispatched = [];

const doc = {
  documentElement: { dataset: {} },
  getElementById(id) { return id === "doxtr-color-scheme-meta" ? meta : null; },
  querySelector(sel) {
    if (sel === ".doxtr-header [data-doxtr-toggle-left-sidebar]") return leftHeaderBtn;
    if (sel === ".doxtr-header [data-doxtr-toggle-right-sidebar]") return rightHeaderBtn;
    return null;
  },
  querySelectorAll(sel) {
    if (sel === "[data-doxtr-width-toggle]") return [widthBtn];
    if (sel === "[data-doxtr-toggle-left-sidebar]") return [leftHeaderBtn, leftInnerBtn];
    if (sel === "[data-doxtr-toggle-right-sidebar]") return [rightHeaderBtn, rightInnerBtn];
    return [];
  },
  addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
};

function FakeEvent(type) { this.type = type; }

const win = {
  document: doc,
  Event: FakeEvent,
  dispatchEvent(ev) { eventsDispatched.push(ev.type); },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  localStorage: {
    getItem(k) { return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; },
    setItem(k, v) { storage[k] = String(v); },
    removeItem(k) { delete storage[k]; },
  },
  HTMLDialogElement: function() {},
};
win.window = win;

// 1. Run inline <head> script -> restores pre-paint dataset flags from localStorage
vm.runInNewContext(headScript, win);
assert.equal(doc.documentElement.dataset.doxtrFullWidth, "true");
assert.equal(doc.documentElement.dataset.doxtrLeftCollapsed, "true");
assert.equal(doc.documentElement.dataset.doxtrRightCollapsed, "true");

// 2. Load doxtr-core.js and trigger DOMContentLoaded -> syncs initial ARIA states
vm.runInNewContext(coreJs, win);
for (const fn of docListeners.DOMContentLoaded || []) fn();
assert.equal(widthBtn.getAttribute("aria-pressed"), "true");
assert.equal(leftHeaderBtn.getAttribute("aria-expanded"), "false");
assert.equal(rightHeaderBtn.getAttribute("aria-expanded"), "false");

// 3. Toggle full width off -> clears dataset + storage and fires doxtr:layoutchange
widthBtn.click();
assert.equal(doc.documentElement.dataset.doxtrFullWidth, undefined);
assert.equal(storage["doxtr-full-width"], undefined);
assert.equal(widthBtn.getAttribute("aria-pressed"), "false");
assert.ok(eventsDispatched.includes("doxtr:layoutchange"));

// Toggle back on -> persists
widthBtn.click();
assert.equal(doc.documentElement.dataset.doxtrFullWidth, "true");
assert.equal(storage["doxtr-full-width"], "true");
assert.equal(widthBtn.getAttribute("aria-pressed"), "true");

// 4. Expand left sidebar from header, then collapse via inner fold button -> focuses header toggle
leftHeaderBtn.click();
assert.equal(doc.documentElement.dataset.doxtrLeftCollapsed, undefined);
assert.equal(storage["doxtr-sidebar-left-collapsed"], undefined);
assert.equal(leftHeaderBtn.getAttribute("aria-expanded"), "true");

leftInnerBtn.click();
assert.equal(doc.documentElement.dataset.doxtrLeftCollapsed, "true");
assert.equal(storage["doxtr-sidebar-left-collapsed"], "true");
assert.equal(leftHeaderBtn.getAttribute("aria-expanded"), "false");
assert.equal(leftHeaderBtn.focused, true);

// 5. Same cycle for right sidebar
rightHeaderBtn.click();
assert.equal(doc.documentElement.dataset.doxtrRightCollapsed, undefined);
rightInnerBtn.click();
assert.equal(doc.documentElement.dataset.doxtrRightCollapsed, "true");
assert.equal(rightHeaderBtn.focused, true);
"""
    subprocess.run(["node", "-e", node_layout_check, head_script, str(core_js)], check=True)


def test_header_document_name_short_name_and_logo_options(tmp_path: Path) -> None:
    from PIL import Image

    # 1. Default: shows project document name + shared default core icon + default favicon
    src1 = tmp_path / "src1"
    out1 = tmp_path / "out1"
    src1.mkdir()
    (src1 / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Enterprise Architecture Guide"
""",
        encoding="utf-8",
    )
    (src1 / "index.rst").write_text("Welcome\n=======\n\nBody.\n", encoding="utf-8")
    _run_sphinx(src1, out1)

    html1 = (out1 / "index.html").read_text(encoding="utf-8")
    assert '<span class="doxtr-brand-name">Enterprise Architecture Guide</span>' in html1
    assert "Doxtr Core" not in html1
    assert (out1 / "_static" / "doxtr_icon_small.png").is_file()
    assert (out1 / "_static" / "doxtr_icon_small-light.png").is_file()
    assert (out1 / "_static" / "doxtr_icon_small-dark.png").is_file()
    assert 'src="_static/doxtr_icon_small-light.png"' in html1
    assert 'data-doxtr-light-src="_static/doxtr_icon_small-light.png"' in html1
    assert 'data-doxtr-dark-src="_static/doxtr_icon_small-dark.png"' in html1
    assert '<link rel="icon" href="_static/doxtr_icon_small.png"' in html1

    # 2. Configured short_name + custom single logo (auto dark variant)
    src2 = tmp_path / "src2"
    out2 = tmp_path / "out2"
    (src2 / "assets").mkdir(parents=True)
    logo_line = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    for x in range(10, 54):
        for y in range(10, 54):
            logo_line.putpixel((x, y), (15, 15, 15, 255))
    logo_line.save(src2 / "assets" / "custom-mark.png")
    (src2 / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Enterprise Architecture Guide"
html_theme_options = {
    "short_name": "EAG",
    "logo": "assets/custom-mark.png",
}
""",
        encoding="utf-8",
    )
    (src2 / "index.rst").write_text("Welcome\n=======\n\nBody.\n", encoding="utf-8")
    _run_sphinx(src2, out2)

    html2 = (out2 / "index.html").read_text(encoding="utf-8")
    assert '<span class="doxtr-brand-name">EAG</span>' in html2
    assert 'title="Enterprise Architecture Guide"' in html2
    assert (out2 / "_static" / "custom-mark-light.png").is_file()
    assert (out2 / "_static" / "custom-mark-dark.png").is_file()
    assert 'data-doxtr-dark-src="_static/custom-mark-dark.png"' in html2

    # 3. html_short_title + explicit paired logo_light / logo_dark
    src3 = tmp_path / "src3"
    out3 = tmp_path / "out3"
    (src3 / "logos").mkdir(parents=True)
    Image.new("RGB", (40, 40), (20, 20, 20)).save(src3 / "logos" / "day.png")
    Image.new("RGB", (40, 40), (240, 240, 240)).save(src3 / "logos" / "night.png")
    (src3 / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Very Long Product Title"
html_short_title = "ShortProd"
html_theme_options = {
    "logo_light": "logos/day.png",
    "logo_dark": "logos/night.png",
}
""",
        encoding="utf-8",
    )
    (src3 / "index.rst").write_text("Intro\n=====\n\nBody.\n", encoding="utf-8")
    _run_sphinx(src3, out3)

    html3 = (out3 / "index.html").read_text(encoding="utf-8")
    assert '<span class="doxtr-brand-name">ShortProd</span>' in html3
    assert 'title="Very Long Product Title"' in html3
    assert 'src="_static/day.png"' in html3
    assert 'data-doxtr-light-src="_static/day.png"' in html3
    assert 'data-doxtr-dark-src="_static/night.png"' in html3

    # 4. Disabling logo with logo = "none" removes the header logo <img>
    src4 = tmp_path / "src4"
    out4 = tmp_path / "out4"
    src4.mkdir()
    (src4 / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Text Only Header"
html_theme_options = {"logo": "none"}
""",
        encoding="utf-8",
    )
    (src4 / "index.rst").write_text("Intro\n=====\n\nBody.\n", encoding="utf-8")
    _run_sphinx(src4, out4)
    html4 = (out4 / "index.html").read_text(encoding="utf-8")
    assert '<span class="doxtr-brand-name">Text Only Header</span>' in html4
    assert 'class="doxtr-brand-logo"' not in html4


def test_epub_builder_skips_html_hooks() -> None:
    from types import SimpleNamespace
    from doxtr_html_theme_core import _inject_page_context, _is_html_builder, _on_builder_inited

    class _DummyApp:
        def __init__(self, name: str, fmt: str = "html") -> None:
            self.builder = SimpleNamespace(name=name, format=fmt)
            self.config = SimpleNamespace()
            self.css: list[str] = []
            self.js: list[str] = []

        def add_css_file(self, filename: str, **_kw: object) -> None:
            self.css.append(filename)

        def add_js_file(self, filename: str, **_kw: object) -> None:
            self.js.append(filename)

    for epub_name in ("epub", "epub3"):
        epub_app = _DummyApp(epub_name, "html")
        assert _is_html_builder(epub_app) is False
        _on_builder_inited(epub_app)
        assert epub_app.css == []
        assert epub_app.js == []
        ctx: dict[str, object] = {}
        _inject_page_context(epub_app, "index", "page.html", ctx, None)
        assert ctx == {}

    for html_name in ("html", "dirhtml", "singlehtml"):
        assert _is_html_builder(_DummyApp(html_name, "html")) is True


def test_autoload_via_html_theme_and_foreign_theme_guard(tmp_path: Path) -> None:
    import importlib.util

    # 1) Zero-extension auto-loading via html_theme = "doxtr_core" and "doxtr_html_theme_core"
    for idx, theme_name in enumerate(("doxtr_core", "doxtr_html_theme_core")):
        src = tmp_path / f"auto_{idx}"
        out = tmp_path / f"out_auto_{idx}"
        src.mkdir()
        (src / "conf.py").write_text(
            f"""
project = "Auto Core"
extensions = []
html_theme = "{theme_name}"
doxtr_dark_mode = True
doxtr_semantic_palette = {{"primary": "#0F766E"}}
""",
            encoding="utf-8",
        )
        (src / "index.rst").write_text(
            """
Auto Core
=========

.. stylebox:: tip
   :title: Deferred Box

   Styled via html_theme without extensions.
""",
            encoding="utf-8",
        )
        _run_sphinx(src, out)
        html = (out / "index.html").read_text(encoding="utf-8")
        tokens = (out / "_static" / "doxtr-tokens.css").read_text(encoding="utf-8").lower()
        assert "doxtr-core.css" in html
        assert "doxtr-tokens.css" in html
        assert 'meta name="color-scheme" id="doxtr-color-scheme-meta" content="dark"' in html
        assert "doxtr-stylebox" in html
        assert "#0f766e" in tokens

    # 2) Mix-and-match: extension loaded alongside foreign html_theme emits zero doxtr CSS/JS
    foreign_theme = "pydata_sphinx_theme" if importlib.util.find_spec("pydata_sphinx_theme") else "basic"
    src_f = tmp_path / "foreign"
    out_f = tmp_path / "out_foreign"
    src_f.mkdir()
    (src_f / "conf.py").write_text(
        f"""
project = "Foreign HTML"
extensions = ["doxtr_html_theme_core"]
html_theme = "{foreign_theme}"
""",
        encoding="utf-8",
    )
    (src_f / "index.rst").write_text("Foreign\n=======\n\nBody.\n", encoding="utf-8")
    _run_sphinx(src_f, out_f)
    html_f = (out_f / "index.html").read_text(encoding="utf-8")
    assert "doxtr-core.css" not in html_f
    assert "doxtr-tokens.css" not in html_f
    assert "doxtr-core.js" not in html_f


def test_brand_icon_high_contrast_white_opt_out_resilience_and_runtime_sync(tmp_path: Path) -> None:
    from PIL import Image

    # 1. Default icon still gets pure white dark variant even when content image adaptation
    #    is disabled or wildcard-excluded.
    src1 = tmp_path / "src_brand"
    out1 = tmp_path / "out_brand"
    src1.mkdir()
    Image.new("RGBA", (24, 24), (255, 255, 255, 255)).save(src1 / "docimg.png")
    (src1 / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "Brand Icon Resilience"
doxtr_html_dark_images = False
doxtr_image_exclude_patterns = ["*.png"]
""",
        encoding="utf-8",
    )
    (src1 / "index.rst").write_text(
        """
Welcome
=======

.. image:: docimg.png
""",
        encoding="utf-8",
    )
    _run_sphinx(src1, out1)

    dark_icon_path = out1 / "_static" / "doxtr_icon_small-dark.png"
    assert dark_icon_path.is_file()
    assert not (out1 / "_images" / "docimg-dark.png").exists()

    with Image.open(dark_icon_path) as dark_icon:
        rgba = dark_icon.convert("RGBA")
        pixels = list(rgba.get_flattened_data()) if hasattr(rgba, "get_flattened_data") else list(rgba.getdata())
        transparent = [px for px in pixels if px[3] == 0]
        opaque = [px for px in pixels if px[3] >= 128]
        assert len(transparent) > len(pixels) * 0.5
        assert len(opaque) > 100
        assert all(px[:3] == (255, 255, 255) for px in opaque)

    html1 = (out1 / "index.html").read_text(encoding="utf-8")
    assert 'data-doxtr-light-src="_static/doxtr_icon_small-light.png"' in html1
    assert 'data-doxtr-dark-src="_static/doxtr_icon_small-dark.png"' in html1
    assert 'data-doxtr-auto-invert="true"' in html1
    assert '<link rel="icon" href="_static/doxtr_icon_small.png"' in html1
    assert '<link rel="icon" href="_static/doxtr_icon_small-dark.png" media="(prefers-color-scheme: dark)"' in html1

    # 2. Implicit-black SVG brand logo generates a crisp #FFFFFF dark variant
    src2 = tmp_path / "src_svg_logo"
    out2 = tmp_path / "out_svg_logo"
    src2.mkdir()
    (src2 / "brand.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        '<path d="M2 2h20v20H2z"/></svg>',
        encoding="utf-8",
    )
    (src2 / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core"]
html_theme = "doxtr_core"
project = "SVG Icon"
html_theme_options = {"logo": "brand.svg"}
""",
        encoding="utf-8",
    )
    (src2 / "index.rst").write_text("SVG Icon\n========\n\nBody.\n", encoding="utf-8")
    _run_sphinx(src2, out2)

    assert (out2 / "_static" / "brand-light.svg").is_file()
    svg_dark = (out2 / "_static" / "brand-dark.svg").read_text(encoding="utf-8")
    assert 'fill="#FFFFFF"' in svg_dark
    html2 = (out2 / "index.html").read_text(encoding="utf-8")
    assert 'data-doxtr-dark-src="_static/brand-dark.svg"' in html2

    # 3. Runtime sync script + doxtr-core.js handle meta[content="dark"], pageshow, storage, and onerror fallback
    m_sync = re.search(
        r"<script>\s*(\(\(\) => \{[^<]*?data-doxtr-dark-src[^<]*?\}\)\(\);)\s*</script>",
        html1,
    )
    assert m_sync is not None
    sync_script = m_sync.group(1)
    core_js = (out1 / "_static" / "doxtr-core.js").resolve()

    node_runtime = """
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

function makeNode(tag, attrs) {
  const listeners = {};
  return {
    tagName: tag,
    attrs: { ...attrs },
    dataset: {},
    listeners,
    getAttribute(k) { return Object.prototype.hasOwnProperty.call(this.attrs, k) ? this.attrs[k] : null; },
    setAttribute(k, v) { this.attrs[k] = String(v); },
    removeAttribute(k) { delete this.attrs[k]; },
    addEventListener(type, fn) { (listeners[type] = listeners[type] || []).push(fn); },
    emit(type, ev) { for (const fn of listeners[type] || []) fn(ev || {}); },
  };
}

const logo = makeNode("IMG", {
  class: "doxtr-brand-logo",
  src: "_static/doxtr_icon_small-light.png",
  "data-doxtr-light-src": "_static/doxtr_icon_small-light.png",
  "data-doxtr-dark-src": "_static/doxtr_icon_small-dark.png",
  "data-doxtr-auto-invert": "true",
});
const meta = makeNode("META", { content: "dark" });
const toggle = makeNode("BUTTON", {});
const storage = {};
const docListeners = {};
const winListeners = {};

const doc = {
  documentElement: { dataset: {} },
  getElementById(id) { return id === "doxtr-color-scheme-meta" ? meta : null; },
  querySelector(sel) {
    if (sel === "[data-doxtr-theme-toggle]") return toggle;
    if (sel === 'meta[name="color-scheme"]') return meta;
    return null;
  },
  querySelectorAll(sel) {
    if (sel === "[data-doxtr-dark-src]") return [logo];
    if (sel === '[data-doxtr-dark-src][data-doxtr-auto-invert="true"]') return [logo];
    return [];
  },
  addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
};

const win = {
  document: doc,
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  addEventListener(type, fn) { (winListeners[type] = winListeners[type] || []).push(fn); },
  localStorage: {
    getItem(k) { return Object.prototype.hasOwnProperty.call(storage, k) ? storage[k] : null; },
    setItem(k, v) { storage[k] = String(v); },
    removeItem(k) { delete storage[k]; },
  },
  HTMLDialogElement: function() {},
};
win.window = win;

// Inline footer sync reads <meta name="color-scheme" content="dark"> even without dataset.colorScheme
vm.runInNewContext(process.argv[1], win);
assert.equal(logo.getAttribute("src"), "_static/doxtr_icon_small-dark.png");
assert.equal(logo.getAttribute("data-doxtr-theme-synced"), "true");

// Boot doxtr-core.js
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf8"), win);
for (const fn of docListeners.DOMContentLoaded || []) fn();
assert.equal(logo.getAttribute("src"), "_static/doxtr_icon_small-dark.png");

// Cross-tab storage update -> light
for (const fn of winListeners.storage || []) fn({ key: "doxtr-color-scheme", newValue: "light" });
assert.equal(logo.getAttribute("src"), "_static/doxtr_icon_small-light.png");

// Back/forward cache restore (pageshow.persisted) reads localStorage -> dark
storage["doxtr-color-scheme"] = "dark";
for (const fn of winListeners.pageshow || []) fn({ persisted: true });
assert.equal(logo.getAttribute("src"), "_static/doxtr_icon_small-dark.png");

// If dark image fails to load, revert to light src & clear synced marker so CSS filter takes over
logo.emit("error", {});
assert.equal(logo.getAttribute("src"), "_static/doxtr_icon_small-light.png");
assert.equal(logo.getAttribute("data-doxtr-theme-synced"), null);
"""
    subprocess.run(["node", "-e", node_runtime, sync_script, str(core_js)], check=True)


def test_html_theme_core_sphinx_needs_tables_and_scroll_region_exclusion(tmp_path: Path) -> None:
    # 1. Non-needs site must not load doxtr-needs.css
    src_plain = tmp_path / "src_plain"
    out_plain = tmp_path / "out_plain"
    src_plain.mkdir()
    (src_plain / "conf.py").write_text(
        'extensions = ["doxtr_html_theme_core"]\nhtml_theme = "doxtr_core"\nproject = "Plain"\n',
        encoding="utf-8",
    )
    (src_plain / "index.rst").write_text("Plain\n=====\n\nHello.\n", encoding="utf-8")
    _run_sphinx(src_plain, out_plain)
    assert "doxtr-needs.css" not in (out_plain / "index.html").read_text(encoding="utf-8")

    # 2. Site with sphinx_needs: cards + interactive datatables + static table + status rows
    src = tmp_path / "src_needs"
    out = tmp_path / "out_needs"
    src.mkdir()
    (src / "conf.py").write_text(
        """
extensions = ["doxtr_html_theme_core", "sphinx_needs"]
html_theme = "doxtr_core"
project = "Needs Core"
""",
        encoding="utf-8",
    )
    (src / "index.rst").write_text(
        """
Needs Demo
==========

.. req:: First Requirement
   :id: REQ_001
   :status: open
   :tags: core

   Description referencing :need:`SPEC_001` and `Sphinx <https://www.sphinx-doc.org/>`_ and :np:`part one <P1>`.

.. spec:: First Spec
   :id: SPEC_001
   :status: implemented
   :links: REQ_001

   Implemented specification.

.. req:: Active Requirement
   :id: REQ_002
   :status: in_progress

   In-progress requirement.

.. req:: Info Requirement
   :id: REQ_003
   :status: blue

   Informational row.

.. req:: Muted Requirement
   :id: REQ_004
   :status: gray

   Muted gray row.

.. needtable:: Interactive Table
   :columns: id, title, status, outgoing
   :style: datatables
   :style_row: needs_[[copy('status')]]
   :show_parts:
   :show_filters:

.. needtable:: Static Table
   :columns: id, title, status
   :style: table
   :style_row: needs_[[copy('status')]]
   :show_filters:

Regular Table
-------------

+---+---+
| A | B |
+===+===+
| 1 | 2 |
+---+---+
""",
        encoding="utf-8",
    )
    _run_sphinx(src, out)

    idx_html = (out / "index.html").read_text(encoding="utf-8")
    needs_css_path = out / "_static" / "doxtr-needs.css"
    assert needs_css_path.is_file()
    needs_css = needs_css_path.read_text(encoding="utf-8")
    tokens_css = (out / "_static" / "doxtr-tokens.css").read_text(encoding="utf-8")
    core_js = (out / "_static" / "doxtr-core.js").resolve()

    assert "in oklch" not in needs_css
    assert "--sn-color-table-label: var(--dd-text);" in needs_css
    assert "--needstable-popover-bg: var(--dd-surface);" in needs_css
    assert "tr.needs_in_progress" in needs_css
    assert "doxtr-needs.css" in idx_html

    # CSS load order: sphinx-needs modern.css & needstable.css MUST come BEFORE doxtr-needs.css
    pos_doxtr_needs = idx_html.index("doxtr-needs.css")
    assert idx_html.index("modern.css") < pos_doxtr_needs
    if "needstable.css" in idx_html:
        assert idx_html.index("needstable.css") < pos_doxtr_needs

    # Render artifacts present
    assert "NEEDS_DATATABLES" in idx_html
    assert "NEEDS_TABLE" in idx_html
    assert "needs_open" in idx_html
    assert "needs_implemented" in idx_html
    assert "needs_in_progress" in idx_html

    # WCAG check on light and dark tokens powering needs controls and status rows
    root_m = re.search(r":root\s*\{(.*?)\}", tokens_css, re.DOTALL)
    dark_m = re.search(
        r"@media\s*\(prefers-color-scheme:\s*dark\)\s*\{\s*:root\s*\{(.*?)\}",
        tokens_css,
        re.DOTALL,
    )
    assert root_m is not None and dark_m is not None
    for mode, block in (("light", root_m.group(1)), ("dark", dark_m.group(1))):
        vmap = {
            k.strip(): v.strip()
            for k, v in re.findall(r"(--dd-[a-z0-9-]+)\s*:\s*([^;]+);", block)
        }
        assert get_contrast_ratio(vmap["--dd-text"], vmap["--dd-surface"]) >= 4.5, mode
        assert get_contrast_ratio(vmap["--dd-on-primary"], vmap["--dd-primary"]) >= 4.5, mode
        for tint_k in ("--dd-tint-success", "--dd-tint-danger", "--dd-tint-warning", "--dd-tint-info"):
            assert get_contrast_ratio(vmap["--dd-text"], vmap[tint_k]) >= 4.5, f"{mode} {tint_k}"
            assert get_contrast_ratio(vmap["--dd-link"], vmap[tint_k]) >= 4.5, f"{mode} {tint_k}"

    # Node DOM simulation: initScrollRegions must skip NEEDS_DATATABLES & need cards, wrap regular table
    node_scroll_check = """
const fs = require("node:fs");
const vm = require("node:vm");
const assert = require("node:assert/strict");

function makeEl(tag, classes) {
  const el = {
    tagName: tag,
    children: [],
    parentNode: null,
    attributes: {},
    className: (classes || []).join(" "),
    classList: {
      _set: new Set(classes || []),
      contains(c) { return this._set.has(c); },
      add(c) { this._set.add(c); },
    },
    setAttribute(k, v) { this.attributes[k] = String(v); },
    getAttribute(k) { return this.attributes[k] ?? null; },
    appendChild(child) {
      child.parentNode = this;
      this.children.push(child);
      return child;
    },
    insertBefore(newNode, refNode) {
      newNode.parentNode = this;
      const idx = this.children.indexOf(refNode);
      if (idx >= 0) this.children.splice(idx, 0, newNode);
      else this.children.push(newNode);
      return newNode;
    },
    closest(sel) {
      let cur = this;
      const tokens = sel.split(",").map((s) => s.trim().replace(/^\\./, ""));
      while (cur) {
        for (const t of tokens) {
          if (cur.classList && cur.classList.contains(t)) return cur;
        }
        cur = cur.parentNode;
      }
      return null;
    },
    addEventListener() {},
  };
  return el;
}

const article = makeEl("DIV", ["doxtr-article"]);
const dtTable = makeEl("TABLE", ["NEEDS_DATATABLES"]);
const cardTable = makeEl("TABLE", ["need"]);
const plainTable = makeEl("TABLE", ["docutils"]);
const nsWrap = makeEl("DIV", ["needstable"]);
const innerNsTable = makeEl("TABLE", ["docutils"]);
nsWrap.appendChild(innerNsTable);
article.appendChild(dtTable);
article.appendChild(cardTable);
article.appendChild(plainTable);
article.appendChild(nsWrap);

const docListeners = {};
const win = {
  document: {
    documentElement: { dataset: {} },
    getElementById: () => null,
    createElement: (tag) => makeEl(tag.toUpperCase(), []),
    querySelector: () => null,
    querySelectorAll(sel) {
      if (sel === ".doxtr-article table") return [dtTable, cardTable, plainTable, innerNsTable];
      return [];
    },
    addEventListener(type, fn) { (docListeners[type] = docListeners[type] || []).push(fn); },
  },
  matchMedia: () => ({ matches: false, addEventListener() {} }),
  addEventListener() {},
  localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  HTMLDialogElement: function() {},
};
win.window = win;

vm.runInNewContext(fs.readFileSync(process.argv[1], "utf8"), win);
for (const fn of docListeners.DOMContentLoaded || []) fn();

assert.equal(dtTable.parentNode, article);
assert.equal(cardTable.parentNode, article);
assert.equal(innerNsTable.parentNode, nsWrap);
assert.equal(plainTable.parentNode.className, "doxtr-scroll-region");
assert.equal(plainTable.parentNode.parentNode, article);
"""
    subprocess.run(["node", "-e", node_scroll_check, str(core_js)], check=True)
