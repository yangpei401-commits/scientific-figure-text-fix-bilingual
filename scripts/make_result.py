#!/usr/bin/env python3
"""Assemble and validate /app/output/result.json from the case brief and outputs.

Reads required result fields and required output files from output_contract
using tolerant key matching, merges agent-supplied fields, fills known fields
from actual files, and reports anything still missing. JSON Schema properties
remain optional unless listed in required. Nested schemas and optional hard
verification gates are supported. Standard library only.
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
                # JSON Schema `properties` describes allowed fields; only the
                # `required` array makes a field mandatory. Optional properties
                # must not be promoted to required delivery fields.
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


def iter_result_schemas(obj):
    """Yield JSON Schema objects explicitly attached to result.json contracts."""
    if isinstance(obj, dict):
        for key, value in obj.items():
            nk = norm_key(key)
            if nk in SCHEMA_KEYS and isinstance(value, dict):
                yield value
            elif isinstance(value, (dict, list)):
                yield from iter_result_schemas(value)
    elif isinstance(obj, list):
        for item in obj:
            yield from iter_result_schemas(item)


def validate_json_schema(schema, value, path="$", errors=None):
    """Small dependency-free validator for required fields and common JSON types."""
    if errors is None:
        errors = []
    if not isinstance(schema, dict):
        return errors
    expected = schema.get("type")
    if expected:
        expected_types = expected if isinstance(expected, list) else [expected]
        checks = {
            "object": lambda v: isinstance(v, dict),
            "array": lambda v: isinstance(v, list),
            "string": lambda v: isinstance(v, str),
            "number": lambda v: isinstance(v, (int, float)) and not isinstance(v, bool),
            "integer": lambda v: isinstance(v, int) and not isinstance(v, bool),
            "boolean": lambda v: isinstance(v, bool),
            "null": lambda v: v is None,
        }
        known = [checks[t] for t in expected_types if t in checks]
        if known and not any(check(value) for check in known):
            errors.append(f"{path}: expected type {expected_types}, got {type(value).__name__}")
            return errors
    if isinstance(value, dict):
        required = schema.get("required", [])
        if isinstance(required, list):
            for key in required:
                if isinstance(key, str) and key not in value:
                    errors.append(f"{path}: missing required nested field '{key}'")
        properties = schema.get("properties", {})
        if isinstance(properties, dict):
            for key, subschema in properties.items():
                if key in value:
                    validate_json_schema(subschema, value[key], f"{path}.{key}", errors)
    elif isinstance(value, list) and isinstance(schema.get("items"), dict):
        for index, item in enumerate(value):
            validate_json_schema(schema["items"], item, f"{path}[{index}]", errors)
    return errors


def first_report_path(explicit, candidates):
    if explicit:
        return Path(explicit)
    for candidate in candidates:
        path = Path(candidate)
        if path.is_file():
            return path
    return Path(candidates[0]) if candidates else None


def check_verification_reports(args, output_dir, label_check_path):
    """Return hard-gate errors and the exact reports used."""
    if not args.require_verification:
        return [], {}
    work_dir = output_dir.parent / "work"
    label_candidates = [output_dir / label_check_path] if label_check_path else []
    label_path = first_report_path(args.label_check, label_candidates)
    preservation_path = first_report_path(args.preservation_report, [
        output_dir / "preservation_report.json", work_dir / "preservation_report.json",
    ])
    composite_path = first_report_path(args.composite_report, [
        output_dir / "composite_summary.json", work_dir / "composite_summary.json",
    ])
    reports = {
        "label_check": str(label_path) if label_path else None,
        "preservation": str(preservation_path) if preservation_path else None,
        "composite": str(composite_path) if composite_path else None,
    }
    errors = []
    loaded = {}
    for name, path in (("label_check", label_path), ("preservation", preservation_path), ("composite", composite_path)):
        if path is None or not path.is_file():
            errors.append(f"{name}: required report is missing")
            continue
        try:
            loaded[name] = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:
            errors.append(f"{name}: cannot read {path}: {exc}")
    if "label_check" in loaded:
        data = loaded["label_check"]
        passed = data.get("all_passed") if isinstance(data, dict) else False
        if passed is None and isinstance(data, dict):
            passed = (data.get("summary") or {}).get("all_passed")
        if passed is not True:
            errors.append("label_check: labels are incomplete or do not match the supplied text")
    if "preservation" in loaded:
        if loaded["preservation"].get("passed") is not True:
            errors.append("preservation: pixels outside the declared edit boxes changed")
    if "composite" in loaded:
        data = loaded["composite"]
        failed = [p.get("id") for p in data.get("patches", []) if p.get("fits") is not True]
        if data.get("all_passed") is not True or failed:
            errors.append(f"composite: label fitting/rotation checks failed for {failed or 'unknown patches'}")
    return errors, reports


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
    ap.add_argument("--strict", action="store_true", help="Exit 3 if required fields/files or schema validation fail")
    ap.add_argument("--require-verification", action="store_true", help="Require passing label, preservation and composite reports; exit 4 on failure")
    ap.add_argument("--label-check", default=None, help="Path to label_check.json")
    ap.add_argument("--preservation-report", default=None, help="Path to preservation_report.json")
    ap.add_argument("--composite-report", default=None, help="Path to composite_summary.json")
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

    verification_errors, verification_reports = check_verification_reports(args, output_dir, label_check_path)
    effective_status = "failed" if verification_errors and args.status == "success" else args.status

    context = {
        "files": files,
        "label_check_path": label_check_path,
        "notes": args.notes,
        "status": effective_status,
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
        result["status"] = effective_status

    # Validate the assembled object against every explicitly declared result schema.
    schema_errors = []
    for schema in iter_result_schemas(contract):
        validate_json_schema(schema, result, "$", schema_errors)
    if schema_errors:
        result["_schema_errors"] = schema_errors
        if result.get("status") == "success":
            result["status"] = "failed"
    if verification_errors:
        result["_verification_errors"] = verification_errors
        result["_verification_reports"] = verification_reports
        result["status"] = "failed"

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
        "schema_errors": schema_errors,
        "verification_errors": verification_errors,
        "verification_reports": verification_reports,
        "result_fields_present": sorted(result.keys()),
        "warnings": brief.get("warnings", []),
        "notes": "Verification reports failed or are missing; inspect _verification_errors."
        if verification_errors else (
            "Result schema validation failed; inspect _schema_errors."
            if schema_errors else (
                "Fill any missing required fields with actual values via --fields and re-run before final delivery."
                if (missing_fields or missing_outputs) else "All detected required fields, schemas, outputs and requested verification checks are satisfied."
            )
        ),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    if verification_errors:
        return 4
    if args.strict and (missing_fields or missing_outputs or schema_errors):
        return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
