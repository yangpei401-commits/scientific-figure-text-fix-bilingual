#!/usr/bin/env python3
"""Estimate font size and line breaks for scientific-figure labels.

Standard library only. The width model is an em-width approximation suitable for
planning; final rendering must be visually verified. Supports zh, en and
bilingual labels.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
import unicodedata
from pathlib import Path

try:  # make Unicode output safe on Windows consoles
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

CJK_PUNCT_CLOSE = set("，。、；：？！）》】」』”’％‰") | {",", ".", ";", ":", "!", "?", ")", "]", "}"}
CJK_PUNCT_OPEN = set("（《【「『“‘") | {"(", "[", "{"}
OPERATORS = {"×", "±", "−", "+", "=", "<", ">", "≤", "≥", "≈", "~", "/", "·", "±", "-", "–", "—"}
UNIT_RE = re.compile(
    r"^(?:[°º%‰µμ]?[A-Za-zμµΩÅ]+[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]*)(?:[·/ ]?[A-Za-zμµΩÅ]+[⁻⁰¹²³⁴⁵⁶⁷⁸⁹]*)*$"
)
NUMBER_RE = re.compile(r"^[+-]?\d+(?:[.,]\d+)?$")


def is_cjk(ch: str) -> bool:
    if not ch:
        return False
    if unicodedata.east_asian_width(ch) in ("W", "F"):
        return True
    cp = ord(ch)
    return 0x4E00 <= cp <= 0x9FFF or 0x3400 <= cp <= 0x4DBF or 0x3040 <= cp <= 0x30FF or 0xAC00 <= cp <= 0xD7AF


def char_em(ch: str) -> float:
    if ch == "\u00a0":
        ch = " "
    if ch == " ":
        return 0.28
    if is_cjk(ch):
        return 1.0
    code = ord(ch)
    if 0x2070 <= code <= 0x209F:  # superscripts / subscripts
        return 0.38
    if ch in "ilI.,:;|!'`":
        return 0.28
    if ch in "mwMW":
        return 0.82
    if ch in "()[]{}":
        return 0.36
    if ch in "°±×−+=<>≈·/–—":
        return 0.55
    if ch.isupper():
        return 0.66
    if ch.islower():
        return 0.52
    if ch.isdigit():
        return 0.56
    return 0.58


def text_width(text: str, font_px: float) -> float:
    return sum(char_em(c) for c in text) * font_px


def tokenize(text: str):
    """Split into (text, pre_space) unbreakable atoms."""
    text = (text or "").replace("\r\n", "\n").replace("\n", " ").replace("\u00a0", " ").strip()
    raw = []  # (atom, pre_space)
    pending_open = ""
    buf = ""
    pre_space = False

    def flush():
        nonlocal buf, pending_open, pre_space
        if buf:
            raw.append((pending_open + buf, pre_space))
            pending_open = ""
            buf = ""
            pre_space = False

    for ch in text:
        if ch == " ":
            flush()
            pre_space = True
            continue
        if ch in CJK_PUNCT_OPEN:
            flush()
            pending_open += ch
            continue
        if ch in CJK_PUNCT_CLOSE:
            if buf:
                buf += ch
                flush()
            elif raw:
                prev, ps = raw[-1]
                raw[-1] = (prev + ch, ps)
            else:
                pending_open += ch
            continue
        if is_cjk(ch):
            flush()
            raw.append((pending_open + ch, pre_space))
            pending_open = ""
            pre_space = False
            continue
        if not buf:
            buf = ch
            # keep pre_space from before the run
        else:
            buf += ch
    flush()
    if pending_open:
        if raw:
            prev, ps = raw[-1]
            raw[-1] = (prev + pending_open, ps)
        else:
            raw.append((pending_open, False))

    # post-merge: numbers + units, operators between atoms, compound operators
    merged = []
    i = 0
    while i < len(raw):
        atom, ps = raw[i]
        # merge operator chains left-to-right with previous and next atom
        if atom in OPERATORS and merged and i + 1 < len(raw):
            prev, pps = merged.pop()
            nxt, nps = raw[i + 1]
            merged.append((prev + " " + atom + " " + nxt, pps))
            i += 2
            continue
        if merged:
            prev, pps = merged[-1]
            # number followed by unit-like atom, or unit preceded by number
            if NUMBER_RE.match(prev.strip()) and (atom.startswith(("°", "%", "‰")) or UNIT_RE.match(atom)):
                merged[-1] = (prev + " " + atom, pps)
                i += 1
                continue
            # avoid an operator dangling at the end of previous atom
        merged.append((atom, ps))
        i += 1
    return merged


def line_width(atoms, start, end, font_px):
    total = 0.0
    for idx in range(start, end):
        atom, ps = atoms[idx]
        if idx > start and ps:
            total += 0.28 * font_px
        total += text_width(atom, font_px)
    return total


def wrap_atoms(atoms, max_width, font_px, max_lines=6):
    """Return (lines, line_count) or None if it cannot fit within max_lines."""
    n = len(atoms)
    if n == 0:
        return ["", ], 1
    # prefix sums for fast line widths
    atom_w = [text_width(a, font_px) for a, _ in atoms]
    space_w = [0.28 * font_px if ps else 0.0 for _, ps in atoms]
    pref_atom = [0.0]
    pref_space = [0.0]
    for w in atom_w:
        pref_atom.append(pref_atom[-1] + w)
    for w in space_w:
        pref_space.append(pref_space[-1] + w)

    def width(i, j):
        # atoms i..j-1; spaces before atoms i+1..j-1 count
        w = pref_atom[j] - pref_atom[i]
        if j - 1 >= i + 1:
            w += pref_space[j] - pref_space[i + 1]
        return w

    INF = float("inf")
    for n_lines in range(1, max_lines + 1):
        # dp[k][j]: min cost to lay out first j atoms using k lines
        dp = [[INF] * (n + 1) for _ in range(n_lines + 1)]
        prev = [[-1] * (n + 1) for _ in range(n_lines + 1)]
        dp[0][0] = 0.0
        for k in range(1, n_lines + 1):
            for j in range(1, n + 1):
                for i in range(k - 1, j):
                    if dp[k - 1][i] == INF:
                        continue
                    w = width(i, j)
                    if w > max_width + 1e-6:
                        continue
                    slack = max(0.0, max_width - w)
                    # prefer balanced lines; penalize very short last line only mildly
                    cost = slack * slack
                    if j == n and k > 1 and w < 0.25 * max_width:
                        cost += (0.25 * max_width - w) ** 2 * 2
                    cand = dp[k - 1][i] + cost
                    if cand < dp[k][j]:
                        dp[k][j] = cand
                        prev[k][j] = i
        if dp[n_lines][n] < INF:
            # reconstruct
            lines_idx = []
            j = n
            for k in range(n_lines, 0, -1):
                i = prev[k][j]
                lines_idx.append((i, j))
                j = i
            lines_idx.reverse()
            lines = []
            for i, j in lines_idx:
                parts = []
                for idx in range(i, j):
                    atom, ps = atoms[idx]
                    if idx > i and ps:
                        parts.append(" ")
                    parts.append(atom)
                lines.append("".join(parts))
            return lines, n_lines
    return None


def wrap_text(text, max_width, font_px, max_lines=6):
    atoms = tokenize(text)
    if not atoms:
        return [""], 1, 0.0
    res = wrap_atoms(atoms, max_width, font_px, max_lines=max_lines)
    if res is None:
        # Greedily wrap at max width to report the required space honestly.
        lines = []
        cur_atoms = []
        for atom, ps in atoms:
            trial = cur_atoms + [(atom, ps)]
            w = line_width(trial, 0, len(trial), font_px)
            if cur_atoms and w > max_width:
                lines.append(_join_atoms(cur_atoms))
                cur_atoms = [(atom, ps)]
            else:
                cur_atoms = trial
        if cur_atoms:
            lines.append(_join_atoms(cur_atoms))
        widths = []
        for l in lines:
            la = tokenize(l)
            widths.append(line_width(la, 0, len(la), font_px))
        return lines, len(lines), (max(widths) if widths else 0.0)
    lines, n = res
    widths = [text_width(l, font_px) for l in lines]
    return lines, n, max(widths) if widths else 0.0


def _join_atoms(atoms):
    parts = []
    for idx, (atom, ps) in enumerate(atoms):
        if idx > 0 and ps:
            parts.append(" ")
        parts.append(atom)
    return "".join(parts)


def to_px_size(value, dpi):
    """Parse a numeric size from number or string; convert pt -> px when marked."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, dict):
        for k in ("font_size_px", "font_size", "size_px", "size", "px", "pt", "value"):
            if k in value:
                v = value[k]
                if k == "pt":
                    try:
                        return float(v) * dpi / 72.0
                    except Exception:
                        return None
                r = to_px_size(v, dpi)
                if r is not None:
                    return r
        return None
    if isinstance(value, str):
        s = value.strip().lower()
        m = re.search(r"(\d+(?:\.\d+)?)\s*pt\b", s)
        if m:
            return float(m.group(1)) * dpi / 72.0
        m = re.search(r"(\d+(?:\.\d+)?)\s*px\b", s)
        if m:
            return float(m.group(1))
        m = re.search(r"(\d+(?:\.\d+)?)", s)
        if m:
            return float(m.group(1))
    return None


def parse_bbox(v):
    if isinstance(v, (list, tuple)) and len(v) == 4 and all(isinstance(x, (int, float)) for x in v):
        x0, y0, x1, y1 = v
        return abs(x1 - x0), abs(y1 - y0), [min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)]
    if isinstance(v, dict):
        lower = {str(k).lower(): val for k, val in v.items()}
        if all(k in lower for k in ("width", "height")):
            return float(lower["width"]), float(lower["height"]), None
        if all(k in lower for k in ("w", "h")):
            return float(lower["w"]), float(lower["h"]), None
    return None, None, None


def select_blocks(label, language, secondary_scale, order):
    """Return list of (lang, text, scale, warnings)."""
    warnings = []
    zh = label.get("zh")
    en = label.get("en")
    corrected = label.get("corrected")
    if language == "bilingual":
        blocks = []
        known = {"zh": zh, "en": en}
        ordered_langs = [lang for lang in order if known.get(lang)]
        for lang in order:
            if not known.get(lang):
                warnings.append(f"missing {lang} text for bilingual label {label.get('id')}")
        for idx, lang in enumerate(ordered_langs):
            # primary language keeps full size; secondary language is smaller
            blocks.append((lang, known[lang], 1.0 if idx == 0 else secondary_scale))
        if not blocks and corrected:
            blocks.append(("bilingual", corrected, 1.0))
        elif not blocks and label.get("original"):
            blocks.append(("bilingual", label["original"], 1.0))
            warnings.append("bilingual label has no zh/en pair; using single supplied text")
        return blocks, warnings
    if language == "zh":
        text = zh if zh else corrected
        if not text:
            warnings.append(f"no Chinese text found for label {label.get('id')}")
            text = label.get("original") or ""
        return [("zh", text, 1.0)], warnings
    if language == "en":
        text = en if en else corrected
        if not text:
            warnings.append(f"no English text found for label {label.get('id')}")
            text = label.get("original") or ""
        return [("en", text, 1.0)], warnings
    # unknown language: use corrected if available else original
    text = corrected or zh or en or label.get("original") or ""
    warnings.append(f"unknown target language; using single text for label {label.get('id')}")
    return [("default", text, 1.0)], warnings


def plan_label(label, language, defaults):
    lid = label.get("id", "L?")
    warnings = []
    w, h, bbox = parse_bbox(label.get("bbox"))
    if w is None:
        w = defaults["width"]
        h = defaults["height"]
        warnings.append(f"label {lid}: no bbox width/height; using defaults {w}x{h}px")
    w = float(w)
    h = float(h)

    base = None
    for key in ("base_font_px", "base_font", "font_size_px", "font_px", "font_size"):
        if key in label and label[key] is not None:
            base = to_px_size(label[key], defaults["dpi"])
            if base:
                break
    if base is None and label.get("font") is not None:
        base = to_px_size(label["font"], defaults["dpi"])
    if base is None:
        base = max(8.0, round(h * 0.55, 1))
        warnings.append(f"label {lid}: font size not supplied; estimated {base}px from box height")
    min_font = None
    for key in ("min_font_px", "min_font"):
        if label.get(key) is not None:
            min_font = to_px_size(label.get(key), defaults["dpi"])
            if min_font:
                break
    if min_font is None:
        min_font = defaults["min_font_px"] if defaults["min_font_px"] else max(8.0, base * 0.55)
    min_font = min(min_font, base)

    language_override = label.get("language") or label.get("output_language")
    use_language = language
    if language_override:
        from intake_case import normalize_language
        norm, _ = normalize_language(language_override)
        if norm != "unknown":
            use_language = norm

    order = defaults["bilingual_order"]
    blocks, bw = select_blocks(label, use_language, defaults["secondary_scale"], order)
    warnings.extend(bw)

    line_height = defaults["line_height"]
    max_lines = defaults["max_lines"]
    gap_between = 0.25  # em

    def layout_at(font_px):
        out_blocks = []
        total_h = 0.0
        max_w = 0.0
        fit = True
        for lang, text, scale in blocks:
            eff = font_px * scale
            lines, n_lines, max_line_w = wrap_text(text, w, eff, max_lines=max_lines)
            if n_lines > max_lines:
                fit = False
            # if a single atom exceeds width, mark not fit
            if max_line_w > w + 1e-6:
                fit = False
            b_h = n_lines * eff * line_height
            out_blocks.append({
                "lang": lang,
                "text": text,
                "font_px": round(eff, 2),
                "font_scale": scale,
                "line_height_px": round(eff * line_height, 2),
                "lines": lines,
                "width_px": round(max_line_w, 2),
                "height_px": round(b_h, 2),
            })
            total_h += b_h
            max_w = max(max_w, max_line_w)
        if len(blocks) > 1:
            total_h += (len(blocks) - 1) * gap_between * font_px
        if total_h > h + 1e-6:
            fit = False
        return fit, out_blocks, max_w, total_h

    chosen = None
    steps = max(1, int(math.floor((base - min_font) / 1.0)) + 1)
    for k in range(steps + 1):
        size = base - k * 1.0
        if size < min_font - 1e-6:
            break
        fit, out_blocks, max_w, total_h = layout_at(size)
        if fit:
            chosen = (size, out_blocks, max_w, total_h)
            break
    if chosen is None:
        fit, out_blocks, max_w, total_h = layout_at(min_font)
        chosen = (min_font, out_blocks, max_w, total_h)
        action = "expand_or_move"
        warnings.append(
            f"label {lid}: text does not fit in {w:.0f}x{h:.0f}px even at {min_font:.1f}px; "
            f"needs about {max_w:.0f}x{total_h:.0f}px or larger empty space / smaller font"
        )
    else:
        size, out_blocks, max_w, total_h = chosen
        if size < base - 1e-6:
            action = "shrink"
        else:
            action = "keep"

    size, out_blocks, max_w, total_h = chosen
    return {
        "id": lid,
        "language": use_language,
        "available": {"width": w, "height": h, "bbox": bbox},
        "base_font_px": round(base, 2),
        "min_font_px": round(min_font, 2),
        "chosen_font_px": round(size, 2),
        "fits": bool(fit),
        "action": action,
        "blocks": out_blocks,
        "total_width_px": round(max_w, 2),
        "total_height_px": round(total_h, 2),
        "line_spacing": line_height,
        "gap_between_blocks_em": gap_between,
        "align": label.get("align", "center"),
        "valign": label.get("valign", "middle"),
        "font": label.get("font"),
        "bold": label.get("bold", False),
        "italic": label.get("italic", False),
        "warnings": warnings,
    }


def merge_layout_input(brief_labels, layout_input):
    """Merge per-label overrides (bbox/width/height/font) into brief labels."""
    overrides = {}
    if not layout_input:
        return brief_labels
    if isinstance(layout_input, str):
        data = json.loads(Path(layout_input).read_text(encoding="utf-8"))
    else:
        data = layout_input
    items = []
    if isinstance(data, dict):
        if "labels" in data:
            items = data["labels"]
        elif "labels" not in data:
            # dict id -> override
            for k, v in data.items():
                if isinstance(v, dict):
                    v2 = dict(v)
                    v2.setdefault("id", k)
                    items.append(v2)
    elif isinstance(data, list):
        items = data
    if isinstance(items, dict):
        items = [dict(v, id=k) if isinstance(v, dict) else {"id": k, "bbox": v} for k, v in items.items()]
    for item in items:
        if isinstance(item, dict) and item.get("id") is not None:
            overrides[str(item["id"])] = item
    out = []
    for lab in brief_labels:
        lab2 = dict(lab)
        ov = overrides.get(str(lab.get("id")))
        if ov:
            for k, v in ov.items():
                if k == "id":
                    continue
                if k in ("bbox", "width", "height", "base_font_px", "base_font", "min_font_px", "min_font", "font_size", "font_px", "font", "language", "output_language", "align", "valign", "bold", "italic", "font_style", "weight"):
                    lab2[k] = v
                elif k in ("available_width", "available_height"):
                    lab2["width" if k.endswith("width") else "height"] = v
                else:
                    lab2[k] = v
            if "width" in ov or "height" in ov:
                lab2["bbox"] = [0, 0, ov.get("width", 1), ov.get("height", 1)]
        out.append(lab2)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--brief", help="input_brief.json from intake_case.py")
    ap.add_argument("--layout-input", help="Optional per-label overrides (JSON file)")
    ap.add_argument("--text", help="Quick single-label mode: text to lay out")
    ap.add_argument("--language", default="en", choices=["zh", "en", "bilingual"])
    ap.add_argument("--width", type=float, default=300.0)
    ap.add_argument("--height", type=float, default=80.0)
    ap.add_argument("--base-font", type=float, default=22.0)
    ap.add_argument("--min-font", type=float, default=None)
    ap.add_argument("--line-height", type=float, default=1.25)
    ap.add_argument("--secondary-scale", type=float, default=0.85)
    ap.add_argument("--bilingual-order", default="zh,en")
    ap.add_argument("--max-lines", type=int, default=6)
    ap.add_argument("--dpi", type=float, default=300.0)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    defaults = {
        "width": args.width,
        "height": args.height,
        "base_font_px": args.base_font,
        "min_font_px": args.min_font,
        "line_height": args.line_height,
        "secondary_scale": args.secondary_scale,
        "bilingual_order": [s.strip() for s in args.bilingual_order.split(",") if s.strip()],
        "max_lines": args.max_lines,
        "dpi": args.dpi,
    }

    if args.text is not None:
        lab = {"id": "preview", "corrected": args.text, "zh": args.text, "en": args.text,
               "bbox": [0, 0, args.width, args.height], "base_font_px": args.base_font}
        language = args.language
        labels = [lab]
    else:
        if not args.brief:
            ap.error("--brief is required unless --text is used")
        brief = json.loads(Path(args.brief).read_text(encoding="utf-8"))
        language = brief.get("target_language", "en")
        if language == "unknown":
            language = "en"
            print("[warn] target language unknown in brief; defaulting to en for layout preview", file=sys.stderr)
        labels = brief.get("labels", [])
        if args.layout_input:
            labels = merge_layout_input(labels, args.layout_input)
        if not labels:
            labels = [{"id": "L1", "corrected": "", "bbox": [0, 0, args.width, args.height],
                       "base_font_px": args.base_font}]

    plans = []
    all_warnings = []
    for lab in labels:
        p = plan_label(lab, language, defaults)
        plans.append(p)
        all_warnings.extend(p["warnings"])

    result = {
        "generated_by": "plan_layout.py",
        "language": language,
        "defaults": defaults,
        "labels": plans,
        "warnings": all_warnings,
        "note": "Widths are em-based estimates. Verify final rendering visually; use composite_labels.py for deterministic drawing.",
    }
    text_out = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text_out, encoding="utf-8")
        print(f"wrote {args.out}")
    print(text_out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
