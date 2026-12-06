"""Core accessible Sphinx HTML theme powered by ``doxtr-theme-core``."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sphinx.highlighting import PygmentsBridge
from sphinx.util import logging

from doxtr_theme_core import (
    DEFAULT_CORE_THEME_SPEC,
    add_config_value_if_missing,
    collect_font_files,
    collect_theme_fonts,
    deep_update,
    enforce_pygments_css_wcag,
    find_unbundled_css_fonts,
    generate_css_font_faces,
    generate_css_tokens,
    get_active_theme,
    get_ai_style_guidance,
    get_default_icon_path,
    has_explicit_brand_config,
    register_renderer,
    resolve_theme_palettes,
    validate_font_files,
)

from .images import (
    collect_html_image_opt_outs,
    ensure_brand_logo_variants,
    process_html_theme_images,
)

__version__ = "0.5.2"

logger = logging.getLogger(__name__)

THEME_DIR = Path(__file__).resolve().parent
HTML_BUILDERS = frozenset({"html", "dirhtml", "singlehtml", "readthedocs"})

# Theme options strictly owned by the end-user's conf.py / build tooling.
# Themes and ThemeSpec.html_options must never populate these with the theme's
# own name or a theme/layout description banner.
THEME_SPEC_FORBIDDEN_HTML_OPTIONS = frozenset(
    {
        "short_name",
        "brand_name",
        "announcement_banner",
    }
)

HTML_THEME_AUTHOR_GUIDANCE = """# Doxtr HTML Theme Core — Theme Authoring Guidance

- **Header Brand Title (`html_title` / `project`)**: The top-left header link and mobile drawer title must display the documentation project's title from `conf.py` (`html_title`, falling back to `project` or the root document heading, or user-configured `html_short_title` / `html_theme_options["short_name"]`). Never set `short_name` or `brand_name` in `ThemeSpec.html_options` or `theme.conf`, and never hardcode the theme's own name in `header.html` or `drawer.html` — always render `{{ (doxtr_header_title or theme_brand_name or shorttitle)|e }}`. Put default brand logos (`logo_light`, `logo_dark`, `favicon`) on `BrandConfig` rather than `ThemeSpec.html_options` so `conf.py`'s `html_logo` continues to win.
- **Announcement Banner (`announcement_banner`)**: Every Doxtr HTML theme must support the `announcement_banner` theme option and leave it empty (`""`) by default (for end-user `conf.py` notices or staging/review tooling such as `doxtr test`). Inherit `doxtr_core` (which declares `announcement_banner =`, renders `{% block announcement %}` with `<div class="doxtr-announcement" role="region" aria-label="Announcement"><div class="doxtr-announcement-inner">{{ theme_announcement_banner }}</div></div>`, and provides base `@layer theme` styling). Child themes overriding `{% block header %}` must call `{{ self.announcement() }}` (or render the same `.doxtr-announcement` markup) above the skip link, customize `.doxtr-announcement` in `@layer theme` using semantic WCAG-checked `--dd-*` tokens (`var(--dd-primary)` and `var(--dd-on-primary, var(--dd-bg))`), and verify both default empty rendering and explicit `-D html_theme_options.announcement_banner=...` overrides. Never pre-fill `announcement_banner` in `ThemeSpec.html_options` or `theme.conf` with a theme/layout self-description bar — users can already derive that by looking at the rendered page.
- **Bundled Web Fonts**: Never assume browsers have `doxtr/reactor` container fonts installed locally. Any theme defining custom (non-system) font families in `FontSpec.css_body_stack`, `css_heading_stack`, `css_mono_stack`, or `heading_fonts` MUST bundle `.ttf`/`.otf`/`.woff`/`.woff2` files in package data and declare them in `FontSpec.registered_families` / `fonts_dirs` so `doxtr_html_theme_core` copies them into `_static/fonts/` and emits `@font-face` rules inside `_static/doxtr-tokens.css`.
"""


def get_html_theme_author_guidance() -> str:
    """Return markdown authoring guidance for child HTML and brand themes."""
    return HTML_THEME_AUTHOR_GUIDANCE

# Register immediately so setup_brand_theme("core") finds the HTML renderer.
register_renderer("html", "core", "doxtr_html_theme_core", html_theme_name="doxtr_core")


def _is_html_builder(app: Any) -> bool:
    builder = getattr(app, "builder", None)
    if builder is None:
        return False
    name = str(getattr(builder, "name", "") or "").lower()
    if name.startswith("epub"):
        return False
    is_html = getattr(builder, "format", None) == "html" or name in HTML_BUILDERS
    if not is_html:
        return False
    theme = getattr(builder, "theme", None)
    if theme is not None and hasattr(theme, "get_theme_dirs"):
        dirs = {Path(str(d)).resolve() for d in theme.get_theme_dirs()}
        return THEME_DIR.resolve() in dirs
    return True


def _has_sphinx_needs(app: Any) -> bool:
    exts = set((getattr(app, "extensions", None) or {}).keys())
    cfg_exts = getattr(getattr(app, "config", None), "extensions", None) or ()
    exts.update(str(e) for e in cfg_exts)
    return bool({"sphinx_needs", "sphinxcontrib.needs"} & exts)


def _resolve_html_palettes(
    config: Any,
) -> tuple[Any, dict[str, str], dict[str, str], float, bool]:
    """Resolve WCAG-checked light/dark semantic palettes and threshold from Sphinx config."""
    spec, light_palette, dark_palette, wcag_level, wcag_debug, _ = resolve_theme_palettes(config)
    return spec, light_palette, dark_palette, wcag_level, wcag_debug


def build_runtime_tokens_css(config: Any, confdir: Any = None) -> str:
    """Compile CSS tokens + ``@font-face`` rules for the active brand & config."""
    spec, light_palette, dark_palette, wcag_level, wcag_debug = _resolve_html_palettes(config)

    registered = collect_theme_fonts(config, confdir=confdir, spec=spec)
    font_faces = generate_css_font_faces(registered, url_prefix="fonts/") if registered else ""

    fonts = spec.fonts
    return generate_css_tokens(
        light_palette,
        dark_palette,
        css_body_stack=fonts.css_body_stack,
        css_heading_stack=fonts.css_heading_stack,
        css_mono_stack=fonts.css_mono_stack,
        heading_fonts=getattr(fonts, "heading_fonts", None) or None,
        font_faces_css=font_faces,
        wcag_level=wcag_level,
        wcag_color_debug=wcag_debug,
    )


def _write_tokens_and_fonts(app: Any) -> None:
    if not _is_html_builder(app):
        return
    outdir = Path(app.outdir)
    static_dir = outdir / "_static"
    static_dir.mkdir(parents=True, exist_ok=True)
    confdir = getattr(app, "confdir", None)

    css_text = build_runtime_tokens_css(app.config, confdir=confdir)
    (static_dir / "doxtr-tokens.css").write_text(css_text, encoding="utf-8")

    _, light_palette, dark_palette, wcag_level, wcag_debug = _resolve_html_palettes(app.config)
    pyg_wcag = float(getattr(app.config, "doxtr_pygments_wcag_level", None) or wcag_level)
    light_code_bg = str(
        light_palette.get("code_bg") or light_palette.get("surface") or "#F8FAFC"
    )
    dark_code_bg = str(
        dark_palette.get("code_bg") or dark_palette.get("surface") or "#2D2D2D"
    )
    for fname, bg in (("pygments.css", light_code_bg), ("pygments_dark.css", dark_code_bg)):
        pyg_path = static_dir / fname
        if pyg_path.is_file():
            orig = pyg_path.read_text(encoding="utf-8", errors="ignore")
            rewritten = enforce_pygments_css_wcag(
                orig, bg, wcag_level=pyg_wcag, color_debug=wcag_debug
            )
            pyg_path.write_text(rewritten, encoding="utf-8")

    spec = get_active_theme(app.config) or DEFAULT_CORE_THEME_SPEC
    registered = collect_theme_fonts(app.config, confdir=confdir, spec=spec)
    validate_font_files(registered)
    for fam in find_unbundled_css_fonts(spec, registered):
        logger.warning(
            "[Doxtr HTML Core] Brand %r references custom CSS font %r without bundled "
            "font files (bundle TTF/WOFF2 files in fonts_dirs / registered_families so "
            "browsers can download them).",
            spec.name,
            fam,
        )

    font_files = collect_font_files(registered)
    if font_files:
        fonts_out = static_dir / "fonts"
        fonts_out.mkdir(parents=True, exist_ok=True)
        for src_str in font_files:
            src_path = Path(src_str)
            if src_path.is_file():
                shutil.copy2(src_path, fonts_out / src_path.name)

    logo_files: dict[str, Path] = getattr(app, "_doxtr_static_logo_files", None) or {}
    for dest_name, src_path in logo_files.items():
        if src_path and src_path.is_file():
            dst = static_dir / dest_name
            if not dst.is_file() or src_path.resolve() != dst.resolve():
                shutil.copy2(src_path, dst)

    _ensure_resolved_brand_logo(app, spec, context=None)


def _is_external_asset(raw: str) -> bool:
    low = raw.strip().lower()
    return low.startswith(("http://", "https://", "//", "data:"))


def _is_disabled_logo(raw: Any) -> bool:
    return isinstance(raw, str) and raw.strip().lower() in {"none", "off", "false"}


def _resolve_local_asset(app: Any, raw_value: Any) -> tuple[str | None, Path | None]:
    """Resolve an external URL or local image path against confdir/srcdir/html_static_path."""
    if not raw_value:
        return None, None
    raw = str(raw_value).strip()
    if not raw or _is_disabled_logo(raw):
        return None, None
    if _is_external_asset(raw):
        return raw, None

    p = Path(raw)
    if p.is_absolute() and p.is_file():
        return None, p

    confdir = Path(str(getattr(app, "confdir", "") or "."))
    srcdir = Path(str(getattr(app, "srcdir", "") or confdir))
    candidates: list[Path] = [confdir / raw, srcdir / raw]
    for sp in getattr(app.config, "html_static_path", None) or []:
        sp_path = Path(str(sp))
        base = sp_path if sp_path.is_absolute() else confdir / sp_path
        candidates.append(base / raw)
    for cand in candidates:
        if cand.is_file():
            return None, cand
    logger.warning("[Doxtr HTML Core] Configured logo/favicon asset not found: %r", raw)
    return None, None


def _resolve_header_titles(
    app: Any,
    context: dict[str, Any],
    spec: Any,
) -> tuple[str, str]:
    """Return ``(header_title, full_title)`` favoring project title & user short_name."""
    config = app.config
    raw_cfg = getattr(config, "_raw_config", None) or {}
    overrides = getattr(config, "_overrides", None) or {}
    doxtr_branding = dict(getattr(config, "doxtr_branding", None) or {})

    root_doc = str(getattr(config, "root_doc", None) or getattr(config, "master_doc", None) or "index")
    env = getattr(app, "env", None)
    root_title_node = getattr(env, "titles", {}).get(root_doc) if env is not None else None
    root_doc_title = root_title_node.astext().strip() if root_title_node is not None else ""

    project_raw = str(getattr(config, "project", "") or "").strip()
    html_title_raw = str(getattr(config, "html_title", "") or "").strip()
    html_short_raw = str(getattr(config, "html_short_title", "") or "").strip()
    brand_display = str(getattr(spec.branding, "display_name", "") or "").strip()
    brand_short = str(getattr(spec.branding, "short_name", "") or "").strip()
    explicit_brand = has_explicit_brand_config(config)

    has_html_title = "html_title" in raw_cfg or "html_title" in overrides
    has_project = "project" in raw_cfg or "project" in overrides
    has_short_title = "html_short_title" in raw_cfg or "html_short_title" in overrides

    if has_html_title and html_title_raw:
        full_title = html_title_raw
    elif has_project and project_raw:
        full_title = project_raw
    elif explicit_brand and brand_display:
        full_title = brand_display
    else:
        full_title = (
            root_doc_title
            or project_raw
            or str(context.get("docstitle", "") or "").strip()
            or brand_display
        )

    explicit_short_html_title = (
        html_short_raw
        if (has_short_title or (html_short_raw and html_short_raw != html_title_raw))
        else ""
    )
    user_set_title = (has_html_title and bool(html_title_raw)) or (
        has_project and bool(project_raw)
    )
    candidates = [
        str(context.get("theme_short_name", "") or "").strip(),
        str(doxtr_branding.get("short_name", "") or "").strip(),
        explicit_short_html_title,
        str(context.get("theme_brand_name", "") or "").strip(),
        str(doxtr_branding.get("display_name", "") or "").strip(),
        brand_short if (explicit_brand and not user_set_title) else "",
        full_title,
        brand_short,
    ]
    header_title = next((c for c in candidates if c), "")
    return header_title, (full_title or header_title)


def _record_static_logo_file(
    app: Any,
    src_path: Path | None,
    *,
    auto_adapt: bool = False,
) -> str:
    if src_path is None:
        return ""
    dest_name = src_path.name
    files_map = getattr(app, "_doxtr_static_logo_files", None)
    if files_map is None:
        files_map = {}
        app._doxtr_static_logo_files = files_map
    files_map[dest_name] = src_path
    if auto_adapt:
        adapt_map = getattr(app, "_doxtr_static_logo_auto_adapt", None)
        if adapt_map is None:
            adapt_map = {}
            app._doxtr_static_logo_auto_adapt = adapt_map
        adapt_map[dest_name] = src_path
    return dest_name


def _static_rel_url(context: dict[str, Any], ext_url: str | None, dest_name: str) -> str:
    if ext_url:
        return ext_url
    if not dest_name:
        return ""
    pathto = context.get("pathto")
    if callable(pathto):
        return str(pathto(f"_static/{dest_name}", 1))
    return f"_static/{dest_name}"


def _to_static_url(
    app: Any,
    context: dict[str, Any],
    ext_url: str | None,
    src_path: Path | None,
    *,
    auto_adapt: bool = False,
) -> str:
    if ext_url:
        return ext_url
    dest_name = _record_static_logo_file(app, src_path, auto_adapt=auto_adapt)
    return _static_rel_url(context, None, dest_name)


def _resolve_brand_logo_sources(
    app: Any,
    spec: Any,
    context: dict[str, Any] | None = None,
) -> tuple[bool, Any, Any, bool]:
    """Return ``(disabled, raw_light, raw_dark, is_default_icon)`` for the header logo."""
    config = app.config
    theme_opts = dict(getattr(config, "html_theme_options", None) or {})
    ctx = context or {}
    doxtr_branding = dict(getattr(config, "doxtr_branding", None) or {})

    theme_logo_light = ctx.get("theme_logo_light") or theme_opts.get("logo_light")
    theme_logo_dark = ctx.get("theme_logo_dark") or theme_opts.get("logo_dark")
    theme_logo = ctx.get("theme_logo") or theme_opts.get("logo")
    brand_logo_light = doxtr_branding.get("logo_light")
    brand_logo_dark = doxtr_branding.get("logo_dark")
    brand_logo = doxtr_branding.get("logo")
    sphinx_logo = getattr(config, "html_logo", None)
    spec_logo_light = getattr(spec.branding, "logo_light", "")
    spec_logo_dark = getattr(spec.branding, "logo_dark", "")

    if _is_disabled_logo(theme_logo) or (
        not theme_logo and not theme_logo_light and _is_disabled_logo(brand_logo)
    ):
        return True, "", "", False
    if theme_logo_light or theme_logo_dark or theme_logo:
        return False, (theme_logo_light or theme_logo), (theme_logo_dark or ""), False
    if brand_logo_light or brand_logo_dark or brand_logo:
        return False, (brand_logo_light or brand_logo), (brand_logo_dark or ""), False
    if sphinx_logo:
        return False, sphinx_logo, "", False
    if spec_logo_light or spec_logo_dark:
        return False, spec_logo_light, spec_logo_dark, False
    try:
        return False, str(get_default_icon_path(small=True)), "", True
    except FileNotFoundError:
        return False, "", "", False


def _ensure_resolved_brand_logo(
    app: Any,
    spec: Any,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve and materialize brand logo light/dark assets into ``_static``."""
    disabled, raw_light, raw_dark, is_default_icon = _resolve_brand_logo_sources(app, spec, context)
    outdir = getattr(app, "outdir", None)
    static_dir = Path(outdir) / "_static" if outdir else None
    cache_key = (disabled, str(raw_light or ""), str(raw_dark or ""))

    cache = getattr(app, "_doxtr_resolved_brand_logo_cache", None)
    if not isinstance(cache, dict):
        cache = {}
        app._doxtr_resolved_brand_logo_cache = cache
    cached = cache.get(cache_key)
    if cached is not None:
        dark_gen = str(cached.get("dark_generated_name") or "")
        light_dest = str(cached.get("light_dest") or "")
        if static_dir is None or (
            (not dark_gen or (static_dir / dark_gen).is_file())
            and (not light_dest or (static_dir / light_dest).is_file())
        ):
            return cached

    if disabled:
        result: dict[str, Any] = {
            "disabled": True,
            "light_ext": None,
            "light_dest": "",
            "dark_ext": None,
            "dark_dest": "",
            "auto_invert": False,
            "base_path": None,
            "dark_generated_name": "",
        }
        cache[cache_key] = result
        return result

    light_ext, light_path = _resolve_local_asset(app, raw_light)
    dark_ext, dark_path = _resolve_local_asset(app, raw_dark)
    has_explicit_dark = bool(dark_ext or dark_path)

    light_dest = _record_static_logo_file(app, light_path, auto_adapt=(not has_explicit_dark))
    dark_dest = _record_static_logo_file(app, dark_path, auto_adapt=False)
    auto_invert = False
    dark_generated_name = dark_dest if has_explicit_dark and dark_path is not None else ""

    if not has_explicit_dark and light_path is not None:
        if static_dir is not None:
            _, _, dark_palette, _, _ = _resolve_html_palettes(app.config)
            threshold = float(
                getattr(app.config, "doxtr_dark_image_brightness_threshold", 0.65) or 0.65
            )
            confdir = Path(str(getattr(app, "confdir", "") or "."))
            variants = ensure_brand_logo_variants(
                light_path,
                light_path.name,
                static_dir,
                [light_path.parent, confdir, static_dir],
                dark_palette,
                brightness_threshold=threshold,
            )
            if variants is not None:
                light_dest, dark_dest, is_lineart = variants
                dark_generated_name = dark_dest
                auto_invert = bool(is_lineart or is_default_icon)
            else:
                auto_invert = bool(is_default_icon)
        else:
            auto_invert = bool(is_default_icon)

    result = {
        "disabled": False,
        "light_ext": light_ext,
        "light_dest": light_dest,
        "dark_ext": dark_ext,
        "dark_dest": dark_dest,
        "auto_invert": auto_invert,
        "base_path": light_path,
        "dark_generated_name": dark_generated_name,
    }
    cache[cache_key] = result
    return result


def _resolve_logo_and_favicon(
    app: Any,
    context: dict[str, Any],
    spec: Any,
    header_title: str,
) -> None:
    """Resolve header logo (light/dark) and default favicon with theme-core icon fallback."""
    config = app.config
    doxtr_branding = dict(getattr(config, "doxtr_branding", None) or {})
    resolved = _ensure_resolved_brand_logo(app, spec, context)

    light_url = _static_rel_url(context, resolved.get("light_ext"), str(resolved.get("light_dest") or ""))
    dark_url = _static_rel_url(context, resolved.get("dark_ext"), str(resolved.get("dark_dest") or ""))

    context["doxtr_logo_light_url"] = light_url
    context["doxtr_logo_dark_url"] = dark_url
    context["doxtr_logo_auto_invert"] = bool(resolved.get("auto_invert"))
    alt_override = str(context.get("theme_logo_alt", "") or "").strip()
    if alt_override:
        context["doxtr_logo_alt"] = alt_override
    elif header_title:
        context["doxtr_logo_alt"] = f"{header_title} logo"
    else:
        context["doxtr_logo_alt"] = str(context.get("logo_alt", "Documentation logo") or "Documentation logo")

    if not context.get("favicon_url") and not getattr(config, "html_favicon", None):
        fav_raw: Any = doxtr_branding.get("favicon") or getattr(spec.branding, "favicon", "")
        is_default_fav = False
        if not fav_raw:
            try:
                fav_raw = str(get_default_icon_path(small=True))
                is_default_fav = True
            except FileNotFoundError:
                fav_raw = ""
        fav_ext, fav_path = _resolve_local_asset(app, fav_raw)
        fav_url = _to_static_url(app, context, fav_ext, fav_path, auto_adapt=False)
        if fav_url:
            context["favicon_url"] = fav_url
        if fav_path is not None:
            dark_fav_name = ""
            base_path = resolved.get("base_path")
            if (
                base_path is not None
                and Path(base_path).resolve() == fav_path.resolve()
                and resolved.get("dark_generated_name")
            ):
                dark_fav_name = str(resolved["dark_generated_name"])
            elif is_default_fav and getattr(app, "outdir", None):
                _, _, dark_palette, _, _ = _resolve_html_palettes(app.config)
                threshold = float(
                    getattr(app.config, "doxtr_dark_image_brightness_threshold", 0.65) or 0.65
                )
                fav_pair = ensure_brand_logo_variants(
                    fav_path,
                    fav_path.name,
                    Path(app.outdir) / "_static",
                    [fav_path.parent, Path(str(getattr(app, "confdir", "") or "."))],
                    dark_palette,
                    brightness_threshold=threshold,
                )
                if fav_pair is not None:
                    dark_fav_name = fav_pair[1]
            if dark_fav_name:
                context["doxtr_favicon_dark_url"] = _static_rel_url(context, None, dark_fav_name)


def _on_doctree_resolved(app: Any, doctree: Any, docname: str) -> None:
    if _is_html_builder(app):
        collect_html_image_opt_outs(app, doctree)


def _on_builder_inited(app: Any) -> None:
    if not _is_html_builder(app):
        return
    spec = get_active_theme(app.config) or DEFAULT_CORE_THEME_SPEC
    raw_cfg = getattr(app.config, "_raw_config", None) or {}
    overrides = getattr(app.config, "_overrides", None) or {}
    builder = app.builder
    theme = getattr(builder, "theme", None)
    existing_cfg_opts = dict(getattr(app.config, "html_theme_options", None) or {})
    existing_builder_opts = dict(getattr(builder, "theme_options", None) or {})

    brand_html_opts = dict(getattr(spec, "html_options", None) or {})
    if brand_html_opts:
        forbidden_spec = sorted(
            k
            for k, v in brand_html_opts.items()
            if k in THEME_SPEC_FORBIDDEN_HTML_OPTIONS and str(v or "").strip()
        )
        if forbidden_spec:
            logger.warning(
                "[Doxtr HTML Core] Ignoring %s in ThemeSpec.html_options for brand %r; "
                "header titles come from conf.py (html_title/project) and themes must never "
                "add announcement/theme-description bars.",
                ", ".join(forbidden_spec),
                spec.name,
            )
        supported = (
            set(theme.get_options({}).keys()) if theme is not None else set(brand_html_opts.keys())
        )
        filtered_opts = {
            k: v
            for k, v in brand_html_opts.items()
            if k in supported and k not in THEME_SPEC_FORBIDDEN_HTML_OPTIONS
        }
        if filtered_opts:
            app.config.html_theme_options = deep_update(dict(filtered_opts), existing_cfg_opts)
            builder.theme_options = deep_update(dict(filtered_opts), existing_builder_opts)

    if theme is not None:
        theme_defaults = theme.get_options({})
        for key in sorted(THEME_SPEC_FORBIDDEN_HTML_OPTIONS):
            if str(theme_defaults.get(key, "") or "").strip():
                logger.warning(
                    "[Doxtr HTML Core] Theme %r sets non-empty %r in theme.conf; "
                    "child themes must leave %r empty so conf.py (html_title/project) "
                    "and user announcements are never overridden.",
                    getattr(theme, "name", None) or getattr(app.config, "html_theme", "unknown"),
                    key,
                    key,
                )
                if key not in existing_cfg_opts and key not in existing_builder_opts:
                    if not isinstance(getattr(builder, "theme_options", None), dict):
                        builder.theme_options = dict(existing_builder_opts)
                    builder.theme_options[key] = ""

    if (
        getattr(spec, "pygments_style", None)
        and "pygments_style" not in raw_cfg
        and "pygments_style" not in overrides
    ):
        app.config.pygments_style = spec.pygments_style
        app.builder.highlighter = PygmentsBridge("html", spec.pygments_style)

    if (
        getattr(spec, "pygments_dark_style", None)
        and "pygments_dark_style" not in raw_cfg
        and "pygments_dark_style" not in overrides
    ):
        try:
            app.config.pygments_dark_style = spec.pygments_dark_style
        except Exception:
            pass
        app.builder.dark_highlighter = PygmentsBridge("html", spec.pygments_dark_style)

    app.add_css_file("doxtr-tokens.css", priority=150)
    app.add_css_file("doxtr-core.css", priority=175)
    if _has_sphinx_needs(app):
        app.add_css_file("doxtr-needs.css", priority=850)
    app.add_js_file("doxtr-core.js", priority=600)


def _on_build_finished(app: Any, exception: Exception | None) -> None:
    if exception is not None:
        return
    try:
        _write_tokens_and_fonts(app)
    except Exception as exc:  # pragma: no cover - defensive build guard
        logger.warning("[Doxtr HTML Core] Failed writing runtime tokens: %s", exc)
    if _is_html_builder(app):
        try:
            _, _, dark_palette, _, _ = _resolve_html_palettes(app.config)
            process_html_theme_images(app, dark_palette)
        except Exception as exc:  # pragma: no cover - defensive build guard
            logger.warning("[Doxtr HTML Core] Failed processing theme images: %s", exc)


def _inject_page_context(
    app: Any,
    pagename: str,
    templatename: str,
    context: dict[str, Any],
    doctree: Any,
) -> None:
    if not _is_html_builder(app):
        return
    spec = get_active_theme(app.config) or DEFAULT_CORE_THEME_SPEC
    scheme = str(getattr(app.config, "doxtr_color_scheme", "auto") or "auto").lower()
    if scheme not in {"auto", "light", "dark"}:
        scheme = "auto"

    context["doxtr_color_scheme"] = scheme
    context["doxtr_active_brand"] = spec.name
    context["doxtr_brand"] = spec.branding
    context["doxtr_guidance"] = get_ai_style_guidance(spec.name)

    header_title, full_title = _resolve_header_titles(app, context, spec)
    context["doxtr_header_title"] = header_title
    context["doxtr_full_title"] = full_title
    context["theme_brand_name"] = header_title

    _resolve_logo_and_favicon(app, context, spec, header_title)

    if not context.get("theme_tagline") and spec.branding.tagline:
        context["theme_tagline"] = spec.branding.tagline
    if not context.get("theme_repo_url") and spec.branding.repository_url:
        context["theme_repo_url"] = spec.branding.repository_url


def setup(app: Any) -> dict[str, Any]:
    """Sphinx extension entry point for ``doxtr_html_theme_core``."""
    app.setup_extension("doxtr_theme_core")
    add_config_value_if_missing(app, "doxtr_html_dark_images", True, "env")
    add_config_value_if_missing(app, "doxtr_dark_image_brightness_threshold", 0.65, "env")
    app.add_html_theme("doxtr_core", str(THEME_DIR))
    app.add_html_theme("doxtr_html_theme_core", str(THEME_DIR))

    app.connect("builder-inited", _on_builder_inited)
    app.connect("doctree-resolved", _on_doctree_resolved)
    app.connect("html-page-context", _inject_page_context, priority=600)
    app.connect("build-finished", _on_build_finished)

    return {
        "version": __version__,
        "parallel_read_safe": True,
        "parallel_write_safe": True,
    }
