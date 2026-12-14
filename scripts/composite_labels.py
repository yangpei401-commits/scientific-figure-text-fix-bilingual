#!/usr/bin/env python3
"""Deterministically composite corrected text onto a figure, changing only the
supplied label bounding boxes. Requires Pillow (PIL). NumPy and fontTools are
optional; fontTools enables exact per-character glyph fallback.

Input plan JSON:
{
  "patches": [
    {
      "id": "L1",
      "bbox": [x0, y0, x1, y1],
      "background": "auto" | "solid" | "gradient" | "inpaint" | [r,g,b] | "transparent",
      "min_font_px": 8,
      "text_color": "auto" | [r,g,b],
      "align": "center" | "left" | "right",
      "valign": "middle" | "top" | "bottom",
      "line_spacing": 1.25,
      "padding": 4,
      "rotation": 0,
      "lines": [
        {"text": "exact text", "font_size": 24, "font_path": null, "lang": "zh", "bold": false, "italic": false}
      ]
    }
  ]
}
A patch may instead contain "blocks" from plan_layout.py; plan_layout.py output
({"labels": [...]}) is also accepted directly. All lines share one scale factor;
rotation affects only the text layer and never expands the requested bbox.
Use --summary-out to write fitting diagnostics. Unresolvable overflow returns 2.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    from PIL import Image, ImageDraw, ImageFont
except Exception as exc:  # pragma: no cover
    print(json.dumps({"error": f"Pillow is required for composite_labels.py: {exc}"}, ensure_ascii=False))
    raise SystemExit(3)

CJK_FONT_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
    "/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf",
    "C:/Windows/Fonts/msyh.ttc",
    "C:/Windows/Fonts/msyh.ttf",
    "C:/Windows/Fonts/simhei.ttf",
    "C:/Windows/Fonts/simsun.ttc",
    "C:/Windows/Fonts/Deng.ttf",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Light.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
]

LATIN_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "C:/Windows/Fonts/arial.ttf",
    "C:/Windows/Fonts/calibri.ttf",
    "C:/Windows/Fonts/verdana.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "DejaVuSans.ttf",
    "arial.ttf",
]

SERIF_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
    "C:/Windows/Fonts/times.ttf",
    "C:/Windows/Fonts/timesnewroman.ttf",
    "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    "DejaVuSerif.ttf",
]

BOLD_CJK_CANDIDATES = [
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
    "C:/Windows/Fonts/msyhbd.ttc",
    "C:/Windows/Fonts/simhei.ttf",
]

BOLD_LATIN_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "DejaVuSans-Bold.ttf",
]

ITALIC_LATIN_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Italic.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Italic.ttf",
    "C:/Windows/Fonts/ariali.ttf",
    "DejaVuSans-Italic.ttf",
]

BOLD_ITALIC_LATIN_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldItalic.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-BoldItalic.ttf",
    "C:/Windows/Fonts/arialbi.ttf",
    "DejaVuSans-BoldItalic.ttf",
]

SYMBOL_FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansSymbols-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSansMath-Regular.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Regular.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSerif.ttf",
    "C:/Windows/Fonts/seguisym.ttf",
    "C:/Windows/Fonts/segoeui.ttf",
    "C:/Windows/Fonts/ARIALUNI.TTF",
    "C:/Windows/Fonts/arial.ttf",
    "/System/Library/Fonts/Apple Symbols.ttf",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
]


COMMON_FONT_NAME_MAP = {
    "arial": [
        "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/msttcorefonts/Arial.ttf",
        "/usr/share/fonts/truetype/msttcorefonts/arial.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/Library/Fonts/Arial.ttf",
    ],
    "helvetica": [
        "/System/Library/Fonts/Helvetica.ttc",
        "/System/Library/Fonts/Supplemental/Arial.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "C:/Windows/Fonts/arial.ttf",
    ],
    "times new roman": [
        "C:/Windows/Fonts/times.ttf",
        "C:/Windows/Fonts/timesnewroman.ttf",
        "/usr/share/fonts/truetype/msttcorefonts/Times_New_Roman.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    ],
    "times": [
        "C:/Windows/Fonts/times.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/System/Library/Fonts/Supplemental/Times New Roman.ttf",
    ],
    "simsun": ["C:/Windows/Fonts/simsun.ttc", "C:/Windows/Fonts/simsun.ttf"],
    "宋体": ["C:/Windows/Fonts/simsun.ttc", "C:/Windows/Fonts/simsun.ttf"],
    "simhei": ["C:/Windows/Fonts/simhei.ttf"],
    "黑体": ["C:/Windows/Fonts/simhei.ttf"],
    "microsoft yahei": ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf"],
    "微软雅黑": ["C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/msyh.ttf"],
    "noto sans cjk sc": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    ],
    "思源黑体": [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJKsc-Regular.otf",
    ],
    "noto serif cjk sc": [
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
    ],
    "思源宋体": [
        "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
    ],
    "dejavu sans": [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "DejaVuSans.ttf",
    ],
    "calibri": ["C:/Windows/Fonts/calibri.ttf"],
    "verdana": ["C:/Windows/Fonts/verdana.ttf"],
    "segoe ui": ["C:/Windows/Fonts/segoeui.ttf", "C:/Windows/Fonts/seguisym.ttf"],
    "courier new": ["C:/Windows/Fonts/cour.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"],
}

_font_files_cache = None


def _font_files():
    global _font_files_cache
    if _font_files_cache is not None:
        return _font_files_cache
    dirs = [
        os.path.expanduser("~/.fonts"),
        os.path.expanduser("~/.local/share/fonts"),
        "/usr/share/fonts",
        "/usr/local/share/fonts",
        "/Library/Fonts",
        "/System/Library/Fonts",
        "C:/Windows/Fonts",
    ]
    files = []
    for d in dirs:
        if not os.path.isdir(d):
            continue
        for root, _, fs in os.walk(d):
            for f in fs:
                if f.lower().endswith((".ttf", ".ttc", ".otf")):
                    files.append(os.path.join(root, f))
    _font_files_cache = files
    return files


FONT_VARIANT_FILES = {
    "arial": {
        "bold": ["C:/Windows/Fonts/arialbd.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold.ttf"],
        "italic": ["C:/Windows/Fonts/ariali.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial_Italic.ttf"],
        "bold_italic": ["C:/Windows/Fonts/arialbi.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial_Bold_Italic.ttf"],
    },
    "times new roman": {
        "bold": ["C:/Windows/Fonts/timesbd.ttf", "/usr/share/fonts/truetype/msttcorefonts/Times_New_Roman_Bold.ttf"],
        "italic": ["C:/Windows/Fonts/timesi.ttf", "/usr/share/fonts/truetype/msttcorefonts/Times_New_Roman_Italic.ttf"],
        "bold_italic": ["C:/Windows/Fonts/timesbi.ttf", "/usr/share/fonts/truetype/msttcorefonts/Times_New_Roman_Bold_Italic.ttf"],
    },
    "times": {
        "bold": ["C:/Windows/Fonts/timesbd.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"],
        "italic": ["C:/Windows/Fonts/timesi.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Italic.ttf"],
        "bold_italic": ["C:/Windows/Fonts/timesbi.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSerif-BoldItalic.ttf"],
    },
    "calibri": {
        "bold": ["C:/Windows/Fonts/calibrib.ttf"],
        "italic": ["C:/Windows/Fonts/calibrii.ttf"],
        "bold_italic": ["C:/Windows/Fonts/calibriz.ttf"],
    },
    "verdana": {
        "bold": ["C:/Windows/Fonts/verdanab.ttf"],
        "italic": ["C:/Windows/Fonts/verdanai.ttf"],
        "bold_italic": ["C:/Windows/Fonts/verdanaz.ttf"],
    },
    "segoe ui": {
        "bold": ["C:/Windows/Fonts/segoeuib.ttf"],
        "italic": ["C:/Windows/Fonts/segoeuii.ttf"],
        "bold_italic": ["C:/Windows/Fonts/segoeuiz.ttf"],
    },
    "microsoft yahei": {
        "bold": ["C:/Windows/Fonts/msyhbd.ttc"],
        "italic": ["C:/Windows/Fonts/msyh.ttc"],
        "bold_italic": ["C:/Windows/Fonts/msyhbd.ttc"],
    },
    "微软雅黑": {
        "bold": ["C:/Windows/Fonts/msyhbd.ttc"],
        "italic": ["C:/Windows/Fonts/msyh.ttc"],
        "bold_italic": ["C:/Windows/Fonts/msyhbd.ttc"],
    },
    "dejavu sans": {
        "bold": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "DejaVuSans-Bold.ttf"],
        "italic": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Italic.ttf", "DejaVuSans-Italic.ttf"],
        "bold_italic": ["/usr/share/fonts/truetype/dejavu/DejaVuSans-BoldItalic.ttf", "DejaVuSans-BoldItalic.ttf"],
    },
}


def _variant_key(bold=False, italic=False):
    if bold and italic:
        return "bold_italic"
    if bold:
        return "bold"
    if italic:
        return "italic"
    return "regular"


def font_request_style(line):
    """Read bold/italic from line keys and nested font requirement objects."""
    bold = bool(line.get("bold", False))
    italic = bool(line.get("italic", False))
    weight = line.get("weight")
    if isinstance(weight, (int, float)) and weight >= 600:
        bold = True
    if isinstance(weight, str) and weight.lower() in ("bold", "semibold", "demibold", "heavy", "black"):
        bold = True
    for key in ("font", "font_requirement", "font_spec"):
        spec = line.get(key)
        if isinstance(spec, dict):
            lower = {re.sub(r"[^a-z0-9]", "", str(k).lower()): v for k, v in spec.items()}
            if lower.get("bold") is not None:
                bold = bool(lower["bold"])
            if lower.get("italic") is not None:
                italic = bool(lower["italic"])
            w = lower.get("weight") or lower.get("fontweight")
            if isinstance(w, (int, float)) and w >= 600:
                bold = True
            if isinstance(w, str) and w.lower() in ("bold", "semibold", "demibold", "heavy", "black"):
                bold = True
            style = str(lower.get("style") or lower.get("fontstyle") or "").lower()
            if "italic" in style or "oblique" in style:
                italic = True
            if "bold" in style:
                bold = True
    style = str(line.get("font_style") or line.get("style") or "").lower()
    if "italic" in style or "oblique" in style:
        italic = True
    if "bold" in style:
        bold = True
    return bold, italic


def find_font_by_name(name, bold=False, italic=False):
    """Resolve a font family/path, honoring requested bold/italic variants."""
    if not name or not isinstance(name, str):
        return None
    name = name.strip()
    if is_usable_font_path(name):
        return name
    key = name.lower()
    variant = _variant_key(bold, italic)
    if variant != "regular":
        paths = FONT_VARIANT_FILES.get(key, {}).get(variant, [])
        hit = first_existing(paths)
        if hit:
            return hit
    if key in COMMON_FONT_NAME_MAP:
        hit = first_existing(COMMON_FONT_NAME_MAP[key])
        if hit:
            return hit
    try:
        import matplotlib.font_manager as fm
        entries = [e for e in fm.fontManager.ttflist if e.name.lower() == key]
        if not entries:
            entries = [e for e in fm.fontManager.ttflist if key in e.name.lower()]

        def style_score(entry):
            ebold = str(entry.weight).lower() in ("bold", "heavy", "black") or (isinstance(entry.weight, (int, float)) and entry.weight >= 600)
            eitalic = str(entry.style).lower() in ("italic", "oblique")
            score = 0
            if ebold == bool(bold):
                score += 2
            if eitalic == bool(italic):
                score += 2
            return score

        for entry in sorted(entries, key=style_score, reverse=True):
            if is_usable_font_path(entry.fname):
                return entry.fname
    except Exception:
        pass
    # Match family tokens and, when requested, style tokens in installed filenames.
    tokens = [t for t in re.split(r"[^a-z0-9]+", key) if t]
    if tokens:
        candidates = []
        for p in _font_files():
            low = os.path.basename(p).lower()
            if all(tok in low for tok in tokens) and is_usable_font_path(p):
                is_bold = any(t in low for t in ("bold", "bd", "heavy", "black"))
                is_italic = any(t in low for t in ("italic", "oblique", "slanted")) or bool(re.search(r"(?:^|[^a-z])i\.(?:ttf|otf|ttc)$", low))
                score = int(is_bold == bool(bold)) + int(is_italic == bool(italic))
                candidates.append((score, p))
        for _, p in sorted(candidates, key=lambda item: item[0], reverse=True):
            return p
    # Family unavailable: choose a readable variant with the requested style.
    cjk_hint = any(t in key for t in ("cjk", "hei", "yahei", "pingfang", "song", "noto sans cjk", "noto serif cjk", "宋", "黑", "思源"))
    if cjk_hint:
        if bold:
            hit = first_existing(BOLD_CJK_CANDIDATES)
            if hit:
                return hit
        return first_existing(CJK_FONT_CANDIDATES)
    if any(t in key for t in ("serif", "times", "roman")):
        return first_existing(SERIF_FONT_CANDIDATES)
    if bold and italic:
        return first_existing(BOLD_ITALIC_LATIN_CANDIDATES + BOLD_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES)
    if bold:
        return first_existing(BOLD_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES)
    if italic:
        return first_existing(ITALIC_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES)
    if any(t in key for t in ("sans", "arial", "helvetica", "calibri", "verdana", "segoe")):
        return first_existing(LATIN_FONT_CANDIDATES)
    return None


def parse_font_spec(spec, bold=False, italic=False):
    """Return candidate font file paths for a string/dict font requirement."""
    out = []
    if not spec:
        return out
    if isinstance(spec, dict):
        lower = {re.sub(r"[^a-z0-9]", "", str(k).lower()): v for k, v in spec.items()}
        for k in ("fontpath", "path", "file", "filename", "src"):
            if isinstance(lower.get(k), str):
                hit = find_font_by_name(lower[k], bold=bold, italic=italic)
                if hit and hit not in out:
                    out.append(hit)
        for k in ("family", "fontfamily", "name", "fontname", "font", "typeface"):
            if isinstance(lower.get(k), str):
                hit = find_font_by_name(lower[k], bold=bold, italic=italic)
                if hit and hit not in out:
                    out.append(hit)
        return out
    if isinstance(spec, str):
        # A requirement string may include a font name plus size, e.g. "Arial 8 pt"
        hit = find_font_by_name(spec, bold=bold, italic=italic)
        if hit:
            out.append(hit)
        else:
            cleaned = re.sub(r"\d+(?:\.\d+)?\s*(?:pt|px)?", "", spec, flags=re.I).strip(" ,;-")
            hit = find_font_by_name(cleaned, bold=bold, italic=italic)
            if hit:
                out.append(hit)
    return out


def _matplotlib_dejavu_paths():
    out = []
    try:
        import matplotlib
        base = os.path.join(os.path.dirname(matplotlib.__file__), "mpl-data", "fonts", "ttf")
        for name in ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSerif.ttf"):
            p = os.path.join(base, name)
            if os.path.isfile(p):
                out.append(p)
    except Exception:
        pass
    return out


def has_cjk(text: str) -> bool:
    import unicodedata
    for ch in text:
        if unicodedata.east_asian_width(ch) in ("W", "F"):
            return True
        cp = ord(ch)
        if 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF:
            return True
    return False


def try_load(path, size):
    if not path:
        return None
    try:
        return ImageFont.truetype(str(path), max(4, int(round(size))))
    except Exception:
        return None


def is_usable_font_path(path):
    return bool(path) and try_load(path, 12) is not None


def first_existing(paths):
    for p in paths:
        if p and is_usable_font_path(p):
            return p
    return None


def resolve_primary_font(line, default_font=None):
    """Choose the primary font and requested bold/italic variant."""
    text = line.get("text", "")
    bold, italic = font_request_style(line)
    # Explicit font path / family / requirement always wins when resolvable.
    for key in ("font_path", "font_family", "font_name", "font", "font_requirement", "typeface"):
        if line.get(key):
            for p in parse_font_spec(line.get(key), bold=bold, italic=italic):
                if is_usable_font_path(p):
                    return p
    cjk = has_cjk(text) or str(line.get("lang", "")).lower() in ("zh", "bilingual")
    style = str(line.get("font_style") or "").lower()
    base = [default_font] if default_font else []
    if cjk:
        cand = base + (BOLD_CJK_CANDIDATES if bold else []) + CJK_FONT_CANDIDATES + LATIN_FONT_CANDIDATES
    elif "serif" in style:
        cand = base + SERIF_FONT_CANDIDATES + CJK_FONT_CANDIDATES
    elif bold and italic:
        cand = base + BOLD_ITALIC_LATIN_CANDIDATES + BOLD_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES + CJK_FONT_CANDIDATES
    elif bold:
        cand = base + BOLD_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES + CJK_FONT_CANDIDATES
    elif italic:
        cand = base + ITALIC_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES + CJK_FONT_CANDIDATES
    else:
        cand = base + LATIN_FONT_CANDIDATES + SERIF_FONT_CANDIDATES + CJK_FONT_CANDIDATES
    return first_existing(cand)


def fallback_candidates(primary, default_font=None, bold=False, italic=False):
    variant = BOLD_ITALIC_LATIN_CANDIDATES if bold and italic else (BOLD_LATIN_CANDIDATES if bold else (ITALIC_LATIN_CANDIDATES if italic else []))
    cands = []
    for p in [primary, default_font] + variant + _matplotlib_dejavu_paths() + SYMBOL_FONT_CANDIDATES + LATIN_FONT_CANDIDATES + SERIF_FONT_CANDIDATES + CJK_FONT_CANDIDATES:
        if p and p not in cands and is_usable_font_path(p):
            cands.append(p)
    return cands


_cmap_cache = {}
_font_cache = {}
_fonttools_unavailable = False


def font_codepoints(path):
    global _fonttools_unavailable
    if path in _cmap_cache:
        return _cmap_cache[path]
    cmap = None
    if not _fonttools_unavailable:
        try:
            from fontTools.ttLib import TTFont
            try:
                tt = TTFont(path, fontNumber=0, lazy=True)
            except Exception:
                tt = TTFont(path, lazy=True)
            cmap = set()
            try:
                cmap_table = tt["cmap"]
            except Exception:
                cmap_table = getattr(tt, "cmap", None)
            if cmap_table is not None:
                for table in getattr(cmap_table, "tables", []) or []:
                    try:
                        cmap.update(table.cmap.keys())
                    except Exception:
                        pass
            tt.close()
        except Exception:
            _fonttools_unavailable = True
            cmap = None
    _cmap_cache[path] = cmap
    return cmap


def is_cjk_font_path(path):
    p = str(path).lower()
    return any(tag in p for tag in ("cjk", "msyh", "simhei", "simsun", "simfang", "simkai", "pingfang", "heiti", "droidsansfallback", "wqy", "noto sans sc"))


def glyph_ok(path, ch):
    if ch.isspace():
        return True
    cmap = font_codepoints(path)
    if cmap is None:
        # heuristic when fontTools is not installed: CJK glyphs need a CJK font;
        # non-CJK symbols/prefer non-CJK fonts that usually include symbol ranges
        if has_cjk(ch):
            return is_cjk_font_path(path)
        return not is_cjk_font_path(path)
    return ord(ch) in cmap or (ord(ch) in (0xFE0F, 0x200D))


def get_font(path, size, bold=False):
    key = (str(path) if path else None, int(round(size)))
    if key in _font_cache:
        return _font_cache[key]
    font = try_load(path, size)
    if font is None:
        for name in ("DejaVuSans.ttf", "arial.ttf"):
            font = try_load(name, size)
            if font is not None:
                break
    if font is None:
        font = ImageFont.load_default()
    _font_cache[key] = font
    return font


def build_segments(text, size, primary, fallbacks, bold=False, italic=False):
    """Split text into runs sharing a font that contains each glyph."""
    path_list = [primary] + [p for p in fallbacks if p != primary]
    segs = []
    for ch in text:
        chosen = None
        for p in path_list:
            if p is None:
                continue
            if glyph_ok(p, ch):
                chosen = p
                break
        if chosen is None:
            chosen = primary
        if segs and segs[-1]["path"] == chosen:
            segs[-1]["text"] += ch
        else:
            segs.append({"text": ch, "path": chosen})
    for s in segs:
        s["font"] = get_font(s["path"], size, bold=bold)
        s["bold"] = bool(bold)
        s["italic"] = bool(italic)
    return segs


def measure_segments(draw, segs):
    total_w = 0.0
    ascent = 0
    descent = 0
    for s in segs:
        try:
            w = draw.textlength(s["text"], font=s["font"])
        except Exception:
            w = s["font"].getlength(s["text"]) if hasattr(s["font"], "getlength") else 0
        total_w += w
        try:
            a, d = s["font"].getmetrics()
            ascent = max(ascent, a)
            descent = max(descent, d)
        except Exception:
            bb = draw.textbbox((0, 0), s["text"], font=s["font"])
            ascent = max(ascent, bb[3])
    return total_w, ascent, descent


def parse_bbox(v, image_size):
    W, H = image_size
    if isinstance(v, dict):
        lower = {str(k).lower(): val for k, val in v.items()}
        if all(k in lower for k in ("x0", "y0", "x1", "y1")):
            x0, y0, x1, y1 = lower["x0"], lower["y0"], lower["x1"], lower["y1"]
        elif all(k in lower for k in ("x", "y", "width", "height")):
            x0, y0 = lower["x"], lower["y"]
            x1, y1 = x0 + lower["width"], y0 + lower["height"]
        elif all(k in lower for k in ("x", "y", "w", "h")):
            x0, y0 = lower["x"], lower["y"]
            x1, y1 = x0 + lower["w"], y0 + lower["h"]
        else:
            raise ValueError(f"unsupported bbox dict: {v}")
    else:
        x0, y0, x1, y1 = v
    x0, x1 = sorted((float(x0), float(x1)))
    y0, y1 = sorted((float(y0), float(y1)))
    x0 = max(0, min(W - 1, int(round(x0))))
    y0 = max(0, min(H - 1, int(round(y0))))
    x1 = max(x0 + 1, min(W, int(round(x1))))
    y1 = max(y0 + 1, min(H, int(round(y1))))
    return [x0, y0, x1, y1]


def sample_ring_color(img, bbox, ring=4):
    x0, y0, x1, y1 = bbox
    W, H = img.size
    pts = []
    xs = range(max(0, x0 - ring), min(W, x1 + ring))
    ys = range(max(0, y0 - ring), min(H, y1 + ring))
    for x in xs:
        for y in (y0 - ring, y0 - ring // 2, y1 + ring // 2, y1 + ring):
            if 0 <= y < H:
                pts.append(img.getpixel((x, y)))
    for y in ys:
        for x in (x0 - ring, x0 - ring // 2, x1 + ring // 2, x1 + ring):
            if 0 <= x < W:
                pts.append(img.getpixel((x, y)))
    if not pts:
        return (255, 255, 255)
    n = len(pts)
    chans = []
    for ci in range(len(pts[0])):
        vals = sorted(p[ci] for p in pts)
        chans.append(vals[n // 2])
    return tuple(chans)


def sample_text_color(img, bbox, bg):
    x0, y0, x1, y1 = bbox
    crop = img.crop((x0, y0, x1, y1)).convert("RGB")
    if hasattr(crop, "get_flattened_data"):
        pixels = list(crop.get_flattened_data())
    else:
        pixels = list(crop.getdata())
    if not pixels:
        return (0, 0, 0)
    bg_rgb = tuple(bg[:3])
    scored = []
    for p in pixels:
        d = sum((p[i] - bg_rgb[i]) ** 2 for i in range(3))
        scored.append((d, p))
    scored.sort(key=lambda t: t[0], reverse=True)
    max_d = scored[0][0]
    if max_d < 400:
        return (0, 0, 0)
    core = [p for d, p in scored if d >= 0.70 * max_d]
    if len(core) < 5:
        core = [p for _, p in scored[:5]]
    n = len(core)
    chans = []
    for ci in range(3):
        vals = sorted(p[ci] for p in core)
        chans.append(vals[n // 2])
    return tuple(chans)


def ring_background_stats(img, bbox, ring=6):
    """Measure color variation around a label to choose solid fill vs inpaint."""
    import statistics
    x0, y0, x1, y1 = bbox
    W, H = img.size
    rgb = img.convert("RGB")
    pts = []
    for x in range(max(0, x0 - ring), min(W, x1 + ring)):
        for y in (y0 - ring, y0 - max(1, ring // 2), y1 + max(1, ring // 2), y1 + ring):
            if 0 <= y < H:
                pts.append(rgb.getpixel((x, y)))
    for y in range(max(0, y0 - ring), min(H, y1 + ring)):
        for x in (x0 - ring, x0 - max(1, ring // 2), x1 + max(1, ring // 2), x1 + ring):
            if 0 <= x < W:
                pts.append(rgb.getpixel((x, y)))
    if not pts:
        return {"samples": 0, "channel_std": 0.0, "luminance_range": 0.0, "complex": False}
    channel_std = max((statistics.pstdev(p[c] for p in pts) for c in range(3)), default=0.0)
    lums = [0.2126 * p[0] + 0.7152 * p[1] + 0.0722 * p[2] for p in pts]
    lum_range = max(lums) - min(lums)
    # A uniform white/colored ring stays solid; text, curves or gradients trigger inpaint.
    complex_bg = channel_std > 7.0 or lum_range > 42.0
    high_contrast = lum_range > 100.0
    return {
        "samples": len(pts),
        "channel_std": round(float(channel_std), 3),
        "luminance_range": round(float(lum_range), 3),
        "complex": bool(complex_bg),
        "high_contrast_edge": bool(high_contrast),
    }


def gradient_inpaint_background(img, bbox, ring=8):
    """Pure-Pillow fallback: interpolate colors from all four outside edges."""
    rgb = img.convert("RGB")
    x0, y0, x1, y1 = bbox
    W, H = rgb.size
    bw, bh = x1 - x0, y1 - y0
    out = Image.new("RGB", (bw, bh))
    px = out.load()

    def clamped_pixel(x, y):
        return rgb.getpixel((max(0, min(W - 1, x)), max(0, min(H - 1, y))))

    for yy in range(bh):
        fy = (yy + 0.5) / max(1, bh)
        for xx in range(bw):
            fx = (xx + 0.5) / max(1, bw)
            x, y = x0 + xx, y0 + yy
            top = clamped_pixel(x, y0 - ring)
            bottom = clamped_pixel(x, y1 + ring - 1)
            left = clamped_pixel(x0 - ring, y)
            right = clamped_pixel(x1 + ring - 1, y)
            vals = []
            for c in range(3):
                vertical = top[c] * (1.0 - fy) + bottom[c] * fy
                horizontal = left[c] * (1.0 - fx) + right[c] * fx
                vals.append(int(round(0.5 * vertical + 0.5 * horizontal)))
            px[xx, yy] = tuple(max(0, min(255, v)) for v in vals)
    return out, {"method": "four-edge-gradient", "iterations": 0}


def harmonic_inpaint_background(img, bbox, ring=8, max_dimension=320):
    """Inpaint only the bbox by iterative discrete Laplace diffusion from its ring.

    NumPy accelerates the solver. Large boxes are solved at reduced resolution
    and resized back; all pixels outside the requested bbox remain untouched.
    """
    try:
        import numpy as np
    except Exception:
        return gradient_inpaint_background(img, bbox, ring=ring)

    rgb = img.convert("RGB")
    x0, y0, x1, y1 = bbox
    W, H = rgb.size
    ex0, ey0 = max(0, x0 - ring), max(0, y0 - ring)
    ex1, ey1 = min(W, x1 + ring), min(H, y1 + ring)
    crop = rgb.crop((ex0, ey0, ex1, ey1))
    ew, eh = crop.size
    inner = [x0 - ex0, y0 - ey0, x1 - ex0, y1 - ey0]
    if ew < 1 or eh < 1 or inner[2] <= inner[0] or inner[3] <= inner[1]:
        return rgb.crop((x0, y0, x1, y1)), {"method": "harmonic", "iterations": 0, "warning": "empty inpaint region"}

    scale = min(1.0, float(max_dimension) / max(ew, eh))
    work_img = crop
    if scale < 1.0:
        sw, sh = max(2, int(round(ew * scale))), max(2, int(round(eh * scale)))
        work_img = crop.resize((sw, sh), Image.BILINEAR)
        si = [
            max(0, min(sw - 1, int(round(inner[0] * scale)))),
            max(0, min(sh - 1, int(round(inner[1] * scale)))),
            max(1, min(sw, int(round(inner[2] * scale)))),
            max(1, min(sh, int(round(inner[3] * scale)))),
        ]
    else:
        sw, sh = ew, eh
        si = inner
    arr = np.asarray(work_img).astype(np.float32)
    mask = np.zeros((sh, sw), dtype=bool)
    mask[si[1]:si[3], si[0]:si[2]] = True
    known = arr[~mask]
    fill = np.median(known, axis=0) if known.size else np.array([255, 255, 255], dtype=np.float32)
    work = arr.copy()
    work[mask] = fill
    fixed = arr.copy()
    ih, iw = si[3] - si[1], si[2] - si[0]
    max_iter = min(2400, max(160, 4 * (iw + ih)))
    min_iter = min(max_iter, max(60, iw + ih))
    iterations = 0
    for it in range(max_iter):
        total = np.zeros_like(work)
        count = np.zeros((sh, sw, 1), dtype=np.float32)
        total[1:, :, :] += work[:-1, :, :]
        count[1:, :, :] += 1
        total[:-1, :, :] += work[1:, :, :]
        count[:-1, :, :] += 1
        total[:, 1:, :] += work[:, :-1, :]
        count[:, 1:, :] += 1
        total[:, :-1, :] += work[:, 1:, :]
        count[:, :-1, :] += 1
        avg = total / np.maximum(count, 1.0)
        delta = float(np.abs(avg[mask] - work[mask]).max()) if mask.any() else 0.0
        work[mask] = avg[mask]
        work[~mask] = fixed[~mask]
        iterations = it + 1
        if it + 1 >= min_iter and delta < 0.02:
            break
    solved = Image.fromarray(np.clip(work, 0, 255).astype(np.uint8), "RGB")
    if scale < 1.0:
        solved = solved.resize((ew, eh), Image.BICUBIC)
    patch_img = solved.crop(tuple(inner))
    return patch_img, {
        "method": "harmonic-laplace",
        "iterations": iterations,
        "solver_size": [sw, sh],
        "output_size": [x1 - x0, y1 - y0],
        "downscaled": bool(scale < 1.0),
    }


def flatten_lines(patch):
    inherited_font = patch.get("font") or patch.get("font_path") or patch.get("font_family")
    if patch.get("lines"):
        lines = []
        for ln in patch["lines"]:
            if isinstance(ln, str):
                ln = {"text": ln}
            elif isinstance(ln, dict):
                ln = dict(ln)
                if inherited_font and not any(ln.get(k) for k in ("font", "font_path", "font_family", "font_name")):
                    ln["font"] = inherited_font
            else:
                continue
            lines.append(ln)
        return lines
    if patch.get("blocks"):
        lines = []
        for blk in patch["blocks"]:
            fs = blk.get("font_px") or blk.get("font_size") or patch.get("font_size")
            lang = blk.get("lang")
            block_font = blk.get("font") or blk.get("font_path") or blk.get("font_family") or inherited_font
            for text in blk.get("lines", []):
                ln = {"text": text, "font_size": fs, "lang": lang, "line_height_px": blk.get("line_height_px")}
                if block_font:
                    ln["font"] = block_font
                lines.append(ln)
        return lines
    if patch.get("text"):
        ln = {"text": patch["text"], "font_size": patch.get("font_size")}
        if inherited_font:
            ln["font"] = inherited_font
        return [ln]
    return []


def draw_patch(base_img, patch, default_font, default_padding, default_line_spacing):
    x0, y0, x1, y1 = parse_bbox(patch.get("bbox"), base_img.size)
    bw, bh = x1 - x0, y1 - y0
    bg_spec = patch.get("background", "auto")
    bg = sample_ring_color(base_img.convert("RGB"), [x0, y0, x1, y1])
    bg_image = None
    bg_detail = {"method": "solid"}
    bg_stats = None
    if isinstance(bg_spec, str) and bg_spec.lower() in ("none", "transparent"):
        bg = None
        bg_detail = {"method": "transparent"}
    elif isinstance(bg_spec, str) and bg_spec.lower() in ("auto", "smart", "smart_auto"):
        bg_stats = ring_background_stats(base_img, [x0, y0, x1, y1])
        if bg_stats["complex"] and not bg_stats.get("high_contrast_edge"):
            if bg_stats["luminance_range"] < 60.0:
                bg_image, bg_detail = gradient_inpaint_background(base_img, [x0, y0, x1, y1])
                bg_detail["reason"] = "smooth low-contrast background"
            else:
                bg_image, bg_detail = harmonic_inpaint_background(base_img, [x0, y0, x1, y1])
                bg_detail["reason"] = "moderate-complexity background"
        else:
            bg_detail = {
                "method": "solid-auto",
                "reason": "high-contrast graphic near bbox; conservative fill avoids color bleeding"
                if bg_stats.get("high_contrast_edge") else "uniform background",
            }
    elif isinstance(bg_spec, str) and bg_spec.lower() in ("inpaint", "harmonic", "diffusion"):
        bg_stats = ring_background_stats(base_img, [x0, y0, x1, y1])
        bg_image, bg_detail = harmonic_inpaint_background(base_img, [x0, y0, x1, y1])
    elif isinstance(bg_spec, str) and bg_spec.lower() in ("gradient", "interpolate"):
        bg_stats = ring_background_stats(base_img, [x0, y0, x1, y1])
        bg_image, bg_detail = gradient_inpaint_background(base_img, [x0, y0, x1, y1])
    elif isinstance(bg_spec, (list, tuple)) and len(bg_spec) >= 3:
        bg = tuple(int(c) for c in bg_spec[:3])
        bg_detail = {"method": "explicit-solid"}
    # "solid" and unknown values retain the sampled solid-color behavior.

    color_spec = patch.get("text_color", patch.get("color", "auto"))
    if isinstance(color_spec, str) and color_spec.lower() == "auto":
        base_color = sample_text_color(base_img, [x0, y0, x1, y1], bg or (255, 255, 255))
    elif isinstance(color_spec, (list, tuple)) and len(color_spec) >= 3:
        base_color = tuple(int(c) for c in color_spec[:3])
    else:
        base_color = (0, 0, 0)

    layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    bg_draw = ImageDraw.Draw(layer)
    if bg_image is not None:
        layer.paste(bg_image.convert("RGBA"), (0, 0))
    elif bg is not None:
        bg_draw.rectangle([0, 0, bw, bh], fill=tuple(bg) + (255,))
    # Text is measured and rotated on a separate transparent layer. The sampled
    # background never rotates, and the final paste always stays inside bbox.
    text_layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(text_layer)

    lines = flatten_lines(patch)
    padding = float(patch.get("padding", default_padding))
    align = str(patch.get("align", "center")).lower()
    if align not in ("left", "center", "right"):
        align = "center"
    valign = str(patch.get("valign", "middle")).lower()
    if valign not in ("top", "middle", "bottom"):
        valign = "middle"
    spacing = float(patch.get("line_spacing", default_line_spacing))

    warnings = []

    def build_prepared(scale_factor):
        """Build every line at one shared scale, preserving language size ratios."""
        built = []
        for original_ln in lines:
            ln = dict(original_ln)
            if "bold" not in ln and patch.get("bold") is not None:
                ln["bold"] = patch.get("bold")
            if "italic" not in ln and patch.get("italic") is not None:
                ln["italic"] = patch.get("italic")
            text = str(ln.get("text", ""))
            if text == "":
                built.append({"text": "", "segments": [], "size": 0, "requested_size": 0, "height": 0, "line_height": 0, "fonts": []})
                continue
            bold, italic = font_request_style(ln)
            primary = resolve_primary_font(ln, default_font)
            fallbacks = fallback_candidates(primary, default_font, bold=bold, italic=italic)
            requested_size = ln.get("font_size") or ln.get("font_px")
            if requested_size is None:
                requested_size = patch.get("font_size", max(8.0, bh * 0.45))
            requested_size = float(requested_size)
            size = max(5.0, requested_size * scale_factor)
            if ln.get("line_height_px"):
                lh = max(1.0, float(ln["line_height_px"]) * scale_factor)
            else:
                lh = size * spacing
            segs = build_segments(text, size, primary, fallbacks, bold=bold, italic=italic)
            tw, asc, desc = measure_segments(draw, segs)
            th = asc + desc
            lh = max(lh, th + 1)
            fonts_used = []
            for s in segs:
                name = os.path.basename(str(s["path"])) if s["path"] else "PIL-default"
                if name not in fonts_used:
                    fonts_used.append(name)
            built.append({
                "text": text,
                "segments": segs,
                "size": size,
                "requested_size": requested_size,
                "width": tw,
                "height": th,
                "ascent": asc,
                "line_height": lh,
                "fonts": fonts_used,
                "bold": bold,
                "italic": italic,
                "color": tuple(int(c) for c in (ln.get("color") or base_color)[:3]),
            })
        return built

    available_w = max(0.0, bw - 2 * padding)
    available_h = max(0.0, bh - 2 * padding)
    initial = build_prepared(1.0)
    initial_w = max((p["width"] for p in initial if p["segments"]), default=0.0)
    initial_h = sum(p["line_height"] for p in initial)
    width_scale = available_w / initial_w if initial_w > 0 else 1.0
    height_scale = available_h / initial_h if initial_h > 0 else 1.0
    target_scale = min(1.0, width_scale, height_scale)
    max_requested = max((p.get("requested_size", 0) for p in initial), default=0.0)
    min_font = float(patch.get("min_font_px", 5.0) or 5.0)
    min_scale = min(1.0, max(0.05, min_font / max_requested)) if max_requested > 0 else 1.0
    scale_factor = max(min_scale, target_scale) if target_scale < 1.0 else 1.0

    prepared = initial
    # Font rasterization rounds pixel sizes; iterate the shared scale to account
    # for real glyph metrics instead of independently shrinking individual lines.
    for _ in range(8):
        prepared = build_prepared(scale_factor)
        max_width = max((p["width"] for p in prepared if p["segments"]), default=0.0)
        total_h = sum(p["line_height"] for p in prepared)
        if max_width <= available_w + 0.5 and total_h <= available_h + 0.5:
            break
        factors = []
        if max_width > available_w + 0.5 and max_width > 0:
            factors.append(available_w / max_width)
        if total_h > available_h + 0.5 and total_h > 0:
            factors.append(available_h / total_h)
        factor = min(factors) if factors else 0.95
        next_scale = scale_factor * min(0.98, factor)
        if next_scale >= scale_factor:
            next_scale = scale_factor * 0.95
        if next_scale < min_scale:
            if abs(scale_factor - min_scale) < 1e-9:
                break
            next_scale = min_scale
        scale_factor = next_scale

    max_width = max((p["width"] for p in prepared if p["segments"]), default=0.0)
    total_h = sum(p["line_height"] for p in prepared)
    overflow_width = max(0.0, max_width - available_w)
    overflow_height = max(0.0, total_h - available_h)
    fits = available_w > 0 and available_h > 0 and overflow_width <= 0.5 and overflow_height <= 0.5
    if scale_factor < 0.999:
        warnings.append(f"uniformly scaled all label lines by {scale_factor:.3f} while preserving their font-size ratios")
    if not fits:
        warnings.append(
            f"label does not fit at minimum scale {min_scale:.3f}: "
            f"width overflow {overflow_width:.1f}px, height overflow {overflow_height:.1f}px; "
            "expand/replan the bbox instead of delivering clipped text"
        )
    elif total_h > available_h + 1e-6:
        warnings.append("text block is at the available-height boundary; inspect line spacing visually")
    if valign == "top":
        y_cursor = padding
    elif valign == "bottom":
        y_cursor = bh - padding - total_h
    else:
        y_cursor = (bh - total_h) / 2.0

    used_fonts = set()
    for p in prepared:
        if not p["segments"]:
            y_cursor += p["line_height"]
            continue
        used_fonts.update(p["fonts"])
        if align == "left":
            x_start = padding
        elif align == "right":
            x_start = bw - padding - p["width"]
        else:
            x_start = (bw - p["width"]) / 2.0
        baseline = y_cursor + (p["line_height"] - p["height"]) / 2.0 + p["ascent"]
        x = x_start
        for s in p["segments"]:
            try:
                draw.text((x, baseline), s["text"], font=s["font"], fill=p["color"] + (255,), anchor="ls")
                w = draw.textlength(s["text"], font=s["font"])
            except Exception:
                try:
                    w = draw.textlength(s["text"], font=s["font"])
                except Exception:
                    w = s["font"].getlength(s["text"])
                try:
                    draw.text((x, y_cursor), s["text"], font=s["font"], fill=p["color"] + (255,))
                except Exception:
                    pass
            x += w
        y_cursor += p["line_height"]

    rotation = float(patch.get("rotation", patch.get("angle", 0)) or 0)
    rotation_clipped = False
    if rotation % 360 != 0:
        # Detect text clipping without ever expanding the edited image region.
        expanded_alpha = text_layer.getchannel("A").rotate(rotation, resample=Image.BICUBIC, expand=True)
        content_box = expanded_alpha.getbbox()
        if content_box:
            off_x = (bw - expanded_alpha.width) / 2.0
            off_y = (bh - expanded_alpha.height) / 2.0
            rotated_content = [
                off_x + content_box[0], off_y + content_box[1],
                off_x + content_box[2], off_y + content_box[3],
            ]
            rotation_clipped = (
                rotated_content[0] < -0.5 or rotated_content[1] < -0.5
                or rotated_content[2] > bw + 0.5 or rotated_content[3] > bh + 0.5
            )
        text_layer = text_layer.rotate(rotation, resample=Image.BICUBIC, expand=False)
        if rotation_clipped:
            fits = False
            warnings.append("rotated text would extend beyond the requested bbox; enlarge/replan the label box")
    layer.alpha_composite(text_layer, (0, 0))
    ox, oy = x0, y0
    paste_box = [x0, y0, x1, y1]

    base_rgba = base_img.convert("RGBA")
    src_box = [0, 0, layer.width, layer.height]
    dx, dy = ox, oy
    if dx < 0:
        src_box[0] = -dx
        dx = 0
    if dy < 0:
        src_box[1] = -dy
        dy = 0
    if dx + (src_box[2] - src_box[0]) > base_rgba.width:
        src_box[2] = src_box[0] + (base_rgba.width - dx)
    if dy + (src_box[3] - src_box[1]) > base_rgba.height:
        src_box[3] = src_box[1] + (base_rgba.height - dy)
    if src_box[2] > src_box[0] and src_box[3] > src_box[1] and dx < base_rgba.width and dy < base_rgba.height:
        base_rgba.alpha_composite(layer.crop(tuple(src_box)), dest=(dx, dy))

    return base_rgba, {
        "id": patch.get("id"),
        "bbox_requested": [x0, y0, x1, y1],
        "bbox_modified": paste_box,
        "fits": bool(fits),
        "scale_factor": round(float(scale_factor), 5),
        "content_width_px": round(float(max_width), 3),
        "content_height_px": round(float(total_h), 3),
        "overflow": {
            "width_px": round(float(overflow_width), 3),
            "height_px": round(float(overflow_height), 3),
            "rotation_clipped": bool(rotation_clipped),
        },
        "background_rgb": list(bg) if bg else None,
        "background_detail": bg_detail,
        "background_ring_stats": bg_stats,
        "text_color_rgb": list(base_color),
        "fonts": sorted(used_fonts),
        "lines": [{"text": p["text"], "requested_font_px": round(p.get("requested_size", 0), 2), "font_px": round(p["size"], 2), "line_height_px": round(p["line_height"], 2), "fonts": p["fonts"], "bold": p.get("bold", False), "italic": p.get("italic", False)} for p in prepared if p["text"]],
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, help="Original image path")
    ap.add_argument("--plan", required=True, help="Patch plan JSON or plan_layout.py output")
    ap.add_argument("--out", required=True, help="Output image path")
    ap.add_argument("--summary-out", default=None, help="Write machine-readable compositing diagnostics JSON")
    ap.add_argument("--font", default=None, help="Default font file path")
    ap.add_argument("--padding", type=float, default=4.0)
    ap.add_argument("--line-spacing", type=float, default=1.25)
    ap.add_argument("--background", choices=["auto", "solid", "inpaint", "gradient", "transparent"], default=None,
                    help="Override background handling for every patch (default: patch-specific auto)")
    args = ap.parse_args()

    img = Image.open(args.image)
    original_mode = img.mode
    original_size = img.size
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    patches = plan.get("patches") if isinstance(plan, dict) else plan
    if isinstance(plan, dict) and patches is None and isinstance(plan.get("labels"), list):
        patches = []
        for lab in plan["labels"]:
            if not isinstance(lab, dict):
                continue
            avail = lab.get("available") or {}
            bbox = lab.get("bbox") or avail.get("bbox")
            if bbox is None:
                continue
            patches.append({
                "id": lab.get("id"),
                "bbox": bbox,
                "align": lab.get("align", "center"),
                "valign": lab.get("valign", "middle"),
                "line_spacing": lab.get("line_spacing", args.line_spacing),
                "font": lab.get("font"),
                "min_font_px": lab.get("min_font_px"),
                "bold": lab.get("bold", False),
                "italic": lab.get("italic", False),
                "blocks": lab.get("blocks", []),
            })
    if not isinstance(patches, list):
        print(json.dumps({"error": "plan must contain a 'patches' list or be plan_layout.py output"}, ensure_ascii=False))
        return 2

    current = img.convert("RGBA") if original_mode == "RGBA" else img.convert("RGB")
    reports = []
    for patch in patches:
        if args.background:
            patch = dict(patch)
            patch["background"] = args.background
        current, rep = draw_patch(current, patch, args.font, args.padding, args.line_spacing)
        reports.append(rep)

    out_img = current.convert(original_mode) if original_mode in ("RGB", "RGBA", "L", "P") else current.convert("RGB")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    save_kwargs = {}
    try:
        dpi = img.info.get("dpi")
        if dpi:
            save_kwargs["dpi"] = dpi
    except Exception:
        pass
    if out_path.suffix.lower() in (".jpg", ".jpeg"):
        out_img.convert("RGB").save(out_path, quality=95, **save_kwargs)
    else:
        out_img.save(out_path, **save_kwargs)

    summary = {
        "image": str(Path(args.image).resolve()),
        "output": str(out_path.resolve()),
        "original_size": list(original_size),
        "output_size": list(out_img.size),
        "all_passed": bool(reports) and all(bool(rep.get("fits")) for rep in reports),
        "failed_patches": [rep.get("id") for rep in reports if not rep.get("fits")],
        "patches": reports,
    }
    if args.summary_out:
        summary_path = Path(args.summary_out)
        summary_path.parent.mkdir(parents=True, exist_ok=True)
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["all_passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
