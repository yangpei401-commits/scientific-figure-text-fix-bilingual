#!/usr/bin/env python3
"""Assemble and validate /app/output/result.json from the case brief and outputs.

Reads required result fields and required output files from output_contract
using tolerant key matching, merges agent-supplied fields, fills known fields
from actual files, and reports anything still missing. Standard library only.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
import sys
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".tif", ".tiff", ".webp", ".bmp", ".pdf", ".svg"}
RESULT_FIELD_CONTAINERS = {
    "requiredfields", "resultfields", "requiredresultfields", "resultfieldnames",
    "requiredresultfieldnames", "fields", "resultjsonfields",
    "requiredresultfieldslist", "resultcontractfields", "resultfieldsrequired",
    "metadatarequiredfields",
}
SCHEMA_KEYS = {
    "resultschema", "resultjsonschema", "outputschema", "outputjsonschema",
    "resultjsonschema", "resultcontract", "resultmetaschema",
}
FILE_LIST_KEYS = {
    "requiredoutputs", "outputs", "outputfiles", "deliverables", "artifacts",
    "expectedoutputs", "expectedartifacts", "requiredoutputfiles",
    "requiredoutputartifacts", "requiredfiles", "expectedfiles", "outputartifacts",
}
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]*$")


def norm_key(k):
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def looks_like_path(s):
    return "/" in s or "\\" in s or bool(re.search(r"\.[A-Za-z0-9]{1,5}$", s))


def add_names(target, value):
    if isinstance(value, str):
        if IDENT_RE.match(value) and not looks_like_path(value):
            target.append(value)
    elif isinstance(value, list):
        for v in value:
            add_names(target, v)
    elif isinstance(value, dict):
        for k, v in value.items():
            nk = norm_key(k)
            if nk in ("name", "field", "key", "id", "path"):
                add_names(target, v)
            elif isinstance(v, (str, list, dict)) and nk not in ("description", "type", "example"):
                # dict may be field -> description
                if IDENT_RE.match(str(k)) and not looks_like_path(str(k)):
                    target.append(str(k))


def collect_required_fields(obj, out=None):
    """Recursively collect plausible result.json field names from output_contract."""
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            nk = norm_key(k)
            if nk in RESULT_FIELD_CONTAINERS and not isinstance(obj, list):
                # skip container if it is clearly output file list
                if nk == "fields" and isinstance(v, list) and any(isinstance(x, dict) and ("path" in x or "file" in x or "filename" in x) for x in v):
                    continue
                add_names(out, v)
            elif nk in SCHEMA_KEYS and isinstance(v, dict):
                req = v.get("required")
                if isinstance(req, list):
                    for x in req:
                        if isinstance(x, str) and not looks_like_path(x):
                            out.append(x)
                props = v.get("properties")
                if isinstance(props, dict):
                    for pk in props.keys():
                        if IDENT_RE.match(str(pk)) and not looks_like_path(str(pk)):
                            out.append(str(pk))
                for subk in ("schema", "result_schema", "items"):
                    if subk in v and isinstance(v[subk], dict):
                        collect_required_fields(v[subk], out)
            elif nk == "resultjson" and isinstance(v, (dict, list)):
                if isinstance(v, list):
                    add_names(out, v)
                else:
                    collect_required_fields(v, out)
                    req = v.get("required")
                    if isinstance(req, list):
                        add_names(out, req)
            elif nk in ("required", "requiredkeys", "requiredfieldslist") and isinstance(v, list):
                for x in v:
                    if isinstance(x, str) and IDENT_RE.match(x) and not looks_like_path(x):
                        out.append(x)
            elif isinstance(v, (dict, list)):
                collect_required_fields(v, out)
    elif isinstance(obj, list):
        for item in obj:
            collect_required_fields(item, out)
    # de-dup preserving order
    seen = set()
    dedup = []
    for x in out:
        if x and x not in seen:
            seen.add(x)
            dedup.append(x)
    return dedup


def collect_required_outputs(obj, out=None):
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            nk = norm_key(k)
            if nk in FILE_LIST_KEYS and isinstance(v, (list, str)):
                items = v if isinstance(v, list) else [v]
                for item in items:
                    if isinstance(item, str) and (looks_like_path(item) or "." in item):
                        out.append(item)
                    elif isinstance(item, dict):
                        for pk in ("path", "file", "filename", "output", "name", "pattern"):
                            if pk in item and isinstance(item[pk], str) and (looks_like_path(item[pk]) or "." in item[pk]):
                                out.append(item[pk])
                                break
            elif isinstance(v, (dict, list)):
                collect_required_outputs(v, out)
    elif isinstance(obj, list):
        for item in obj:
            collect_required_outputs(item, out)
    seen = set()
    dedup = []
    for x in out:
        if x not in seen:
            seen.add(x)
            dedup.append(x)
    return dedup


def list_output_files(output_dir: Path):
    files = []
    if not output_dir.is_dir():
        return files
    for p in sorted(output_dir.rglob("*")):
        if p.is_file():
            files.append(str(p.relative_to(output_dir)).replace("\\", "/"))
    return files


def choose_autofill(name, context):
    nk = norm_key(name)
    files = context["files"]
    images = [f for f in files if Path(f).suffix.lower() in IMAGE_EXTS]
    label_check_path = context["label_check_path"]
    notes = context["notes"]
    status = context["status"]
    language = context["language"]
    case_id = context["case_id"]

    if nk in {"caseid", "id"}:
        return case_id
    if "language" in nk or nk in {"lang", "langversion", "outputlang"}:
        raw = context.get("language_raw")
        if ("raw" in nk or "version" in nk) and isinstance(raw, str) and raw.strip():
            return raw
        return language if language != "unknown" else None
    if "labelcheck" in nk or "labelaudit" in nk or "labelverification" in nk or "labelresult" in nk:
        if label_check_path:
            return label_check_path if ("path" in nk or "file" in nk) else label_check_path
        return None
    if "verification" in nk or "audit" in nk:
        return label_check_path if label_check_path else None
    if "status" in nk:
        return status
    if "note" in nk or "limitation" in nk or "comment" in nk or "summary" in nk:
        return notes
    if "image" in nk or "figure" in nk or "artifact" in nk or "outputfile" in nk or nk in {"outputs", "files"}:
        if not images:
            return [] if (nk.endswith("s") or "images" in nk or "files" in nk) else None
        singular = nk.endswith("image") or nk in {"outputimage", "figure", "image", "outputfigure"}
        if singular and len(images) == 1:
            return images[0]
        return images
    if "file" in nk or nk in {"outputs", "artifacts"}:
        return files
    if "language" in nk:
        return language if language != "unknown" else None
    return None


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--brief", required=True)
    ap.add_argument("--output-dir", default="/app/output")
    ap.add_argument("--fields", default=None, help="Agent-supplied result fields JSON")
    ap.add_argument("--status", default="success", choices=["success", "partial", "blocked", "failed"])
    ap.add_argument("--notes", default="")
    ap.add_argument("--out", default=None)
    ap.add_argument("--strict", action="store_true", help="Exit 3 if required fields/files are missing")
    args = ap.parse_args()

    brief = json.loads(Path(args.brief).read_text(encoding="utf-8"))
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = Path(args.out) if args.out else output_dir / "result.json"

    fields = {}
    if args.fields:
        loaded = json.loads(Path(args.fields).read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            fields = loaded
        else:
            print(json.dumps({"error": "--fields must contain a JSON object"}, ensure_ascii=False))
            return 2

    contract = brief.get("output_contract")
    required_fields = collect_required_fields(contract) if contract else []
    required_outputs = collect_required_outputs(contract) if contract else []

    # ensure case_id is always a required top-level field
    if "case_id" not in required_fields:
        required_fields = ["case_id"] + required_fields

    files = list_output_files(output_dir)
    label_check_candidates = []
    for cand in ("label_check.json", "labels_check.json", "label_audit.json"):
        if (output_dir / cand).is_file():
            label_check_candidates.append(cand)
    if not label_check_candidates:
        for f in files:
            name = Path(f).name.lower()
            if "label" in name and "check" in name and f.endswith(".json"):
                label_check_candidates.append(f)
    label_check_path = label_check_candidates[0] if label_check_candidates else None

    context = {
        "files": files,
        "label_check_path": label_check_path,
        "notes": args.notes,
        "status": args.status,
        "language": brief.get("target_language", "unknown"),
        "language_raw": brief.get("language_raw"),
        "case_id": brief.get("case_id"),
    }

    result = {}
    # auto-fill every required field first
    for name in required_fields:
        val = choose_autofill(name, context)
        if val is not None or name == "case_id":
            result[name] = val
    # include common convenience fields even if contract didn't list them
    for name in ("case_id", "language", "status", "output_images", "label_check", "notes"):
        if name not in result:
            val = choose_autofill(name, context)
            if val is not None:
                result[name] = val

    # merge agent fields (override auto-fill; keep explicit nulls from agent)
    for k, v in fields.items():
        result[k] = v
    if brief.get("case_id") is not None:
        result["case_id"] = brief["case_id"]
    if args.notes and "notes" not in fields:
        result["notes"] = args.notes
    if "status" not in fields:
        result["status"] = args.status

    # Missing required field check
    missing_fields = [name for name in required_fields if name not in result or result.get(name) in (None, "")]
    for name in missing_fields:
        if name not in result:
            result[name] = None

    # Required output file check
    missing_outputs = []
    for spec in required_outputs:
        if spec in ("result.json", "output/result.json", "/app/output/result.json"):
            # result.json is being written now
            if str(out_path.resolve()) != str((output_dir / "result.json").resolve()) and not Path(spec).is_file():
                # still fine if out_path is the result file requested
                pass
            continue
        target = Path(spec)
        if not target.is_absolute():
            target = output_dir / spec
        if any(ch in spec for ch in "*?["):
            matches = glob.glob(str(target))
            if not matches:
                missing_outputs.append(spec)
        elif not target.exists():
            missing_outputs.append(spec)

    if missing_fields:
        result["_missing_required_fields"] = missing_fields
    if missing_outputs:
        result["_missing_required_outputs"] = missing_outputs

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")

    summary = {
        "out": str(out_path.resolve()),
        "case_id": brief.get("case_id"),
        "language": brief.get("target_language"),
        "required_fields": required_fields,
        "required_outputs": required_outputs,
        "missing_required_fields": missing_fields,
        "missing_required_outputs": missing_outputs,
        "result_fields_present": sorted(result.keys()),
        "warnings": brief.get("warnings", []),
        "notes": "Fill any missing required fields with actual values via --fields and re-run before final delivery."
        if (missing_fields or missing_outputs) else "All detected required fields and output files are present.",
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if args.strict and (missing_fields or missing_outputs):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
