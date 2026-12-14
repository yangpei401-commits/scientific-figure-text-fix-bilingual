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
      "background": "auto" | [r,g,b] | "transparent",
      "text_color": "auto" | [r,g,b],
      "align": "center" | "left" | "right",
      "valign": "middle" | "top" | "bottom",
      "line_spacing": 1.25,
      "padding": 4,
      "rotation": 0,
      "lines": [
        {"text": "exact text", "font_size": 24, "font_path": null, "lang": "zh", "bold": false}
      ]
    }
  ]
}
A patch may instead contain "blocks" from plan_layout.py; plan_layout.py output
({"labels": [...]}) is also accepted directly.
"""
from __future__ import annotations

import argparse
import json
import os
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
    """Choose the primary font before per-character fallback."""
    text = line.get("text", "")
    explicit = line.get("font_path") or line.get("font")
    if explicit and is_usable_font_path(str(explicit)):
        return str(explicit)
    cjk = has_cjk(text) or str(line.get("lang", "")).lower() in ("zh", "bilingual")
    style = str(line.get("font_style") or "").lower()
    base = [default_font] if default_font else []
    if "serif" in style:
        cand = base + (CJK_FONT_CANDIDATES if cjk else SERIF_FONT_CANDIDATES + CJK_FONT_CANDIDATES)
    elif line.get("bold"):
        cand = base + (BOLD_CJK_CANDIDATES + CJK_FONT_CANDIDATES if cjk else BOLD_LATIN_CANDIDATES + LATIN_FONT_CANDIDATES + CJK_FONT_CANDIDATES)
    else:
        cand = base + (CJK_FONT_CANDIDATES + LATIN_FONT_CANDIDATES if cjk else LATIN_FONT_CANDIDATES + SERIF_FONT_CANDIDATES + CJK_FONT_CANDIDATES)
    return first_existing(cand)


def fallback_candidates(primary, default_font=None):
    cands = []
    for p in [primary, default_font] + _matplotlib_dejavu_paths() + SYMBOL_FONT_CANDIDATES + LATIN_FONT_CANDIDATES + SERIF_FONT_CANDIDATES + CJK_FONT_CANDIDATES:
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
        # heuristic when fontTools is not installed
        if has_cjk(ch):
            return is_cjk_font_path(path)
        return not is_cjk_font_path(path) or True
    return ord(ch) in cmap or (len(ch) == 1 and ord(ch) in (0xFE0F, 0x200D))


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


def build_segments(text, size, primary, fallbacks, bold=False):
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


def flatten_lines(patch):
    if patch.get("lines"):
        lines = []
        for ln in patch["lines"]:
            if isinstance(ln, str):
                lines.append({"text": ln})
            elif isinstance(ln, dict):
                lines.append(dict(ln))
        return lines
    if patch.get("blocks"):
        lines = []
        for blk in patch["blocks"]:
            fs = blk.get("font_px") or blk.get("font_size") or patch.get("font_size")
            lang = blk.get("lang")
            for text in blk.get("lines", []):
                lines.append({"text": text, "font_size": fs, "lang": lang, "line_height_px": blk.get("line_height_px")})
        return lines
    if patch.get("text"):
        return [{"text": patch["text"], "font_size": patch.get("font_size")}]
    return []


def draw_patch(base_img, patch, default_font, default_padding, default_line_spacing):
    x0, y0, x1, y1 = parse_bbox(patch.get("bbox"), base_img.size)
    bw, bh = x1 - x0, y1 - y0
    bg_spec = patch.get("background", "auto")
    if isinstance(bg_spec, str) and bg_spec.lower() in ("none", "transparent"):
        bg = None
    elif isinstance(bg_spec, str) and bg_spec.lower() == "auto":
        bg = sample_ring_color(base_img.convert("RGB"), [x0, y0, x1, y1])
    elif isinstance(bg_spec, (list, tuple)) and len(bg_spec) >= 3:
        bg = tuple(int(c) for c in bg_spec[:3])
    else:
        bg = sample_ring_color(base_img.convert("RGB"), [x0, y0, x1, y1])

    color_spec = patch.get("text_color", patch.get("color", "auto"))
    if isinstance(color_spec, str) and color_spec.lower() == "auto":
        base_color = sample_text_color(base_img, [x0, y0, x1, y1], bg or (255, 255, 255))
    elif isinstance(color_spec, (list, tuple)) and len(color_spec) >= 3:
        base_color = tuple(int(c) for c in color_spec[:3])
    else:
        base_color = (0, 0, 0)

    layer = Image.new("RGBA", (bw, bh), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    if bg is not None:
        draw.rectangle([0, 0, bw, bh], fill=tuple(bg) + (255,))

    lines = flatten_lines(patch)
    padding = float(patch.get("padding", default_padding))
    align = str(patch.get("align", "center")).lower()
    if align not in ("left", "center", "right"):
        align = "center"
    valign = str(patch.get("valign", "middle")).lower()
    if valign not in ("top", "middle", "bottom"):
        valign = "middle"
    spacing = float(patch.get("line_spacing", default_line_spacing))

    prepared = []
    warnings = []
    for ln in lines:
        text = str(ln.get("text", ""))
        if text == "":
            prepared.append({"text": "", "segments": [], "size": 0, "height": 0, "line_height": 0, "fonts": []})
            continue
        primary = resolve_primary_font(ln, default_font)
        fallbacks = fallback_candidates(primary, default_font)
        size = ln.get("font_size") or ln.get("font_px")
        if size is None:
            size = patch.get("font_size", max(8.0, bh * 0.45))
        size = float(size)
        requested_size = size
        lh = float(ln["line_height_px"]) if ln.get("line_height_px") else size * spacing
        segs = build_segments(text, size, primary, fallbacks, bold=bool(ln.get("bold")))
        tw, asc, desc = measure_segments(draw, segs)
        shrink_iters = 0
        while tw > bw - 2 * padding and size > 5 and shrink_iters < 80:
            size -= 1
            if not ln.get("line_height_px"):
                lh = size * spacing
            else:
                lh = min(lh, size * spacing)
            segs = build_segments(text, size, primary, fallbacks, bold=bool(ln.get("bold")))
            tw, asc, desc = measure_segments(draw, segs)
            shrink_iters += 1
        if size < requested_size - 0.01:
            warnings.append(f"shrunk '{text[:24]}' from {requested_size:.1f}px to {size:.1f}px to fit width {bw}px")
        th = asc + desc
        lh = max(lh, th + 1)
        fonts_used = []
        for s in segs:
            name = os.path.basename(str(s["path"])) if s["path"] else "PIL-default"
            if name not in fonts_used:
                fonts_used.append(name)
        prepared.append({
            "text": text,
            "segments": segs,
            "size": size,
            "width": tw,
            "height": th,
            "ascent": asc,
            "line_height": lh,
            "fonts": fonts_used,
            "color": tuple(int(c) for c in (ln.get("color") or base_color)[:3]),
        })

    total_h = sum(p["line_height"] for p in prepared)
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
    if rotation % 360 != 0:
        layer = layer.rotate(rotation, resample=Image.BICUBIC, expand=True)
        ox = int(round(x0 + bw / 2.0 - layer.width / 2.0))
        oy = int(round(y0 + bh / 2.0 - layer.height / 2.0))
        paste_box = [ox, oy, ox + layer.width, oy + layer.height]
    else:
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
        "background_rgb": list(bg) if bg else None,
        "text_color_rgb": list(base_color),
        "fonts": sorted(used_fonts),
        "lines": [{"text": p["text"], "font_px": round(p["size"], 2), "line_height_px": round(p["line_height"], 2), "fonts": p["fonts"]} for p in prepared if p["text"]],
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, help="Original image path")
    ap.add_argument("--plan", required=True, help="Patch plan JSON or plan_layout.py output")
    ap.add_argument("--out", required=True, help="Output image path")
    ap.add_argument("--font", default=None, help="Default font file path")
    ap.add_argument("--padding", type=float, default=4.0)
    ap.add_argument("--line-spacing", type=float, default=1.25)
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
                "blocks": lab.get("blocks", []),
            })
    if not isinstance(patches, list):
        print(json.dumps({"error": "plan must contain a 'patches' list or be plan_layout.py output"}, ensure_ascii=False))
        return 2

    current = img.convert("RGBA") if original_mode == "RGBA" else img.convert("RGB")
    reports = []
    for patch in patches:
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
        "patches": reports,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
