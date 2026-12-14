#!/usr/bin/env python3
"""Optional Tesseract OCR for rendered scientific-figure labels.

The script does not correct OCR text. It creates a candidate rendered_labels.json
for check_labels.py plus a provenance/limitations report. The agent must visually
review every OCR string before using it as verification evidence.

Requirements: Pillow and a tesseract executable with the required language data.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    from PIL import Image, ImageOps
except Exception as exc:
    print(json.dumps({"error": f"ocr_labels.py requires Pillow: {exc}"}, ensure_ascii=False))
    raise SystemExit(3)


def normalize_box(raw, width, height):
    if isinstance(raw, dict):
        lower = {str(k).lower(): v for k, v in raw.items()}
        if all(k in lower for k in ("x", "y", "width", "height")):
            raw = [lower["x"], lower["y"], lower["x"] + lower["width"], lower["y"] + lower["height"]]
        elif all(k in lower for k in ("x", "y", "w", "h")):
            raw = [lower["x"], lower["y"], lower["x"] + lower["w"], lower["y"] + lower["h"]]
        elif all(k in lower for k in ("x0", "y0", "x1", "y1")):
            raw = [lower["x0"], lower["y0"], lower["x1"], lower["y1"]]
    if not isinstance(raw, (list, tuple)) or len(raw) != 4:
        return None
    x0, y0, x1, y1 = [float(v) for v in raw]
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    return [
        max(0, min(width - 1, int(round(x0)))),
        max(0, min(height - 1, int(round(y0)))),
        max(1, min(width, int(round(x1)))),
        max(1, min(height, int(round(y1)))),
    ]


def load_labels(brief, plan):
    if plan:
        labels = plan.get("labels", [])
        out = []
        for lab in labels:
            box = lab.get("bbox") or (lab.get("available") or {}).get("bbox")
            out.append({"id": str(lab.get("id")), "bbox": box, "plan": lab})
        return out
    out = []
    for lab in brief.get("labels", []):
        out.append({"id": str(lab.get("id")), "bbox": lab.get("bbox"), "plan": {}})
    return out


def list_languages(executable):
    proc = subprocess.run([executable, "--list-langs"], capture_output=True, text=True, timeout=30)
    text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    langs = []
    for line in text.splitlines():
        s = line.strip()
        if s and not s.lower().startswith("list of available"):
            langs.append(s)
    return sorted(set(langs))


def required_languages(language):
    if language == "zh":
        return {"zh": ["chi_sim", "chi_tra"]}
    if language == "bilingual":
        return {"zh": ["chi_sim", "chi_tra"], "en": ["eng"]}
    return {"en": ["eng"]}


def choose_tesseract_langs(language, available):
    req = required_languages(language)
    selected = []
    missing = []
    for logical, alternatives in req.items():
        found = next((lang for lang in alternatives if lang in available), None)
        if found:
            selected.append(found)
        else:
            missing.append({"language": logical, "accepted_tesseract_langs": alternatives})
    # Stable order improves reproducibility; English first helps mixed scientific labels.
    selected = sorted(set(selected), key=lambda x: (x != "eng", x))
    return selected, missing


def expected_line_count(label):
    plan = label.get("plan") or {}
    blocks = plan.get("blocks") or []
    count = sum(len(b.get("lines", [])) for b in blocks if isinstance(b, dict))
    return max(1, count)


def run_ocr(executable, crop_path, langs, psm, timeout):
    cmd = [
        executable, str(crop_path), "stdout",
        "-l", "+".join(langs),
        "--psm", str(psm),
        "-c", "preserve_interword_spaces=1",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    text = (proc.stdout or "").replace("\r\n", "\n").strip()
    return {
        "returncode": proc.returncode,
        "text": text,
        "stderr": (proc.stderr or "").strip()[-1200:],
        "command_without_path": ["tesseract", "<crop>", "stdout", "-l", "+".join(langs), "--psm", str(psm)],
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", required=True, help="Edited image to OCR")
    ap.add_argument("--brief", required=True, help="input_brief.json")
    ap.add_argument("--plan", default=None, help="layout_plan.json used for rendering")
    ap.add_argument("--rendered-out", required=True, help="Candidate rendered_labels JSON")
    ap.add_argument("--report-out", required=True, help="OCR provenance and warnings JSON")
    ap.add_argument("--work-dir", default="/app/work/ocr_crops")
    ap.add_argument("--tesseract", default=None, help="Tesseract executable path")
    ap.add_argument("--language", choices=["zh", "en", "bilingual"], default=None)
    ap.add_argument("--scale", type=float, default=3.0)
    ap.add_argument("--psm", type=int, default=None, help="Override Tesseract page segmentation mode")
    ap.add_argument("--timeout", type=int, default=45)
    args = ap.parse_args()

    brief = json.loads(Path(args.brief).read_text(encoding="utf-8"))
    plan = json.loads(Path(args.plan).read_text(encoding="utf-8")) if args.plan else None
    language = args.language or brief.get("target_language", "en")
    if language not in ("zh", "en", "bilingual"):
        language = "en"
    executable = args.tesseract or shutil.which("tesseract")
    base_report = {
        "image": str(Path(args.image).resolve()),
        "language": language,
        "engine": "tesseract",
        "executable_found": bool(executable),
        "status": "unavailable",
        "labels": [],
        "warnings": [],
        "limitation": "OCR is advisory. Scientific symbols, superscripts/subscripts and CJK text must be checked visually; raw OCR is never auto-corrected.",
    }
    if not executable or not Path(executable).is_file() and not shutil.which(str(executable)):
        base_report["warnings"].append("tesseract executable not found; use visual transcription")
        Path(args.report_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_out).write_text(json.dumps(base_report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(base_report, ensure_ascii=False, indent=2))
        return 3
    try:
        available = list_languages(executable)
        langs, missing = choose_tesseract_langs(language, available)
    except Exception as exc:
        base_report["warnings"].append(f"cannot query tesseract languages: {exc}")
        Path(args.report_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_out).write_text(json.dumps(base_report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(base_report, ensure_ascii=False, indent=2))
        return 3
    base_report["available_languages"] = available
    base_report["selected_languages"] = langs
    if missing:
        base_report["missing_languages"] = missing
        base_report["warnings"].append("required OCR language data missing; no partial/garbled transcription was substituted")
        Path(args.report_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.report_out).write_text(json.dumps(base_report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(base_report, ensure_ascii=False, indent=2))
        return 3

    img = Image.open(args.image).convert("RGB")
    labels = load_labels(brief, plan)
    work = Path(args.work_dir)
    work.mkdir(parents=True, exist_ok=True)
    rendered = {"labels": {}}
    succeeded = 0
    for index, label in enumerate(labels):
        lid = label["id"] or f"L{index + 1}"
        box = normalize_box(label.get("bbox"), img.width, img.height)
        entry = {"id": lid, "bbox": box, "status": "pending"}
        if not box or box[2] <= box[0] or box[3] <= box[1]:
            entry["status"] = "failed"
            entry["error"] = "missing/invalid bbox"
            base_report["labels"].append(entry)
            continue
        crop = img.crop(tuple(box))
        crop = ImageOps.autocontrast(crop.convert("L")).convert("RGB")
        scale = max(1.0, args.scale)
        crop = crop.resize((max(1, int(round(crop.width * scale))), max(1, int(round(crop.height * scale)))), Image.LANCZOS)
        bordered = Image.new("RGB", (crop.width + 16, crop.height + 16), (255, 255, 255))
        bordered.paste(crop, (8, 8))
        crop_path = work / f"{index + 1:03d}_{''.join(c if c.isalnum() else '_' for c in lid)}.png"
        bordered.save(crop_path)
        psm = args.psm if args.psm is not None else (6 if expected_line_count(label) > 1 else 7)
        try:
            result = run_ocr(executable, crop_path, langs, psm, args.timeout)
        except Exception as exc:
            entry["status"] = "failed"
            entry["error"] = str(exc)
            base_report["labels"].append(entry)
            continue
        entry.update(result)
        entry["crop"] = str(crop_path.resolve())
        entry["psm"] = psm
        entry["status"] = "ok" if result["returncode"] == 0 and result["text"] else "failed"
        if entry["status"] == "ok":
            if language == "bilingual":
                rendered["labels"][lid] = {"text": result["text"]}
            else:
                rendered["labels"][lid] = {language: result["text"]}
            succeeded += 1
        base_report["labels"].append(entry)

    total = len(labels)
    base_report["summary"] = {"total": total, "succeeded": succeeded, "failed": total - succeeded}
    base_report["status"] = "ok" if total > 0 and succeeded == total else ("partial" if succeeded else "failed")
    Path(args.report_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.report_out).write_text(json.dumps(base_report, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.rendered_out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.rendered_out).write_text(json.dumps(rendered, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "status": base_report["status"],
        "summary": base_report["summary"],
        "rendered_out": str(Path(args.rendered_out).resolve()),
        "report_out": str(Path(args.report_out).resolve()),
        "warnings": base_report["warnings"],
    }, ensure_ascii=False, indent=2))
    return 0 if base_report["status"] == "ok" else 2


if __name__ == "__main__":
    raise SystemExit(main())
