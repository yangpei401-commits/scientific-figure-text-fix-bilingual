#!/usr/bin/env python3
"""Read a figure-editing case JSON and normalize the fields needed by the Skill.

Standard library only. The script is intentionally schema-tolerant: it searches
common key aliases, records warnings, and always preserves the raw case path so
the agent can inspect the original file.
"""
from __future__ import annotations

import argparse
import json
import re
import struct
import sys
from pathlib import Path

try:  # make Unicode output safe on Windows consoles (e.g., GBK code page)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp"}

ID_KEYS = {"caseid", "id"}
LANG_KEYS = {
    "outputlanguage", "targetlanguage", "requiredlanguage", "language",
    "languageversion", "langversion", "outputlang", "targetlang", "lang",
    "requiredoutputlanguage", "outputlanguages", "targetlanguages",
    "outputversion", "targetversion", "languageversionrequired",
    "requiredlanguageversion", "languagerequirement", "outputlanguageversion",
    "targetlanguageversion", "requiredoutputlang", "bilingualrequired",
    "languageversions", "targetlanguageversions",
}
IMAGE_KEYS = {
    "inputimage", "inputimages", "sourceimage", "originalimage", "image",
    "imagepath", "figure", "figurepath", "figures", "images", "originalfigure",
    "inputimagepath", "sourceimagepath", "targetimage", "originalimagepath",
    "imagefile", "plotimage", "inputfigure", "originalfigurepath",
}
LABEL_CONTAINER_KEYS = {
    "labels", "targetlabels", "textlabels", "annotations", "replacements",
    "edits", "corrections", "labelmap", "textfixes", "targets", "items",
    "textcorrections", "labelfixes", "editslist", "textupdates", "labelupdates",
    "labeledits", "labelcorrections", "bilingualtable", "bilingualpairs",
    "correctiontable", "labeltable", "targetlabelslist",
}
CONTRACT_KEYS = {
    "outputcontract", "outputs", "outputfiles", "requiredoutputs",
    "deliverables", "resultschema", "resultfields", "requiredfields",
    "outputrequirements", "expectedoutputs", "artifactsschema",
}
FONT_KEYS = {
    "font", "fontrequirement", "fontrequirements", "fonts", "fontfamily",
    "fontname", "typeface", "fontspec", "fontsettings",
}

LABEL_ID_KEYS = {"id", "labelid", "name", "key", "targetid", "labelkey"}
ORIGINAL_KEYS = {
    "original", "originaltext", "old", "oldtext", "wrong", "wrongtext",
    "current", "currenttext", "sourcetext", "source", "from", "text", "label",
    "before", "currentlabel", "oldlabel", "wronglabel", "currentlabeltext",
    "aswritten", "incorrect", "incorrecttext",
}
CORRECTED_KEYS = {
    "corrected", "correctedtext", "correction", "replacement",
    "replacementtext", "new", "newtext", "targettext", "correct",
    "correcttext", "fixed", "fixedtext", "to", "after", "replacementlabel",
    "newlabel", "correctedlabel", "targetlabel", "fixedlabel", "accuratetext",
}
ZH_KEYS = {"zh", "zhtext", "chinese", "chinesetext", "cn", "cntext", "zhcn", "中文"}
EN_KEYS = {"en", "entext", "english", "englishtext", "englishus", "英文"}
BBOX_KEYS = {"bbox", "box", "boundingbox", "region", "rect", "rectangle", "position", "coordinates", "xyxy", "bboxxyxy", "boxxyxy", "rectxywh", "boxxywh"}
OBJECT_KEYS = {
    "object", "targetobject", "description", "locationdescription", "where",
    "note", "location", "anchorobject", "target", "semanticlocation",
}
COLOR_KEYS = {"color", "textcolor", "fill", "fontcolor", "textcolour"}
LABEL_FONT_KEYS = {"font", "fontfamily", "fontrequirement", "fontname", "typeface", "fontpath", "fontsize", "fontsizept", "fontsize_px"}


def norm_key(key: object) -> str:
    return re.sub(r"[^a-z0-9]", "", str(key).lower())


def walk(obj, path=()):
    """Yield (path_tuple, key, value) for every dict entry, plus list indices."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield path, k, v
            yield from walk(v, path + (k,))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from walk(v, path + (i,))


def values_for_keys(obj, keys, max_depth=4):
    out = []
    for path, key, val in walk(obj):
        if len(path) > max_depth:
            continue
        if norm_key(key) in keys:
            out.append((".".join(str(p) for p in path + (key,)), val))
    return out


def first_nonempty(values):
    for path, val in values:
        if val is not None and val != "" and val != [] and val != {}:
            return path, val
    return None, None


def normalize_language(value):
    """Return ('zh'|'en'|'bilingual'|'unknown', detail)."""
    if value is None:
        return "unknown", ""
    if isinstance(value, (list, tuple)):
        parts = [normalize_language(v)[0] for v in value]
        return _combine_langs(parts), value
    if isinstance(value, dict):
        flags = []
        for k, v in value.items():
            nk = norm_key(k)
            if nk in {"zh", "cn", "chinese", "中文"}:
                if v not in (False, None, "", 0, "false", "no"):
                    flags.append("zh")
            elif nk in {"en", "english", "英文"}:
                if v not in (False, None, "", 0, "false", "no"):
                    flags.append("en")
            elif nk in {"mode", "type", "version", "language", "required", "target", "output"}:
                flags.append(normalize_language(v)[0])
            elif nk in {"primary", "main", "first"}:
                flags.append(normalize_language(v)[0])
            elif nk in {"secondary", "second", "other"}:
                flags.append(normalize_language(v)[0])
        return _combine_langs(flags), value
    if isinstance(value, str):
        s = value.strip().lower()
        if not s:
            return "unknown", value
        bilingual_tokens = [
            "bilingual", "双语", "中英", "中/英", "中-英", "zh-en", "zh_en",
            "zh+en", "en+zh", "en-zh", "chinese and english",
            "english and chinese", "chinese/english", "english/chinese",
            "chinese+english", "english+chinese", "both",
        ]
        if any(t in s for t in bilingual_tokens):
            return "bilingual", value
        zh = bool(re.search(r"(中文|汉语|chinese|\bzh\b|\bzh[-_](?:cn|hans)\b|\bcn\b|\bchs\b)", s))
        en = bool(re.search(r"(英文|english|\ben\b|\ben[-_](?:us|gb)\b)", s))
        if zh and en:
            return "bilingual", value
        if zh:
            return "zh", value
        if en:
            return "en", value
        if s in {"zh", "cn"}:
            return "zh", value
        if s == "en":
            return "en", value
    return "unknown", value


def _combine_langs(parts):
    s = {p for p in parts if p and p != "unknown"}
    if "bilingual" in s or ("zh" in s and "en" in s):
        return "bilingual"
    if "zh" in s:
        return "zh"
    if "en" in s:
        return "en"
    return "unknown"


def as_string(v):
    if isinstance(v, str):
        return v
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return str(v)
    return None


def nested_get(d, aliases):
    """Look one level inside common nested dicts for a field."""
    if not isinstance(d, dict):
        return None
    for k, v in d.items():
        if norm_key(k) in aliases and as_string(v) is not None:
            return as_string(v)
    for container in ("translations", "bilingual", "languages", "lang_map",
                      "langmap", "text", "texts", "values", "versions"):
        sub = d.get(container)
        if isinstance(sub, dict):
            for k, v in sub.items():
                if norm_key(k) in aliases and as_string(v) is not None:
                    return as_string(v)
    return None


def parse_bbox(v):
    if v is None:
        return None
    if isinstance(v, (list, tuple)):
        nums = [x for x in v if isinstance(x, (int, float))]
        if len(nums) == 4:
            return [float(x) for x in nums]
        if len(nums) == 2:
            return {"x": nums[0], "y": nums[1]}
    if isinstance(v, dict):
        lower = {norm_key(k): val for k, val in v.items()}
        if all(k in lower for k in ("x0", "y0", "x1", "y1")):
            return [lower["x0"], lower["y0"], lower["x1"], lower["y1"]]
        if all(k in lower for k in ("xmin", "ymin", "xmax", "ymax")):
            return [lower["xmin"], lower["ymin"], lower["xmax"], lower["ymax"]]
        if all(k in lower for k in ("x", "y", "w", "h")):
            return [lower["x"], lower["y"], lower["x"] + lower["w"], lower["y"] + lower["h"]]
        if all(k in lower for k in ("x", "y", "width", "height")):
            return [lower["x"], lower["y"], lower["x"] + lower["width"], lower["y"] + lower["height"]]
        if all(k in lower for k in ("x", "y")):
            return {"x": lower["x"], "y": lower["y"]}
        return v
    return v


def parse_label(item, index):
    if isinstance(item, str):
        return {
            "id": f"L{index + 1}",
            "original": None,
            "corrected": item,
            "zh": None,
            "en": None,
            "bbox": None,
            "object": None,
            "font": None,
            "color": None,
            "raw": item,
        }
    if not isinstance(item, dict):
        return None
    label = {
        "id": None,
        "original": None,
        "corrected": None,
        "zh": None,
        "en": None,
        "bbox": None,
        "object": None,
        "font": None,
        "color": None,
    }
    for k, v in item.items():
        nk = norm_key(k)
        s = as_string(v)
        if nk in LABEL_ID_KEYS and label["id"] is None and s:
            label["id"] = s
        elif nk in ORIGINAL_KEYS and label["original"] is None and s is not None:
            label["original"] = s
        elif nk in CORRECTED_KEYS and label["corrected"] is None and s is not None:
            label["corrected"] = s
        elif nk in ZH_KEYS and label["zh"] is None and s is not None:
            label["zh"] = s
        elif nk in EN_KEYS and label["en"] is None and s is not None:
            label["en"] = s
        elif nk in BBOX_KEYS and label["bbox"] is None:
            label["bbox"] = parse_bbox(v)
        elif nk in OBJECT_KEYS and label["object"] is None and s is not None:
            label["object"] = s
        elif nk in COLOR_KEYS and label["color"] is None:
            label["color"] = v
        elif nk in LABEL_FONT_KEYS and label["font"] is None and (s is not None or isinstance(v, dict)):
            label["font"] = v
    # nested language tables
    if label["zh"] is None:
        label["zh"] = nested_get(item, {"zh", "zhtext", "chinese", "chinesetext", "cn", "cntext"})
    if label["en"] is None:
        label["en"] = nested_get(item, {"en", "entext", "english", "englishtext"})
    # If only "text" existed without any old/new distinction, keep it as original
    # only when another field already provided corrected text; otherwise it is the
    # single supplied string and we keep it as corrected for downstream scripts.
    if label["corrected"] is None and label["zh"] is None and label["en"] is None:
        # nothing to render; keep original raw
        pass
    if label["id"] is None:
        label["id"] = f"L{index + 1}"
    return label


def collect_labels(case):
    labels = []
    seen_ids = set()
    for path, key, val in walk(case):
        if len(path) > 4:
            continue
        if norm_key(key) not in LABEL_CONTAINER_KEYS:
            continue
        collected = []
        if isinstance(val, list):
            for i, item in enumerate(val):
                lab = parse_label(item, i)
                if lab:
                    collected.append(lab)
        elif isinstance(val, dict):
            direct = parse_label(val, 0)
            has_direct = direct and (direct["original"] or direct["corrected"] or direct["zh"] or direct["en"])
            # Heuristic: dict of id -> label dict/string
            looks_like_map = any(
                isinstance(v, (dict, str)) and not isinstance(v, (list, tuple))
                for v in val.values()
            ) and not any(norm_key(k) in (ORIGINAL_KEYS | CORRECTED_KEYS | ZH_KEYS | EN_KEYS) for k in val.keys())
            if looks_like_map and not has_direct:
                for i, (k, v) in enumerate(val.items()):
                    if isinstance(v, str):
                        lab = parse_label(v, i)
                        lab["id"] = str(k)
                    else:
                        lab = parse_label(v, i)
                        if lab:
                            lab["id"] = str(k)
                    if lab:
                        collected.append(lab)
            elif has_direct:
                collected.append(direct)
        for lab in collected:
            base_id = lab["id"]
            if base_id in seen_ids:
                suffix = 2
                while f"{base_id}_{suffix}" in seen_ids:
                    suffix += 1
                lab["id"] = f"{base_id}_{suffix}"
            seen_ids.add(lab["id"])
            labels.append(lab)
    return labels


def collect_images(case, input_dir):
    found = []
    for path, key, val in walk(case):
        if len(path) > 4:
            continue
        if norm_key(key) not in IMAGE_KEYS:
            continue
        vals = val if isinstance(val, list) else [val]
        for v in vals:
            s = as_string(v)
            if s:
                found.append(s)
            elif isinstance(v, dict):
                for k2, v2 in v.items():
                    if norm_key(k2) in {"path", "file", "filename", "src", "uri"} and as_string(v2):
                        found.append(as_string(v2))
    if input_dir and Path(input_dir).is_dir():
        for p in sorted(Path(input_dir).rglob("*")):
            if p.is_file() and p.suffix.lower() in IMAGE_EXTS:
                found.append(str(p))
    # de-duplicate preserving order (compare resolved paths when they exist)
    out = []
    seen = set()
    for item in found:
        try:
            key = str(Path(item).resolve()).lower() if Path(item).exists() else str(item).replace("\\", "/").lower()
        except Exception:
            key = str(item).lower()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def resolve_image_file(item, input_dir, case_path):
    """Resolve an input image against cwd, input dir, then the case file dir."""
    raw = Path(str(item))
    candidates = []
    if not raw.is_absolute():
        if input_dir:
            candidates.append(Path(input_dir) / raw)
        candidates.append(case_path.parent / raw)
    candidates.append(raw)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def probe_image_size(path):
    """Read common image dimensions without making Pillow a required dependency."""
    try:
        with Path(path).open("rb") as handle:
            header = handle.read(32)
            if header.startswith(b"\x89PNG\r\n\x1a\n") and len(header) >= 24:
                return list(struct.unpack(">II", header[16:24]))
            if header[:6] in (b"GIF87a", b"GIF89a") and len(header) >= 10:
                return list(struct.unpack("<HH", header[6:10]))
            if header.startswith(b"BM") and len(header) >= 26:
                return [struct.unpack("<i", header[18:22])[0], abs(struct.unpack("<i", header[22:26])[0])]
            if header.startswith(b"\xff\xd8"):
                handle.seek(2)
                while True:
                    prefix = handle.read(1)
                    if not prefix:
                        break
                    if prefix != b"\xff":
                        continue
                    marker = handle.read(1)
                    while marker == b"\xff":
                        marker = handle.read(1)
                    if not marker or marker in (b"\xd8", b"\xd9"):
                        continue
                    length_bytes = handle.read(2)
                    if len(length_bytes) != 2:
                        break
                    length = struct.unpack(">H", length_bytes)[0]
                    if marker[0] in {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}:
                        data = handle.read(5)
                        if len(data) == 5:
                            height, width = struct.unpack(">HH", data[1:5])
                            return [width, height]
                        break
                    handle.seek(max(0, length - 2), 1)
    except Exception:
        pass
    try:
        from PIL import Image
        with Image.open(path) as img:
            return [int(img.width), int(img.height)]
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--case", default="/input/case.json", help="Path to case.json")
    ap.add_argument("--input-dir", default="/input", help="Directory containing input files")
    ap.add_argument("--out", default="/app/work/input_brief.json", help="Output brief JSON")
    args = ap.parse_args()

    case_path = Path(args.case)
    if not case_path.is_file():
        # fall back to the first JSON file in input dir
        candidates = sorted(Path(args.input_dir).glob("*.json")) if Path(args.input_dir).is_dir() else []
        if not candidates:
            print(json.dumps({"error": f"case file not found: {case_path}"}, ensure_ascii=False))
            return 2
        case_path = candidates[0]
        print(f"[warn] {args.case} not found; using {case_path}", file=sys.stderr)

    try:
        case = json.loads(case_path.read_text(encoding="utf-8"))
    except Exception as exc:
        print(json.dumps({"error": f"cannot parse {case_path}: {exc}"}, ensure_ascii=False))
        return 2

    warnings = []

    # case_id
    case_id_path, case_id = first_nonempty(values_for_keys(case, ID_KEYS, max_depth=2))
    if not isinstance(case_id, (str, int)):
        case_id = None
    if case_id is None:
        warnings.append("case_id not found; set it from input/task.md before finalizing result.json")
    else:
        case_id = str(case_id)

    # language
    lang_values = values_for_keys(case, LANG_KEYS, max_depth=4)
    target_language = "unknown"
    language_raw = None
    language_source = None
    for path, val in lang_values:
        norm, _ = normalize_language(val)
        if norm != "unknown":
            target_language = norm
            language_raw = val
            language_source = path
            break
    if target_language == "unknown":
        # Check for language-like values under keys containing language/lang
        for path, key, val in walk(case):
            if len(path) <= 4 and "lang" in norm_key(key):
                norm, _ = normalize_language(val)
                if norm != "unknown":
                    target_language = norm
                    language_raw = val
                    language_source = ".".join(str(p) for p in path + (key,))
                    break
    if target_language == "unknown":
        warnings.append("target output language not detected; inspect case.json manually")

    # labels
    labels = collect_labels(case)
    if not labels:
        warnings.append("no target labels detected; inspect case.json manually")
    for lab in labels:
        if lab["original"] is None and lab["corrected"] is None and not (lab["zh"] or lab["en"]):
            warnings.append(f"label {lab['id']} has no text fields")
        b = lab.get("bbox")
        if isinstance(b, list) and len(b) == 4 and all(isinstance(x, (int, float)) for x in b):
            if all(0 <= x <= 1 for x in b) and any(0 < x < 1 for x in b):
                lab["_normalized_bbox_candidate"] = True
            elif b[2] < b[0] or b[3] < b[1]:
                warnings.append(
                    f"label {lab['id']}: bbox {b} has reversed coordinates; scripts will sort them, verify it matches the intended region"
                )

    # images and image-space coordinate normalization
    images = collect_images(case, args.input_dir)
    if not images:
        warnings.append("no input image path detected and no image file found in input dir")
    image_dimensions = {}
    primary_image = None
    primary_size = None
    for item in images:
        resolved = resolve_image_file(item, args.input_dir, case_path)
        if not resolved:
            continue
        size = probe_image_size(resolved)
        if size and size[0] > 0 and size[1] > 0:
            image_dimensions[str(item)] = {"path": str(resolved.resolve()), "size": size}
            if primary_size is None:
                primary_image = resolved
                primary_size = size
    bbox_transformations = []
    for lab in labels:
        normalized = lab.pop("_normalized_bbox_candidate", False)
        if not normalized:
            continue
        b = lab.get("bbox")
        if primary_size:
            original = [float(v) for v in b]
            width, height = primary_size
            lab["bbox_normalized"] = original
            lab["bbox"] = [
                round(original[0] * width, 3), round(original[1] * height, 3),
                round(original[2] * width, 3), round(original[3] * height, 3),
            ]
            lab["bbox_coordinate_format"] = "pixel_xyxy"
            transformation = {
                "label_id": lab["id"], "from": "normalized_xyxy", "to": "pixel_xyxy",
                "image": str(primary_image.resolve()), "image_size": primary_size,
                "original_bbox": original, "converted_bbox": lab["bbox"],
            }
            bbox_transformations.append(transformation)
        else:
            warnings.append(
                f"label {lab['id']}: bbox {b} looks normalized (0-1), but no readable image dimensions were found; "
                "convert to pixel coordinates before layout/compositing"
            )

    # output contract
    contract = None
    contract_source = None
    for path, key, val in walk(case):
        if len(path) > 3:
            continue
        if norm_key(key) in CONTRACT_KEYS and val:
            contract = val
            contract_source = ".".join(str(p) for p in path + (key,))
            if norm_key(key) == "outputcontract":
                break
    if contract is None:
        warnings.append("output_contract not detected; inspect case.json manually")
    elif not isinstance(contract, dict):
        warnings.append("output_contract is not a dict; preserve it as-is and read manually")

    # fonts
    fonts = []
    for path, key, val in walk(case):
        if len(path) > 3:
            continue
        nk = norm_key(key)
        if nk in FONT_KEYS and val:
            fonts.append({"source": ".".join(str(p) for p in path + (key,)), "value": val})
    if not fonts:
        for lab in labels:
            if lab["font"]:
                fonts.append({"source": f"label:{lab['id']}", "value": lab["font"]})

    brief = {
        "source_case": str(case_path.resolve()),
        "case_id": case_id,
        "target_language": target_language,
        "language_raw": language_raw,
        "language_source": language_source,
        "input_images": images,
        "image_dimensions": image_dimensions,
        "bbox_transformations": bbox_transformations,
        "labels": labels,
        "output_contract": contract,
        "output_contract_source": contract_source,
        "font_requirements": fonts,
        "top_level_keys": list(case.keys()) if isinstance(case, dict) else [],
        "warnings": warnings,
    }

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "brief": str(out_path),
        "case_id": case_id,
        "target_language": target_language,
        "labels": [
            {
                "id": l["id"],
                "original": l["original"],
                "corrected": l["corrected"],
                "zh": l["zh"],
                "en": l["en"],
                "bbox": l["bbox"],
            }
            for l in labels
        ],
        "input_images": images,
        "image_dimensions": image_dimensions,
        "bbox_transformations": bbox_transformations,
        "output_contract_source": contract_source,
        "warnings": warnings,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
