"""Core accessible Sphinx HTML theme powered by ``doxtr-theme-core``."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from sphinx.util import logging

from doxtr_theme_core import (
    DEFAULT_CORE_THEME_SPEC,
    DOXTR_SEMANTIC_PALETTE,
    DOXTR_SEMANTIC_PALETTE_DARK_DEFAULTS,
    add_config_value_if_missing,
    compute_dark_palette,
    deep_update,
    enforce_pygments_css_wcag,
    generate_css_font_faces,
    generate_css_tokens,
    get_active_theme,
    get_ai_style_guidance,
    get_default_icon_path,
    get_registered_fonts,
    register_renderer,
)
from doxtr_theme_core.fonts import collect_font_files

from .images import collect_html_image_opt_outs, process_html_theme_images

__version__ = "0.2.0"

logger = logging.getLogger(__name__)

THEME_DIR = Path(__file__).resolve().parent
HTML_BUILDERS = frozenset({"html", "dirhtml", "singlehtml", "readthedocs"})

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


def _resolve_html_palettes(
    config: Any,
) -> tuple[Any, dict[str, str], dict[str, str], float, bool]:
    """Resolve light/dark semantic palettes and WCAG thresholds from Sphinx config."""
    spec = get_active_theme(config) or DEFAULT_CORE_THEME_SPEC
    raw_palette = dict(getattr(config, "doxtr_semantic_palette", {}) or {})
    raw_dark = raw_palette.pop("dark", {}) if isinstance(raw_palette.get("dark"), dict) else {}

    light_base = spec.light.to_semantic_dict() if spec.light else dict(DOXTR_SEMANTIC_PALETTE)
    light_palette = deep_update(light_base, raw_palette)

    dark_base = (
        spec.dark.to_semantic_dict()
        if spec.dark is not None
        else dict(DOXTR_SEMANTIC_PALETTE_DARK_DEFAULTS)
    )
    extra_dark = dict(getattr(config, "doxtr_dark_semantic_palette", {}) or {})
    strategy = getattr(config, "doxtr_dark_mode_strategy", spec.dark_strategy) or "auto"
    dark_palette = compute_dark_palette(
        light_palette,
        deep_update(dark_base, deep_update(raw_dark, extra_dark)),
        strategy=strategy,
    )
    wcag_level = float(getattr(config, "doxtr_wcag_level", None) or 4.5)
    wcag_debug = bool(getattr(config, "doxtr_wcag_color_debug", False))
    return spec, light_palette, dark_palette, wcag_level, wcag_debug


def build_runtime_tokens_css(config: Any) -> str:
    """Compile CSS tokens + ``@font-face`` rules for the active brand & config."""
    spec, light_palette, dark_palette, wcag_level, wcag_debug = _resolve_html_palettes(config)

    registered = get_registered_fonts()
    font_faces = generate_css_font_faces(registered, url_prefix="fonts/") if registered else ""

    fonts = spec.fonts
    return generate_css_tokens(
        light_palette,
        dark_palette,
        css_body_stack=fonts.css_body_stack,
        css_heading_stack=fonts.css_heading_stack,
        css_mono_stack=fonts.css_mono_stack,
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

    css_text = build_runtime_tokens_css(app.config)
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

    font_files = collect_font_files(get_registered_fonts())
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
    doxtr_branding = dict(getattr(config, "doxtr_branding", None) or {})

    root_doc = str(getattr(config, "root_doc", None) or getattr(config, "master_doc", None) or "index")
    env = getattr(app, "env", None)
    root_title_node = getattr(env, "titles", {}).get(root_doc) if env is not None else None
    root_doc_title = root_title_node.astext().strip() if root_title_node is not None else ""

    project_raw = str(getattr(config, "project", "") or "").strip()
    html_title_raw = str(getattr(config, "html_title", "") or "").strip()
    html_short_raw = str(getattr(config, "html_short_title", "") or "").strip()
    brand_display = (
        str(getattr(spec.branding, "display_name", "") or "").strip()
        if spec.name not in {"core", "aubergine"}
        else ""
    )

    if "html_title" in raw_cfg and html_title_raw:
        full_title = html_title_raw
    elif "project" in raw_cfg and project_raw:
        full_title = project_raw
    elif brand_display:
        full_title = brand_display
    else:
        full_title = (
            root_doc_title
            or project_raw
            or str(context.get("docstitle", "") or "").strip()
            or str(getattr(spec.branding, "display_name", "") or "").strip()
        )

    explicit_short_html_title = (
        html_short_raw
        if ("html_short_title" in raw_cfg or (html_short_raw and html_short_raw != html_title_raw))
        else ""
    )
    brand_short = (
        str(getattr(spec.branding, "short_name", "") or "").strip()
        if spec.name not in {"core", "aubergine"}
        else ""
    )
    candidates = [
        str(context.get("theme_short_name", "") or "").strip(),
        str(doxtr_branding.get("short_name", "") or "").strip(),
        explicit_short_html_title,
        str(context.get("theme_brand_name", "") or "").strip(),
        str(doxtr_branding.get("display_name", "") or "").strip(),
        brand_short,
        full_title,
    ]
    header_title = next((c for c in candidates if c), "")
    return header_title, (full_title or header_title)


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

    pathto = context.get("pathto")
    if callable(pathto):
        return str(pathto(f"_static/{dest_name}", 1))
    return f"_static/{dest_name}"


def _resolve_logo_and_favicon(
    app: Any,
    context: dict[str, Any],
    spec: Any,
    header_title: str,
) -> None:
    """Resolve header logo (light/dark) and default favicon with theme-core icon fallback."""
    config = app.config
    doxtr_branding = dict(getattr(config, "doxtr_branding", None) or {})
    theme_logo_light = context.get("theme_logo_light")
    theme_logo_dark = context.get("theme_logo_dark")
    theme_logo = context.get("theme_logo")
    brand_logo_light = doxtr_branding.get("logo_light")
    brand_logo_dark = doxtr_branding.get("logo_dark")
    brand_logo = doxtr_branding.get("logo")
    sphinx_logo = getattr(config, "html_logo", None)
    spec_logo_light = getattr(spec.branding, "logo_light", "")
    spec_logo_dark = getattr(spec.branding, "logo_dark", "")

    raw_light: Any = ""
    raw_dark: Any = ""
    disabled = False

    if _is_disabled_logo(theme_logo) or (not theme_logo and not theme_logo_light and _is_disabled_logo(brand_logo)):
        disabled = True
    elif theme_logo_light or theme_logo_dark or theme_logo:
        raw_light = theme_logo_light or theme_logo
        raw_dark = theme_logo_dark or ""
    elif brand_logo_light or brand_logo_dark or brand_logo:
        raw_light = brand_logo_light or brand_logo
        raw_dark = brand_logo_dark or ""
    elif sphinx_logo:
        raw_light = sphinx_logo
    elif spec_logo_light or spec_logo_dark:
        raw_light = spec_logo_light
        raw_dark = spec_logo_dark
    else:
        try:
            raw_light = str(get_default_icon_path(small=True))
        except FileNotFoundError:
            raw_light = ""

    if disabled:
        light_url = ""
        dark_url = ""
    else:
        light_ext, light_path = _resolve_local_asset(app, raw_light)
        dark_ext, dark_path = _resolve_local_asset(app, raw_dark)
        has_explicit_dark = bool(dark_ext or dark_path)
        light_url = _to_static_url(
            app, context, light_ext, light_path, auto_adapt=(not has_explicit_dark)
        )
        dark_url = _to_static_url(app, context, dark_ext, dark_path, auto_adapt=False)

    context["doxtr_logo_light_url"] = light_url
    context["doxtr_logo_dark_url"] = dark_url
    alt_override = str(context.get("theme_logo_alt", "") or "").strip()
    if alt_override:
        context["doxtr_logo_alt"] = alt_override
    elif header_title:
        context["doxtr_logo_alt"] = f"{header_title} logo"
    else:
        context["doxtr_logo_alt"] = str(context.get("logo_alt", "Documentation logo") or "Documentation logo")

    if not context.get("favicon_url") and not getattr(config, "html_favicon", None):
        fav_raw: Any = doxtr_branding.get("favicon") or getattr(spec.branding, "favicon", "")
        if not fav_raw:
            try:
                fav_raw = str(get_default_icon_path(small=True))
            except FileNotFoundError:
                fav_raw = ""
        fav_ext, fav_path = _resolve_local_asset(app, fav_raw)
        fav_url = _to_static_url(app, context, fav_ext, fav_path, auto_adapt=False)
        if fav_url:
            context["favicon_url"] = fav_url


def _on_doctree_resolved(app: Any, doctree: Any, docname: str) -> None:
    if _is_html_builder(app):
        collect_html_image_opt_outs(app, doctree)


def _on_builder_inited(app: Any) -> None:
    if not _is_html_builder(app):
        return
    app.add_css_file("doxtr-tokens.css", priority=150)
    app.add_css_file("doxtr-core.css", priority=175)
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
