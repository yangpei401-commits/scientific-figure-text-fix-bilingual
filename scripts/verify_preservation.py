#!/usr/bin/env python3
"""Compare original and edited images outside the declared label boxes.

Requires Pillow + NumPy. Reports whether pixels outside the edited label boxes
changed, to support the 'preserve non-target graphics' requirement.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    from PIL import Image
except Exception as exc:
    print(json.dumps({"error": f"Pillow is required: {exc}"}, ensure_ascii=False))
    raise SystemExit(3)

try:
    import numpy as np
except Exception as exc:
    print(json.dumps({"error": f"NumPy is required: {exc}"}, ensure_ascii=False))
    raise SystemExit(3)


def load_boxes(path):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    raw = data
    if isinstance(data, dict):
        if "boxes" in data:
            raw = data["boxes"]
        elif "patches" in data:
            raw = [p.get("bbox") for p in data["patches"] if isinstance(p, dict) and p.get("bbox") is not None]
        else:
            raw = []
    boxes = []
    if isinstance(raw, list):
        for b in raw:
            if isinstance(b, (list, tuple)) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b):
                x0, y0, x1, y1 = [float(x) for x in b]
                boxes.append([min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)])
            elif isinstance(b, dict):
                lower = {str(k).lower(): v for k, v in b.items()}
                if all(k in lower for k in ("x0", "y0", "x1", "y1")):
                    boxes.append([lower["x0"], lower["y0"], lower["x1"], lower["y1"]])
                elif all(k in lower for k in ("x", "y", "width", "height")):
                    boxes.append([lower["x"], lower["y"], lower["x"] + lower["width"], lower["y"] + lower["height"]])
                elif all(k in lower for k in ("x", "y", "w", "h")):
                    boxes.append([lower["x"], lower["y"], lower["x"] + lower["w"], lower["y"] + lower["h"]])
    return boxes


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--original", required=True)
    ap.add_argument("--edited", required=True)
    ap.add_argument("--boxes", required=True, help="JSON with {'boxes': [[x0,y0,x1,y1], ...]} or {'patches': [...]}")
    ap.add_argument("--out", default=None)
    ap.add_argument("--pixel-tolerance", type=int, default=12, help="Per-channel difference ignored as noise (0-255)")
    ap.add_argument("--max-outside-changed-fraction", type=float, default=0.01)
    ap.add_argument("--allow-resize", action="store_true")
    args = ap.parse_args()

    orig_img = Image.open(args.original)
    edit_img = Image.open(args.edited)
    warnings = []
    size_match = orig_img.size == edit_img.size
    if not size_match:
        warnings.append(f"size mismatch: original {orig_img.size} vs edited {edit_img.size}")
        if not args.allow_resize:
            report = {
                "original": str(Path(args.original).resolve()),
                "edited": str(Path(args.edited).resolve()),
                "original_size": list(orig_img.size),
                "edited_size": list(edit_img.size),
                "size_match": False,
                "passed": False,
                "issues": ["image dimensions changed; non-target preservation cannot be guaranteed"],
                "warnings": warnings,
            }
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if args.out:
                Path(args.out).parent.mkdir(parents=True, exist_ok=True)
                Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            return 2
        edit_img = edit_img.resize(orig_img.size)

    a = np.asarray(orig_img.convert("RGB")).astype(np.int16)
    b = np.asarray(edit_img.convert("RGB")).astype(np.int16)
    H, W = a.shape[:2]
    boxes = load_boxes(args.boxes)
    mask_inside = np.zeros((H, W), dtype=bool)
    norm_boxes = []
    for bx in boxes:
        x0 = max(0, min(W, int(round(bx[0]))))
        y0 = max(0, min(H, int(round(bx[1]))))
        x1 = max(0, min(W, int(round(bx[2]))))
        y1 = max(0, min(H, int(round(bx[3]))))
        if x1 <= x0 or y1 <= y0:
            warnings.append(f"ignored empty/invalid box {bx}")
            continue
        norm_boxes.append([x0, y0, x1, y1])
        mask_inside[y0:y1, x0:x1] = True
    if not norm_boxes:
        warnings.append("no valid boxes supplied; every pixel is treated as outside (unedited)")

    diff = np.abs(a - b).max(axis=2)  # max channel abs diff
    changed = diff > args.pixel_tolerance
    outside = ~mask_inside
    n_total = H * W
    n_outside = int(outside.sum())
    n_inside = int(mask_inside.sum())
    outside_changed = int((changed & outside).sum())
    inside_changed = int((changed & mask_inside).sum())
    outside_frac = float(outside_changed) / n_outside if n_outside else 0.0
    inside_frac = float(inside_changed) / n_inside if n_inside else 0.0

    def stats(mask):
        if not mask.any():
            return {"mean_abs_diff": 0.0, "max_abs_diff": 0}
        d = diff[mask]
        return {"mean_abs_diff": round(float(d.mean()), 4), "max_abs_diff": int(d.max())}

    out_stats = stats(outside)
    in_stats = stats(mask_inside)
    passed = size_match and outside_frac <= args.max_outside_changed_fraction
    issues = []
    if not size_match:
        issues.append("image size changed")
    if outside_frac > args.max_outside_changed_fraction:
        issues.append(
            f"{outside_changed} of {n_outside} pixels outside label boxes changed beyond tolerance "
            f"({outside_frac:.4%} > {args.max_outside_changed_fraction:.2%})"
        )
    report = {
        "original": str(Path(args.original).resolve()),
        "edited": str(Path(args.edited).resolve()),
        "original_size": list(orig_img.size),
        "edited_size": list(Image.open(args.edited).size),
        "size_match": size_match,
        "pixel_tolerance": args.pixel_tolerance,
        "max_outside_changed_fraction": args.max_outside_changed_fraction,
        "boxes_used": norm_boxes,
        "pixels_total": n_total,
        "pixels_outside": n_outside,
        "pixels_inside": n_inside,
        "outside_changed_pixels": outside_changed,
        "outside_changed_fraction": round(outside_frac, 6),
        "inside_changed_pixels": inside_changed,
        "inside_changed_fraction": round(inside_frac, 6),
        "outside_stats": out_stats,
        "inside_stats": in_stats,
        "passed": bool(passed),
        "issues": issues,
        "warnings": warnings,
        "notes": "Pixel comparison is exact after converting to RGB. For generative edits, small global noise may still appear; inspect the image visually as well.",
    }
    text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(text, encoding="utf-8")
    print(text)
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
