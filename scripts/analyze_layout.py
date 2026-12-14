#!/usr/bin/env python3
"""Pixel-aware whitespace expansion and collision analysis for figure labels.

Requires Pillow + NumPy. Reads plan_layout.py output, scans pixels outside each
original label box, avoids other label boxes and non-background graphics, and
optionally writes an expanded layout_input.json for a second plan_layout.py run.

This is a conservative geometric/pixel check, not a semantic proof. Always inspect
recommended boxes visually before compositing.
"""
from __future__ import annotations

import argparse
import itertools
import json
import math
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    from PIL import Image
    import numpy as np
except Exception as exc:
    print(json.dumps({"error": f"analyze_layout.py requires Pillow + NumPy: {exc}"}, ensure_ascii=False))
    raise SystemExit(3)


def clamp_box(box, width, height):
    x0, y0, x1, y1 = [float(v) for v in box]
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    return [
        max(0, min(width - 1, int(round(x0)))),
        max(0, min(height - 1, int(round(y0)))),
        max(1, min(width, int(round(x1)))),
        max(1, min(height, int(round(y1)))),
    ]


def box_area(box):
    return max(0, box[2] - box[0]) * max(0, box[3] - box[1])


def boxes_overlap(a, b, gap=0):
    return not (a[2] + gap <= b[0] or b[2] + gap <= a[0] or a[3] + gap <= b[1] or b[3] + gap <= a[1])


def box_from_plan(label):
    avail = label.get("available") or {}
    return label.get("bbox") or avail.get("bbox")


def ring_pixels(arr, box, ring=6):
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = box
    ex0, ey0 = max(0, x0 - ring), max(0, y0 - ring)
    ex1, ey1 = min(w, x1 + ring), min(h, y1 + ring)
    outer = arr[ey0:ey1, ex0:ex1]
    mask = np.ones(outer.shape[:2], dtype=bool)
    ix0, iy0 = x0 - ex0, y0 - ey0
    ix1, iy1 = x1 - ex0, y1 - ey0
    mask[max(0, iy0):min(mask.shape[0], iy1), max(0, ix0):min(mask.shape[1], ix1)] = False
    pts = outer[mask]
    return pts if pts.size else outer.reshape(-1, 3)


def color_distance(arr, bg):
    return np.sqrt(((arr.astype(np.float32) - np.asarray(bg, dtype=np.float32)) ** 2).sum(axis=-1))


def region_ink(arr, box, bg, tolerance):
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = clamp_box(box, w, h)
    if x1 <= x0 or y1 <= y0:
        return 0.0, 0
    region = arr[y0:y1, x0:x1]
    dist = color_distance(region, bg)
    ink = dist > tolerance
    return float(ink.mean()), int(ink.sum())


def direction_limits(arr, box, other_boxes, bg, tolerance, args):
    """Find maximum collision-free expansion independently in each direction."""
    h, w = arr.shape[:2]
    x0, y0, x1, y1 = box
    maxima = {
        "left": min(args.max_expand, x0),
        "right": min(args.max_expand, w - x1),
        "up": min(args.max_expand, y0),
        "down": min(args.max_expand, h - y1),
    }
    safe = {k: 0 for k in maxima}
    details = {k: {"stopped_by": "image_edge", "ink_fraction": 0.0} for k in maxima}
    step = max(1, args.step)
    for direction, limit in maxima.items():
        for amount in range(step, limit + 1, step):
            if direction == "left":
                strip = [x0 - amount, y0, x0 - amount + step, y1]
                candidate = [x0 - amount, y0, x1, y1]
            elif direction == "right":
                strip = [x1 + amount - step, y0, x1 + amount, y1]
                candidate = [x0, y0, x1 + amount, y1]
            elif direction == "up":
                strip = [x0, y0 - amount, x1, y0 - amount + step]
                candidate = [x0, y0 - amount, x1, y1]
            else:
                strip = [x0, y1 + amount - step, x1, y1 + amount]
                candidate = [x0, y0, x1, y1 + amount]
            if any(boxes_overlap(candidate, other, gap=args.margin) for other in other_boxes):
                details[direction] = {"stopped_by": "other_label", "at": amount}
                break
            ink_fraction, _ = region_ink(arr, strip, bg, tolerance)
            if ink_fraction > args.max_ink_fraction:
                details[direction] = {"stopped_by": "non_background_pixels", "at": amount, "ink_fraction": round(ink_fraction, 5)}
                break
            safe[direction] = amount
            details[direction] = {"stopped_by": "max_expand_or_image_edge", "last_safe": amount, "ink_fraction": round(ink_fraction, 5)}
    return safe, details


def candidate_values(maximum, needed, split=False):
    vals = {0, int(maximum)}
    if needed > 0:
        vals.add(min(int(maximum), int(math.ceil(needed))))
        if split:
            vals.add(min(int(maximum), int(math.ceil(needed / 2.0))))
    return sorted(v for v in vals if v >= 0)


def evaluate_candidates(arr, box, required, other_boxes, limits, bg, tolerance, args):
    x0, y0, x1, y1 = box
    ow, oh = x1 - x0, y1 - y0
    req_w = max(ow, float(required.get("width", 0)) + 2 * args.margin)
    req_h = max(oh, float(required.get("height", 0)) + 2 * args.margin)
    need_w, need_h = max(0, req_w - ow), max(0, req_h - oh)
    values = {
        "left": candidate_values(limits["left"], need_w, split=True),
        "right": candidate_values(limits["right"], need_w, split=True),
        "up": candidate_values(limits["up"], need_h, split=True),
        "down": candidate_values(limits["down"], need_h, split=True),
    }
    candidates = []
    for left, right, up, down in itertools.product(values["left"], values["right"], values["up"], values["down"]):
        if left + right + up + down == 0:
            continue
        cand = [x0 - left, y0 - up, x1 + right, y1 + down]
        if any(boxes_overlap(cand, other, gap=args.margin) for other in other_boxes):
            continue
        cw, ch = cand[2] - cand[0], cand[3] - cand[1]
        fits = cw + 1e-6 >= req_w and ch + 1e-6 >= req_h
        # Ink in the complete added region, including corners of combined expansions.
        outer = arr[cand[1]:cand[3], cand[0]:cand[2]]
        mask = np.ones(outer.shape[:2], dtype=bool)
        ox0, oy0 = x0 - cand[0], y0 - cand[1]
        mask[oy0:oy0 + oh, ox0:ox0 + ow] = False
        if mask.any():
            dist = color_distance(outer[mask], bg)
            ink_fraction = float((dist > tolerance).mean())
        else:
            ink_fraction = 0.0
        if ink_fraction > max(args.max_ink_fraction * 2.0, 0.01):
            continue
        added = box_area(cand) - box_area(box)
        center_shift = abs((cand[0] + cand[2]) - (x0 + x1)) / 2.0 + abs((cand[1] + cand[3]) - (y0 + y1)) / 2.0
        shortfall = max(0.0, req_w - cw) + max(0.0, req_h - ch)
        score = (0 if fits else 1000 + shortfall * 4) + added / max(1.0, box_area(box)) * 0.35 + center_shift * 0.08 + ink_fraction * 100
        directions = [name for name, amount in (("left", left), ("right", right), ("up", up), ("down", down)) if amount]
        candidates.append({
            "bbox": cand,
            "expansion": {"left": left, "right": right, "up": up, "down": down},
            "directions": directions,
            "width": cw,
            "height": ch,
            "fits_required": bool(fits),
            "required_width": round(req_w, 2),
            "required_height": round(req_h, 2),
            "added_area": added,
            "center_shift": round(center_shift, 2),
            "ink_fraction": round(ink_fraction, 6),
            "collision_free": True,
            "score": round(score, 4),
        })
    if not candidates:
        return None, []
    candidates.sort(key=lambda c: c["score"])
    return candidates[0], candidates[:8]


def analyze_label(arr, label, all_labels, args):
    lid = str(label.get("id"))
    raw_box = box_from_plan(label)
    h, w = arr.shape[:2]
    if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
        return {"id": lid, "status": "skipped", "warnings": ["missing or invalid pixel bbox"]}
    if all(0 <= float(v) <= 1 for v in raw_box) and any(0 < float(v) < 1 for v in raw_box):
        return {"id": lid, "status": "skipped", "warnings": ["bbox looks normalized (0-1); convert to pixels first"]}
    box = clamp_box(raw_box, w, h)
    if box[2] <= box[0] or box[3] <= box[1]:
        return {"id": lid, "status": "skipped", "warnings": ["empty bbox after clamping"]}
    other_boxes = []
    for other in all_labels:
        if str(other.get("id")) == lid:
            continue
        ob = box_from_plan(other)
        if isinstance(ob, (list, tuple)) and len(ob) == 4:
            other_boxes.append(clamp_box(ob, w, h))
    ring = ring_pixels(arr, box)
    bg = np.median(ring, axis=0)
    ring_std = float(np.std(ring.astype(np.float32), axis=0).max())
    # Keep tolerance high enough for antialiasing/noise, capped so curves remain obstacles.
    tolerance = max(args.ink_threshold, min(60.0, 3.0 * ring_std + 8.0))
    required = {
        "width": float(label.get("total_width_px") or 0),
        "height": float(label.get("total_height_px") or 0),
    }
    limits, limit_details = direction_limits(arr, box, other_boxes, bg, tolerance, args)
    recommended, alternatives = evaluate_candidates(arr, box, required, other_boxes, limits, bg, tolerance, args)
    warnings = []
    if recommended is None:
        warnings.append("no collision-free expansion candidate found; move the label deliberately or reduce text size with visual review")
    elif not recommended["fits_required"]:
        warnings.append("best safe expansion still does not meet required width/height; manual relocation or smaller font is needed")
    if ring_std > 25:
        warnings.append("ring has high color variance; background model is conservative, inspect the recommended bbox visually")
    return {
        "id": lid,
        "status": "ok",
        "original_bbox": box,
        "original_action": label.get("action"),
        "original_fits": label.get("fits"),
        "required": required,
        "background_rgb": [int(round(v)) for v in bg],
        "ring_channel_std": round(ring_std, 3),
        "ink_threshold_used": round(float(tolerance), 3),
        "max_safe_expansion": limits,
        "expansion_limits_detail": limit_details,
        "recommended": recommended,
        "alternatives": alternatives,
        "warnings": warnings,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True)
    ap.add_argument("--plan", required=True, help="plan_layout.py output JSON")
    ap.add_argument("--out", required=True, help="Analysis report JSON")
    ap.add_argument("--layout-input-out", default=None, help="Write recommended boxes as layout_input JSON")
    ap.add_argument("--max-expand", type=int, default=160)
    ap.add_argument("--step", type=int, default=4)
    ap.add_argument("--margin", type=int, default=4)
    ap.add_argument("--ink-threshold", type=float, default=28.0)
    ap.add_argument("--max-ink-fraction", type=float, default=0.015)
    ap.add_argument("--all", action="store_true", help="Analyze all labels, not only shrink/overflow labels")
    args = ap.parse_args()

    img = Image.open(args.image).convert("RGB")
    arr = np.asarray(img)
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8"))
    labels = plan.get("labels", []) if isinstance(plan, dict) else []
    results = []
    for label in labels:
        if not args.all and label.get("fits") is True and label.get("action") == "keep":
            results.append({"id": str(label.get("id")), "status": "skipped", "reason": "already fits at base font; use --all to analyze anyway"})
            continue
        results.append(analyze_label(arr, label, labels, args))

    report = {
        "image": str(Path(args.image).resolve()),
        "image_size": list(img.size),
        "plan": str(Path(args.plan).resolve()),
        "parameters": {
            "max_expand": args.max_expand,
            "step": args.step,
            "margin": args.margin,
            "ink_threshold": args.ink_threshold,
            "max_ink_fraction": args.max_ink_fraction,
            "all_labels": bool(args.all),
        },
        "labels": results,
        "warnings": [w for r in results for w in r.get("warnings", [])],
        "method": "Conservative local-background thresholding and other-label bbox exclusion. Recommendations require visual review before editing.",
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.layout_input_out:
        overrides = []
        for result, label in zip(results, [l for l in labels if args.all or not (l.get("fits") is True and l.get("action") == "keep")]):
            rec = result.get("recommended")
            if not rec or not rec.get("fits_required"):
                continue
            overrides.append({
                "id": result["id"],
                "bbox": rec["bbox"],
                "base_font_px": label.get("base_font_px"),
                "min_font_px": label.get("min_font_px"),
                "align": label.get("align", "center"),
                "valign": label.get("valign", "middle"),
                "font": label.get("font"),
                "bold": label.get("bold", False),
                "italic": label.get("italic", False),
            })
        out_data = {"labels": overrides}
        Path(args.layout_input_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.layout_input_out).write_text(json.dumps(out_data, ensure_ascii=False, indent=2), encoding="utf-8")
        report["layout_input_out"] = str(Path(args.layout_input_out).resolve())
        Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(json.dumps({
        "out": str(Path(args.out).resolve()),
        "layout_input_out": args.layout_input_out,
        "labels": [{"id": r["id"], "status": r["status"], "recommended": r.get("recommended"), "warnings": r.get("warnings", [])} for r in results],
        "warnings": report["warnings"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
