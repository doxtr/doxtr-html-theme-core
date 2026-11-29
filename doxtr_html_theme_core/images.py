"""Light/dark image variant generation, user variant pairing, and HTML rewriting."""

from __future__ import annotations

import fnmatch
import json
import os
import re
import shutil
from pathlib import Path
from typing import Any, Optional

from docutils import nodes
from sphinx.util import logging

from doxtr_theme_core import to_bool
from doxtr_theme_core.colors import hex_dark_invert, hex_to_rgb

logger = logging.getLogger(__name__)

RASTER_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"})
SVG_EXTENSION = ".svg"
SUPPORTED_EXTENSIONS = RASTER_EXTENSIONS | {SVG_EXTENSION}

_OPT_OUT_CLASSES = frozenset({"no-auto-image-adapt", "only-light", "only-dark"})
_VARIANT_MANIFEST = ".doxtr-image-variants.json"

_SAMPLE_SIZE = 64
_SAT_THRESHOLD = 0.15
_CHROMATIC_MAX_FRACTION = 0.05
_NEAR_BLACK_CEILING = 20
_ALPHA_THRESHOLD = 128

_RE_VARIANT_STEM = re.compile(r"^(.*?)(?:([-_])(light|dark))$", re.IGNORECASE)
_RE_SVG_MASK = re.compile(r"<mask\b[^>]*>.*?</mask>", re.IGNORECASE | re.DOTALL)
_RE_SVG_DATA_URI = re.compile(r"data:[^\"'()\s<>]+", re.IGNORECASE)
_RE_XML_COLOR_ATTR = re.compile(
    r"(?<![\w-])(fill|stroke|color|stop-color|flood-color|lighting-color)\s*=\s*([\"'])([^\"']+)\2",
    re.IGNORECASE,
)
_RE_CSS_COLOR_PROP = re.compile(
    r"(?<![\w-])(fill|stroke|color|background(?:-color)?|border(?:-(?:top|right|bottom|left))?-color|stop-color|--[a-zA-Z0-9_-]*color[a-zA-Z0-9_-]*)\s*:\s*([^;}\"']+)",
    re.IGNORECASE,
)
_RE_COLOR_TOKEN = re.compile(
    r"(#[0-9a-fA-F]{3,8}\b|rgb\(\s*\d+\s*,\s*\d+\s*,\s*\d+\s*\)|\b(?:white|black)\b)",
    re.IGNORECASE,
)
_RE_LIGHT_CODE = re.compile(r"(\.light-code\s*\{[^}]*?display\s*:\s*)block(\s*[;}])", re.IGNORECASE)
_RE_DARK_CODE = re.compile(r"(\.dark-code\s*\{[^}]*?display\s*:\s*)none(\s*[;}])", re.IGNORECASE)
_RE_COLOR_SCHEME_CSS = re.compile(r"(color-scheme\s*:\s*)light\s+dark", re.IGNORECASE)

_RE_HTML_IMG_TAG = re.compile(r"<img\b[^>]*>", re.IGNORECASE | re.DOTALL)
_RE_HTML_OBJ_TAG = re.compile(r"<object\b[^>]*>", re.IGNORECASE | re.DOTALL)
_RE_HTML_A_TAG = re.compile(r"<a\b[^>]*>", re.IGNORECASE | re.DOTALL)
_RE_ATTR_SRC = re.compile(r"(\bsrc\s*=\s*)([\"'])([^\"']+)\2", re.IGNORECASE)
_RE_ATTR_DATA = re.compile(r"(\bdata\s*=\s*)([\"'])([^\"']+)\2", re.IGNORECASE)
_RE_ATTR_HREF = re.compile(r"(\bhref\s*=\s*)([\"'])([^\"']+)\2", re.IGNORECASE)
_RE_ATTR_CLASS = re.compile(r"\bclass\s*=\s*([\"'])([^\"']*)\1", re.IGNORECASE)
_RE_HTML_REF_IMG = re.compile(r"(?:\b(?:src|data|href)\s*=\s*[\"'])[^\"']*?_images/([^\"'?#]+)", re.IGNORECASE)


def _get_pil_image() -> Any:
    try:
        from PIL import Image

        return Image
    except ImportError:
        return None


def _split_variant_stem(stem: str) -> tuple[str, Optional[str]]:
    """Split ``name-light`` / ``name_dark`` into ``(base_stem, role)``."""
    m = _RE_VARIANT_STEM.match(stem)
    if not m:
        return stem, None
    base, _sep, role = m.groups()
    if not base:
        return stem, None
    return base, role.lower()


def _find_sibling_variant(
    base_stem: str,
    ext: str,
    role: str,
    search_dirs: list[Path],
    generated_names: set[str],
    images_dir: Optional[Path] = None,
) -> Optional[Path]:
    """Find a user-provided ``-dark``/``_dark`` or ``-light``/``_light`` sibling."""
    candidates = [f"{base_stem}-{role}{ext}", f"{base_stem}_{role}{ext}"]
    for directory in search_dirs:
        if not directory or not directory.is_dir():
            continue
        in_out_dir = images_dir is not None and directory.resolve() == images_dir.resolve()
        for cand_name in candidates:
            if in_out_dir and cand_name in generated_names:
                continue
            cand = directory / cand_name
            if cand.is_file():
                return cand
    return None


def _sample_pixels(img: Any) -> list[tuple[int, int, int]]:
    pil_img = _get_pil_image()
    has_trans = img.mode in ("RGBA", "LA", "PA") or (
        img.mode == "P" and "transparency" in getattr(img, "info", {})
    )
    work = img.convert("RGBA") if has_trans else img.convert("RGB")
    small = work.resize((_SAMPLE_SIZE, _SAMPLE_SIZE), pil_img.LANCZOS)
    if has_trans:
        return [(r, g, b) for r, g, b, a in small.getdata() if a > _ALPHA_THRESHOLD]
    return list(small.getdata())


def is_grayscale_image(img: Any) -> bool:
    """Return True if at least 95% of opaque non-near-black pixels have low saturation."""
    pixels = _sample_pixels(img)
    total = 0
    chromatic = 0
    for r, g, b in pixels:
        cmax = max(r, g, b)
        if cmax < _NEAR_BLACK_CEILING:
            continue
        total += 1
        if (cmax - min(r, g, b)) / cmax > _SAT_THRESHOLD:
            chromatic += 1
    if total == 0:
        return True
    return (chromatic / total) < _CHROMATIC_MAX_FRACTION


def is_bright_image(img: Any, threshold: float = 0.65) -> bool:
    """Return True if mean perceived luminance of opaque pixels exceeds *threshold*."""
    pixels = _sample_pixels(img)
    if not pixels:
        return False
    total_lum = sum((0.2126 * r + 0.7152 * g + 0.0722 * b) / 255.0 for r, g, b in pixels)
    return (total_lum / len(pixels)) > threshold


def _split_alpha(img: Any) -> tuple[Any, Any, bool, str]:
    fmt = img.format or "PNG"
    has_alpha = img.mode in ("RGBA", "LA", "PA") or (
        img.mode == "P" and "transparency" in getattr(img, "info", {})
    )
    if has_alpha:
        rgba = img.convert("RGBA")
        alpha = rgba.getchannel("A")
        return rgba.convert("RGB"), alpha, True, fmt
    return img.convert("RGB"), None, False, fmt


def _save_with_alpha(result: Any, alpha: Any, has_alpha: bool, dst_path: Path, fmt: str) -> None:
    if has_alpha and fmt.upper() in ("JPEG", "JPG", "BMP"):
        fmt = "PNG"
    if has_alpha:
        result = result.convert("RGBA")
        result.putalpha(alpha)
    result.save(dst_path, format=fmt)


def _recolour_grayscale_raster(
    img: Any, dst_path: Path, text_rgb: tuple[int, int, int], page_rgb: tuple[int, int, int]
) -> None:
    pil_img = _get_pil_image()
    rgb_img, alpha, has_alpha, fmt = _split_alpha(img)
    try:
        import numpy as np

        arr = np.array(rgb_img, dtype=np.float32)
        lum = arr.mean(axis=2, keepdims=True) / 255.0
        t = np.array(text_rgb, dtype=np.float32)
        p = np.array(page_rgb, dtype=np.float32)
        out = np.clip(np.round(t * (1.0 - lum) + p * lum), 0, 255).astype(np.uint8)
        result = pil_img.fromarray(out, mode="RGB")
    except ImportError:
        new_pixels = []
        for r_val, g_val, b_val in rgb_img.getdata():
            lum = (r_val + g_val + b_val) / (3.0 * 255.0)
            new_pixels.append((
                max(0, min(255, round(text_rgb[0] * (1.0 - lum) + page_rgb[0] * lum))),
                max(0, min(255, round(text_rgb[1] * (1.0 - lum) + page_rgb[1] * lum))),
                max(0, min(255, round(text_rgb[2] * (1.0 - lum) + page_rgb[2] * lum))),
            ))
        result = pil_img.new("RGB", rgb_img.size)
        result.putdata(new_pixels)
    _save_with_alpha(result, alpha, has_alpha, dst_path, fmt)


def _invert_bright_color_raster(
    img: Any, dst_path: Path, text_rgb: tuple[int, int, int], page_rgb: tuple[int, int, int]
) -> None:
    pil_img = _get_pil_image()
    rgb_img, alpha, has_alpha, fmt = _split_alpha(img)
    l_text = (max(text_rgb) + min(text_rgb)) / (2.0 * 255.0)
    l_page = (max(page_rgb) + min(page_rgb)) / (2.0 * 255.0)
    invert_peak = l_text
    invert_slope = l_text - l_page

    try:
        import numpy as np

        arr = np.array(rgb_img, dtype=np.float32) / 255.0
        cmax = arr.max(axis=2)
        cmin = arr.min(axis=2)
        delta = cmax - cmin
        lum = (cmax + cmin) / 2.0
        sat = np.zeros_like(lum)
        mask = delta > 0
        low = lum <= 0.5
        sat[mask & low] = delta[mask & low] / np.maximum(cmax[mask & low] + cmin[mask & low], 1e-6)
        sat[mask & ~low] = delta[mask & ~low] / np.maximum(
            2.0 - cmax[mask & ~low] - cmin[mask & ~low], 1e-6
        )

        hue = np.zeros_like(lum)
        r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
        rm = mask & (cmax == r)
        hue[rm] = ((g[rm] - b[rm]) / delta[rm]) % 6.0
        gm = mask & (cmax == g)
        hue[gm] = ((b[gm] - r[gm]) / delta[gm]) + 2.0
        bm = mask & (cmax == b)
        hue[bm] = ((r[bm] - g[bm]) / delta[bm]) + 4.0
        hue = hue / 6.0

        l_new = np.clip(invert_peak - (lum * invert_slope), 0.0, 1.0)
        chroma = (1.0 - np.abs(2.0 * l_new - 1.0)) * sat
        x_val = chroma * (1.0 - np.abs((hue * 6.0) % 2.0 - 1.0))
        m_val = l_new - chroma / 2.0
        h6 = (hue * 6.0).astype(np.int32) % 6
        out = np.zeros_like(arr)
        sectors = [
            (chroma, x_val, None),
            (x_val, chroma, None),
            (None, chroma, x_val),
            (None, x_val, chroma),
            (x_val, None, chroma),
            (chroma, None, x_val),
        ]
        for idx, (c1, c2, c3) in enumerate(sectors):
            sec = h6 == idx
            if c1 is not None:
                out[:, :, 0][sec] = c1[sec]
            if c2 is not None:
                out[:, :, 1][sec] = c2[sec]
            if c3 is not None:
                out[:, :, 2][sec] = c3[sec]
        out = np.clip((out + m_val[:, :, np.newaxis]) * 255.0, 0, 255).astype(np.uint8)
        result = pil_img.fromarray(out, mode="RGB")
    except ImportError:
        import colorsys

        new_pixels = []
        for r_val, g_val, b_val in rgb_img.getdata():
            h, lum, s = colorsys.rgb_to_hls(r_val / 255.0, g_val / 255.0, b_val / 255.0)
            l_new = max(0.0, min(1.0, invert_peak - (lum * invert_slope)))
            nr, ng, nb = colorsys.hls_to_rgb(h, l_new, s)
            new_pixels.append((
                max(0, min(255, round(nr * 255))),
                max(0, min(255, round(ng * 255))),
                max(0, min(255, round(nb * 255))),
            ))
        result = pil_img.new("RGB", rgb_img.size)
        result.putdata(new_pixels)

    _save_with_alpha(result, alpha, has_alpha, dst_path, fmt)


def generate_dark_raster(
    src_path: Path,
    dst_path: Path,
    text_hex: str,
    page_hex: str,
    brightness_threshold: float = 0.65,
) -> bool:
    """Create a dark-mode raster image when source is line-art or bright-background."""
    pil_img = _get_pil_image()
    if pil_img is None:
        return False
    text_rgb = hex_to_rgb(text_hex)
    page_rgb = hex_to_rgb(page_hex)
    try:
        with pil_img.open(src_path) as img:
            img.load()
            if is_grayscale_image(img):
                _recolour_grayscale_raster(img, dst_path, text_rgb, page_rgb)
                return True
            if is_bright_image(img, threshold=brightness_threshold):
                _invert_bright_color_raster(img, dst_path, text_rgb, page_rgb)
                return True
    except Exception as exc:
        logger.warning("[Doxtr HTML Images] Failed processing raster %s: %s", src_path.name, exc)
    return False


def _resolve_light_dark_css(text: str, mode: str) -> str:
    """Resolve CSS ``light-dark(lightVal, darkVal)`` calls with balanced parentheses."""
    out: list[str] = []
    idx = 0
    lower = text.lower()
    needle = "light-dark("
    while idx < len(text):
        pos = lower.find(needle, idx)
        if pos == -1:
            out.append(text[idx:])
            break
        out.append(text[idx:pos])
        cursor = pos + len(needle)
        depth = 1
        comma_pos = -1
        while cursor < len(text) and depth > 0:
            ch = text[cursor]
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    break
            elif ch == "," and depth == 1 and comma_pos == -1:
                comma_pos = cursor
            cursor += 1
        if depth != 0 or comma_pos == -1:
            out.append(text[pos : pos + len(needle)])
            idx = pos + len(needle)
            continue
        light_val = text[pos + len(needle) : comma_pos].strip()
        dark_val = text[comma_pos + 1 : cursor].strip()
        out.append(dark_val if mode == "dark" else light_val)
        idx = cursor + 1
    rendered = "".join(out)
    return _RE_COLOR_SCHEME_CSS.sub(lambda m: f"{m.group(1)}{mode}", rendered)


def _invert_single_color_token(token: str, text_hex: str, page_hex: str) -> str:
    low = token.strip().lower()
    if low in ("white", "#fff", "#ffffff", "rgb(255,255,255)") or re.fullmatch(
        r"rgb\(\s*255\s*,\s*255\s*,\s*255\s*\)", low
    ):
        return page_hex
    if low in ("black", "#000", "#000000", "rgb(0,0,0)") or re.fullmatch(
        r"rgb\(\s*0\s*,\s*0\s*,\s*0\s*\)", low
    ):
        return text_hex
    if low.startswith("rgb("):
        nums = [int(n) for n in re.findall(r"\d+", low)]
        if len(nums) == 3:
            as_hex = f"#{nums[0]:02X}{nums[1]:02X}{nums[2]:02X}"
            return hex_dark_invert(as_hex) or token
        return token
    if low.startswith("#"):
        clean = low[1:]
        if len(clean) == 3:
            clean = "".join(c * 2 for c in clean)
        if clean == "ffffff":
            return page_hex
        if clean == "000000":
            return text_hex
        if len(clean) in (6, 8):
            return hex_dark_invert(f"#{clean}") or token
    return token


def _transform_static_svg_dark(svg_text: str, text_hex: str, page_hex: str) -> str:
    """Invert colors inside a static SVG while preserving masks and ``data:`` URIs."""
    saved: list[str] = []

    def _stash(match: re.Match[str]) -> str:
        key = f"__DOXTR_SVG_KEEP_{len(saved)}__"
        saved.append(match.group(0))
        return key

    work = _RE_SVG_MASK.sub(_stash, svg_text)
    work = _RE_SVG_DATA_URI.sub(_stash, work)

    def _rewrite_value(val: str) -> str:
        return _RE_COLOR_TOKEN.sub(
            lambda m: _invert_single_color_token(m.group(0), text_hex, page_hex), val
        )

    work = _RE_XML_COLOR_ATTR.sub(
        lambda m: f"{m.group(1)}={m.group(2)}{_rewrite_value(m.group(3))}{m.group(2)}", work
    )
    work = _RE_CSS_COLOR_PROP.sub(
        lambda m: f"{m.group(1)}:{_rewrite_value(m.group(2))}", work
    )
    work = _RE_LIGHT_CODE.sub(r"\1none\2", work)
    work = _RE_DARK_CODE.sub(r"\1block\2", work)

    for idx, original in enumerate(saved):
        work = work.replace(f"__DOXTR_SVG_KEEP_{idx}__", original)
    return work


def generate_svg_variants(
    src_path: Path,
    light_dst: Path,
    dark_dst: Path,
    text_hex: str,
    page_hex: str,
) -> bool:
    """Emit explicit light/dark SVGs for ``light-dark()`` or static color SVGs."""
    try:
        orig_text = src_path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False

    if "light-dark(" in orig_text.lower():
        light_svg = _resolve_light_dark_css(orig_text, "light")
        dark_svg = _resolve_light_dark_css(orig_text, "dark")
    else:
        light_svg = orig_text
        dark_svg = _transform_static_svg_dark(orig_text, text_hex, page_hex)

    if dark_svg == orig_text and light_svg == orig_text:
        return False

    light_dst.write_text(light_svg, encoding="utf-8")
    dark_dst.write_text(dark_svg, encoding="utf-8")
    return True


def _is_excluded(filename: str, patterns: list[str], skip_names: set[str]) -> bool:
    if filename in skip_names:
        return True
    return any(fnmatch.fnmatch(filename, pat) for pat in patterns)


def _load_generated_manifest(images_dir: Path) -> set[str]:
    manifest = images_dir / _VARIANT_MANIFEST
    if not manifest.is_file():
        return set()
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        return set(data.get("generated", []))
    except Exception:
        return set()


def _save_generated_manifest(images_dir: Path, generated: set[str]) -> None:
    if not generated:
        return
    manifest = images_dir / _VARIANT_MANIFEST
    manifest.write_text(json.dumps({"generated": sorted(generated)}), encoding="utf-8")


def _discover_html_referenced_images(outdir: Path) -> set[str]:
    referenced: set[str] = set()
    for html_file in outdir.rglob("*.html"):
        if any(part in {"_static", "_sources", "_images"} for part in html_file.relative_to(outdir).parts):
            continue
        text = html_file.read_text(encoding="utf-8", errors="ignore")
        for match in _RE_HTML_REF_IMG.findall(text):
            referenced.add(match)
    return referenced


def _build_pair_for_source(
    src_file: Path,
    out_filename: str,
    images_dir: Path,
    search_dirs: list[Path],
    generated_names: set[str],
    text_hex: str,
    page_hex: str,
    brightness_threshold: float,
    new_generated: set[str],
) -> Optional[tuple[str, str]]:
    """Build or pair ``(light_name, dark_name)`` inside ``images_dir``."""
    stem, ext = os.path.splitext(out_filename)
    ext_lower = ext.lower()
    if ext_lower not in SUPPORTED_EXTENSIONS:
        return None

    base_stem, role = _split_variant_stem(stem)
    if out_filename in generated_names:
        return None

    if role == "dark":
        light_sibling = _find_sibling_variant(
            base_stem, ext, "light", search_dirs, generated_names, images_dir=images_dir
        )
        if light_sibling is None:
            plain_candidates = [d / f"{base_stem}{ext}" for d in search_dirs if d and d.is_dir()]
            light_sibling = next((c for c in plain_candidates if c.is_file()), None)
        if light_sibling is None:
            return None
        light_name = f"{base_stem}-light{ext}"
        dark_name = f"{base_stem}-dark{ext}"
        light_dst = images_dir / light_name
        dark_dst = images_dir / dark_name
        if light_sibling.resolve() != light_dst.resolve():
            shutil.copy2(light_sibling, light_dst)
            new_generated.add(light_name)
        if src_file.resolve() != dark_dst.resolve():
            shutil.copy2(src_file, dark_dst)
            new_generated.add(dark_name)
        return light_name, dark_name

    # Role is None (base image) or 'light'
    user_dark = _find_sibling_variant(
        base_stem, ext, "dark", search_dirs, generated_names, images_dir=images_dir
    )
    light_name = f"{base_stem}-light{ext}"
    dark_name = f"{base_stem}-dark{ext}"
    light_dst = images_dir / light_name
    dark_dst = images_dir / dark_name

    if user_dark is not None:
        user_light = (
            src_file
            if role == "light"
            else (
                _find_sibling_variant(
                    base_stem, ext, "light", search_dirs, generated_names, images_dir=images_dir
                )
                or src_file
            )
        )
        if user_light.resolve() != light_dst.resolve():
            shutil.copy2(user_light, light_dst)
            new_generated.add(light_name)
        if user_dark.resolve() != dark_dst.resolve():
            shutil.copy2(user_dark, dark_dst)
            new_generated.add(dark_name)
        return light_name, dark_name

    # No user-provided dark sibling: auto-generate when possible
    if ext_lower == SVG_EXTENSION:
        created = generate_svg_variants(src_file, light_dst, dark_dst, text_hex, page_hex)
        if not created:
            return None
        if src_file.resolve() != light_dst.resolve():
            new_generated.add(light_name)
        new_generated.add(dark_name)
        return light_name, dark_name

    if ext_lower in RASTER_EXTENSIONS:
        if generate_dark_raster(
            src_file,
            dark_dst,
            text_hex,
            page_hex,
            brightness_threshold=brightness_threshold,
        ):
            if src_file.resolve() != light_dst.resolve():
                shutil.copy2(src_file, light_dst)
                new_generated.add(light_name)
            new_generated.add(dark_name)
            return light_name, dark_name

    return None


def _tag_has_opt_out(tag_text: str) -> bool:
    cls_m = _RE_ATTR_CLASS.search(tag_text)
    if not cls_m:
        return False
    classes = set(cls_m.group(2).split())
    return bool(classes & _OPT_OUT_CLASSES)


def _rewrite_asset_tag(
    tag_text: str,
    attr_re: re.Pattern[str],
    folder_name: str,
    light_attr: str,
    dark_attr: str,
    variant_map: dict[str, tuple[str, str]],
) -> str:
    if f"{dark_attr}=" in tag_text or _tag_has_opt_out(tag_text):
        return tag_text
    m = attr_re.search(tag_text)
    if not m:
        return tag_text
    raw_val = m.group(3)
    marker = f"{folder_name}/"
    pos = raw_val.find(marker)
    if pos == -1:
        return tag_text
    prefix = raw_val[: pos + len(marker)]
    rel_tail = raw_val[pos + len(marker) :].split("?", 1)[0].split("#", 1)[0]
    pair = variant_map.get(rel_tail)
    if not pair:
        # Also resolve previously rewritten -light variants cleanly
        stem, ext = os.path.splitext(rel_tail)
        base_stem, role = _split_variant_stem(stem)
        if role == "light":
            pair = variant_map.get(f"{base_stem}{ext}") or variant_map.get(rel_tail)
    if not pair:
        return tag_text
    light_name, dark_name = pair
    light_url = f"{prefix}{light_name}"
    dark_url = f"{prefix}{dark_name}"
    rewritten = (
        tag_text[: m.start()]
        + f"{m.group(1)}{m.group(2)}{light_url}{m.group(2)}"
        + tag_text[m.end() :]
    )
    extra = f' {light_attr}="{light_url}" {dark_attr}="{dark_url}"'
    if rewritten.endswith("/>"):
        return rewritten[:-2].rstrip() + extra + " />"
    return rewritten[:-1] + extra + ">"


def rewrite_html_files(
    outdir: Path,
    image_variants: dict[str, tuple[str, str]],
    static_variants: Optional[dict[str, tuple[str, str]]] = None,
) -> None:
    """Attach ``data-doxtr-light-*`` and ``data-doxtr-dark-*`` attributes in built HTML."""
    static_variants = static_variants or {}
    if not image_variants and not static_variants:
        return

    for html_file in outdir.rglob("*.html"):
        if any(part in {"_static", "_sources", "_images"} for part in html_file.relative_to(outdir).parts):
            continue
        orig = html_file.read_text(encoding="utf-8", errors="ignore")
        updated = orig

        if image_variants:
            updated = _RE_HTML_IMG_TAG.sub(
                lambda m: _rewrite_asset_tag(
                    m.group(0),
                    _RE_ATTR_SRC,
                    "_images",
                    "data-doxtr-light-src",
                    "data-doxtr-dark-src",
                    image_variants,
                ),
                updated,
            )
            updated = _RE_HTML_OBJ_TAG.sub(
                lambda m: _rewrite_asset_tag(
                    m.group(0),
                    _RE_ATTR_DATA,
                    "_images",
                    "data-doxtr-light-src",
                    "data-doxtr-dark-src",
                    image_variants,
                ),
                updated,
            )

            def _rewrite_link(match: re.Match[str]) -> str:
                tag = match.group(0)
                cls_m = _RE_ATTR_CLASS.search(tag)
                if not cls_m or "image-reference" not in cls_m.group(2).split():
                    return tag
                return _rewrite_asset_tag(
                    tag,
                    _RE_ATTR_HREF,
                    "_images",
                    "data-doxtr-light-href",
                    "data-doxtr-dark-href",
                    image_variants,
                )

            updated = _RE_HTML_A_TAG.sub(_rewrite_link, updated)

        if static_variants:
            updated = _RE_HTML_IMG_TAG.sub(
                lambda m: _rewrite_asset_tag(
                    m.group(0),
                    _RE_ATTR_SRC,
                    "_static",
                    "data-doxtr-light-src",
                    "data-doxtr-dark-src",
                    static_variants,
                ),
                updated,
            )

        if updated != orig:
            html_file.write_text(updated, encoding="utf-8")


def collect_html_image_opt_outs(app: Any, doctree: Any) -> None:
    """Record image URIs carrying ``no-auto-image-adapt``, ``only-light``, or ``only-dark``."""
    skip: set[str] = set(getattr(app.env, "_doxtr_html_image_skip", set()) or set())
    for node in doctree.findall(nodes.image):
        uri = str(node.get("uri", "") or "")
        if not uri or "://" in uri or uri.startswith("data:"):
            continue
        node_classes = set(node.get("classes", []) or [])
        parent_classes = set(getattr(node.parent, "get", lambda *_: [])("classes", []) or [])
        if (node_classes | parent_classes) & _OPT_OUT_CLASSES:
            skip.add(os.path.basename(uri))
    app.env._doxtr_html_image_skip = skip


def process_html_theme_images(app: Any, dark_palette: dict[str, str]) -> dict[str, tuple[str, str]]:
    """Generate/pair ``-light``/``-dark`` images and rewrite built HTML attributes."""
    if not to_bool(getattr(app.config, "doxtr_html_dark_images", True), default=True):
        return {}

    outdir = Path(app.outdir)
    images_dir = outdir / "_images"
    srcdir = Path(str(app.srcdir))
    text_hex = str(dark_palette.get("text") or "#DBDBDB")
    page_hex = str(dark_palette.get("page") or "#242424")
    threshold = float(getattr(app.config, "doxtr_dark_image_brightness_threshold", 0.65) or 0.65)

    exclude_patterns = list(
        getattr(app.config, "doxtr_image_exclude_patterns", None)
        or getattr(app.config, "doxtr_dark_image_exclude_patterns", None)
        or []
    )
    skip_names: set[str] = set(getattr(app.env, "_doxtr_html_image_skip", set()) or set())
    skip_names.update(
        os.path.basename(u) for u in (getattr(app.env, "_doxtr_image_skip", set()) or set())
    )

    generated_before = _load_generated_manifest(images_dir) if images_dir.is_dir() else set()
    new_generated: set[str] = set(generated_before)
    image_variants: dict[str, tuple[str, str]] = {}

    if images_dir.is_dir():
        # Map output filename -> original source directories from Sphinx env.images
        src_dir_by_out_name: dict[str, list[Path]] = {}
        env_images = getattr(app.env, "images", {}) or {}
        for rel_src_uri, (_docnames, dest_filename) in env_images.items():
            src_candidate = srcdir / rel_src_uri
            dirs = src_dir_by_out_name.setdefault(dest_filename, [])
            if src_candidate.parent not in dirs:
                dirs.append(src_candidate.parent)
            if srcdir not in dirs:
                dirs.append(srcdir)

        referenced = _discover_html_referenced_images(outdir)
        candidates: set[str] = set(env_images.values() and [v[1] for v in env_images.values()])
        candidates.update(referenced)
        for p in images_dir.iterdir():
            if p.is_file() and p.name != _VARIANT_MANIFEST:
                candidates.add(p.name)

        ordered_candidates = sorted(
            candidates,
            key=lambda n: (1 if _split_variant_stem(os.path.splitext(n)[0])[1] else 0, n),
        )
        for out_name in ordered_candidates:
            if out_name in generated_before:
                continue
            if _is_excluded(out_name, exclude_patterns, skip_names):
                continue
            out_file = images_dir / out_name
            if not out_file.is_file():
                continue

            stem, ext = os.path.splitext(out_name)
            base_stem, role = _split_variant_stem(stem)
            if f"{base_stem}{ext}" in image_variants and role in ("light", "dark"):
                continue

            search_dirs = list(src_dir_by_out_name.get(out_name, [srcdir]))
            search_dirs.append(images_dir)
            pair = _build_pair_for_source(
                out_file,
                out_name,
                images_dir,
                search_dirs,
                generated_before,
                text_hex,
                page_hex,
                threshold,
                new_generated,
            )
            if pair is not None:
                image_variants[out_name] = pair
                image_variants.setdefault(pair[0], pair)
                if role == "light":
                    image_variants.setdefault(f"{base_stem}{ext}", pair)

        _save_generated_manifest(images_dir, new_generated)

    # Also support user-provided or auto-generated dark logos (default core icon or html_logo) in _static/
    static_variants: dict[str, tuple[str, str]] = {}
    static_dir = outdir / "_static"
    static_logo_candidates: dict[str, Path] = {}
    for dest_name, src_path in (getattr(app, "_doxtr_static_logo_auto_adapt", None) or {}).items():
        if src_path:
            static_logo_candidates[dest_name] = src_path
    html_logo = getattr(app.config, "html_logo", None)
    if html_logo and not str(html_logo).lower().startswith(("http://", "https://", "//", "data:")):
        html_logo_src = Path(app.confdir) / str(html_logo)
        static_logo_candidates.setdefault(os.path.basename(str(html_logo)), html_logo_src)

    if static_logo_candidates and static_dir.is_dir():
        logo_gen_before = _load_generated_manifest(static_dir)
        logo_gen_after = set(logo_gen_before)
        for logo_name, logo_src in static_logo_candidates.items():
            logo_out = static_dir / logo_name
            if not logo_out.is_file() or _is_excluded(logo_name, exclude_patterns, skip_names):
                continue
            pair = _build_pair_for_source(
                logo_out,
                logo_name,
                static_dir,
                [logo_src.parent, Path(app.confdir), static_dir],
                logo_gen_before,
                text_hex,
                page_hex,
                threshold,
                logo_gen_after,
            )
            if pair is not None:
                static_variants[logo_name] = pair
        _save_generated_manifest(static_dir, logo_gen_after)

    rewrite_html_files(outdir, image_variants, static_variants)
    return image_variants
