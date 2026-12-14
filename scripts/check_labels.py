#!/usr/bin/env python3
"""Verify rendered label text against the case brief.

Compares Unicode text per label and language after ignoring line-wrap whitespace,
checks language completeness, old-wrong-text residue, and required scientific
symbols. Standard library only.

Rendered JSON accepted forms:
  {"labels": {"L1": {"zh": "...", "en": "..."}}}
  {"labels": [{"id": "L1", "zh": "...", "en": "..."}]}
  {"labels": {"L1": "single-language text"}}
  {"L1": {"zh": "...", "en": "..."}}
  {"L1": "single-language text"}
"""
from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import unicodedata
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

LANG_KEYS = {
    "zh": {"zh", "zhtext", "chinese", "chinesetext", "cn", "cntext"},
    "en": {"en", "entext", "english", "englishtext"},
}
SINGLE_KEYS = {"text", "rendered", "value", "final", "output", "string", "label"}
SYMBOLS = "°ºμµ×−±·²³⁻¹⁰⁴⁵⁶⁷⁸⁹₀₁₂₃₄₅₆₇₈₉Δαβθ≤≥≈Å‰"


def norm_key(k):
    return re.sub(r"[^a-z0-9]", "", str(k).lower())


def has_cjk(s):
    for ch in s or "":
        if unicodedata.east_asian_width(ch) in ("W", "F") or 0x4E00 <= ord(ch) <= 0x9FFF:
            if ch not in "，。、；：？！（）《》【】「」『』“”‘’％‰ °º×−±·":
                return True
    return False


def normalize_text(text, lang="en"):
    if text is None:
        return ""
    s = unicodedata.normalize("NFC", str(text))
    s = s.replace("\u00a0", " ").replace("\r\n", "\n").replace("\r", "\n")
    if lang == "zh":
        # wrapped Chinese lines join without spaces; keep intentional spaces
        s = re.sub(r"\s*\n\s*", "", s)
    else:
        s = re.sub(r"\s*\n\s*", " ", s)
    s = re.sub(r"[ \t]+", " ", s).strip()
    return s


def first_diff(a, b):
    n = min(len(a), len(b))
    for i in range(n):
        if a[i] != b[i]:
            return i, a[max(0, i - 8):i + 12], b[max(0, i - 8):i + 12]
    if len(a) != len(b):
        i = n
        return i, a[max(0, i - 8):i + 12], b[max(0, i - 8):i + 12]
    return -1, "", ""


def normalize_rendered(rendered_raw):
    """Return ({id: entry}, warnings). Entry is str or dict."""
    out = {}
    warnings = []
    if rendered_raw is None:
        return out, ["rendered JSON is empty"]
    if isinstance(rendered_raw, dict) and "labels" in rendered_raw:
        rendered_raw = rendered_raw["labels"]
    if isinstance(rendered_raw, list):
        for i, item in enumerate(rendered_raw):
            if isinstance(item, dict):
                lid = None
                for k in ("id", "label_id", "labelId", "key", "name"):
                    if k in item and item[k] is not None:
                        lid = str(item[k])
                        break
                if lid is None:
                    lid = f"L{i + 1}"
                    warnings.append(f"rendered list item {i} has no id; guessed {lid}")
                out[lid] = item
            elif isinstance(item, str):
                lid = f"L{i + 1}"
                out[lid] = item
                warnings.append(f"rendered list item {i} is a bare string; assigned {lid}")
    elif isinstance(rendered_raw, dict):
        for k, v in rendered_raw.items():
            out[str(k)] = v
    else:
        warnings.append(f"unsupported rendered JSON root type: {type(rendered_raw).__name__}")
    return out, warnings


def extract_rendered_lang(entry, lang):
    if entry is None:
        return None
    if isinstance(entry, str):
        return entry
    if isinstance(entry, (int, float)):
        return str(entry)
    if isinstance(entry, dict):
        for k, v in entry.items():
            if norm_key(k) in LANG_KEYS.get(lang, set()):
                if isinstance(v, str):
                    return v
        # nested translations/lang map
        for container in ("translations", "bilingual", "languages", "lang_map", "langmap"):
            sub = entry.get(container)
            if isinstance(sub, dict):
                for k, v in sub.items():
                    if norm_key(k) in LANG_KEYS.get(lang, set()) and isinstance(v, str):
                        return v
        if lang in ("zh", "en"):
            # single language entry fallback
            for k, v in entry.items():
                if norm_key(k) in SINGLE_KEYS and isinstance(v, str):
                    return v
    return None


def explicit_lang_keys_present(entry):
    if not isinstance(entry, dict):
        return False
    all_lang_keys = LANG_KEYS["zh"] | LANG_KEYS["en"]
    for k in entry.keys():
        if norm_key(k) in all_lang_keys:
            return True
    for container in ("translations", "bilingual", "languages", "lang_map", "langmap"):
        sub = entry.get(container)
        if isinstance(sub, dict):
            for k in sub.keys():
                if norm_key(k) in all_lang_keys:
                    return True
    return False


def single_text_of(entry):
    if isinstance(entry, str):
        return entry
    if isinstance(entry, dict):
        for k, v in entry.items():
            if norm_key(k) in SINGLE_KEYS and isinstance(v, str):
                return v
    return None


def entry_has_lang(entry, lang):
    if isinstance(entry, dict):
        for k in entry.keys():
            if norm_key(k) in LANG_KEYS.get(lang, set()):
                return True
        for container in ("translations", "bilingual", "languages", "lang_map", "langmap"):
            sub = entry.get(container)
            if isinstance(sub, dict):
                for k in sub.keys():
                    if norm_key(k) in LANG_KEYS.get(lang, set()):
                        return True
    return False


def expected_for_label(label, language):
    zh = label.get("zh")
    en = label.get("en")
    corrected = label.get("corrected")
    original = label.get("original")
    warnings = []
    if language == "bilingual":
        exp = {}
        if zh:
            exp["zh"] = zh
        if en:
            exp["en"] = en
        # infer from corrected if a pair member is missing
        if "en" not in exp and corrected and not has_cjk(corrected) and corrected != zh:
            exp["en"] = corrected
            warnings.append("en missing in brief; used corrected as English")
        if "zh" not in exp and corrected and has_cjk(corrected) and corrected != en:
            exp["zh"] = corrected
            warnings.append("zh missing in brief; used corrected as Chinese")
        if not exp and corrected:
            exp["bilingual"] = corrected
        elif not exp and original:
            exp["bilingual"] = original
            warnings.append("bilingual label has no zh/en/corrected; using original")
        return exp, warnings
    if language == "zh":
        t = zh if zh else corrected
        if not t:
            warnings.append("no Chinese text found; using original")
            t = original or ""
        return {"zh": t}, warnings
    if language == "en":
        t = en if en else corrected
        if not t:
            warnings.append("no English text found; using original")
            t = original or ""
        return {"en": t}, warnings
    t = corrected or zh or en or original or ""
    warnings.append("unknown language; comparing single text")
    return {"default": t}, warnings


def infer_language(brief, rendered):
    lang = brief.get("target_language", "unknown")
    if lang in ("zh", "en", "bilingual"):
        return lang
    # infer from rendered entries having both zh and en keys
    has_zh = has_en = False
    for entry in rendered.values():
        if isinstance(entry, dict):
            if entry_has_lang(entry, "zh"):
                has_zh = True
            if entry_has_lang(entry, "en"):
                has_en = True
    if has_zh and has_en:
        return "bilingual"
    if has_zh:
        return "zh"
    if has_en:
        return "en"
    return "en"


def compare_label(label, entry, language):
    lid = str(label.get("id"))
    exp, exp_warnings = expected_for_label(label, language)
    issues = []
    checks = []
    if entry is None:
        return {
            "id": lid,
            "status": "fail",
            "expected": exp,
            "rendered": None,
            "issues": ["label not found in rendered JSON"],
            "checks": [],
            "warnings": exp_warnings,
        }
    combined = None
    if language == "bilingual" and not explicit_lang_keys_present(entry):
        combined = single_text_of(entry)
    # language purity: rendered must not contain extra language keys when only one expected
    if language in ("zh", "en") and isinstance(entry, dict):
        other = "en" if language == "zh" else "zh"
        if entry_has_lang(entry, other):
            val = extract_rendered_lang(entry, other)
            if val not in (None, ""):
                issues.append(f"extra language '{other}' supplied for {language}-only case")

    for lang, exp_text in exp.items():
        if combined is not None and lang in ("zh", "en"):
            exp_norm = normalize_text(exp_text, "zh" if lang == "zh" else "en")
            joined_zh = normalize_text(combined, "zh")
            joined_en = normalize_text(combined, "en")
            if exp_norm and (exp_norm in joined_zh or exp_norm in joined_en):
                checks.append({"lang": lang, "status": "pass", "text": exp_norm, "match_mode": "combined_substring"})
            else:
                issues.append(f"{lang} text missing from combined bilingual rendered text: expected '{exp_norm}'")
                checks.append({"lang": lang, "status": "fail", "expected": exp_norm, "rendered": joined_en, "reason": "not in combined text"})
            continue
        rend = extract_rendered_lang(entry, lang if lang != "default" else "en")
        if rend is None and lang == "bilingual":
            # if entry is a single string or has text key
            if isinstance(entry, str):
                rend = entry
            elif isinstance(entry, dict):
                for k, v in entry.items():
                    if norm_key(k) in SINGLE_KEYS and isinstance(v, str):
                        rend = v
                        break
        if rend is None:
            issues.append(f"missing rendered {lang} text")
            checks.append({"lang": lang, "status": "fail", "reason": "missing"})
            continue
        e_norm = normalize_text(exp_text, "zh" if lang in ("zh", "bilingual") and has_cjk(exp_text) else ("en" if lang == "en" else lang))
        r_norm = normalize_text(rend, "zh" if lang == "zh" else ("en" if lang == "en" else ("zh" if has_cjk(exp_text) and not has_cjk(re.sub(r'[A-Za-z]', '', exp_text)) else "en")))
        if e_norm == r_norm:
            checks.append({"lang": lang, "status": "pass", "text": e_norm})
        else:
            pos, ea, ra = first_diff(e_norm, r_norm)
            issues.append(f"{lang} text mismatch at char {pos}: expected …{ea}… got …{ra}…")
            checks.append({
                "lang": lang,
                "status": "fail",
                "expected": e_norm,
                "rendered": r_norm,
                "first_diff_index": pos,
                "diff_expected_context": ea,
                "diff_rendered_context": ra,
            })
            # specific diagnostics
            missing_syms = [c for c in dict.fromkeys(e_norm) if c in SYMBOLS and c not in r_norm]
            if missing_syms:
                issues.append("missing scientific symbol(s): " + " ".join(missing_syms))

    # old wrong text residue
    original = label.get("original")
    if original:
        expected_variants = []
        for t in exp.values():
            expected_variants.append(normalize_text(t, "zh"))
            expected_variants.append(normalize_text(t, "en"))
        for lang, exp_text in exp.items():
            rend = extract_rendered_lang(entry, lang if lang != "default" else "en")
            if rend is None and isinstance(entry, str):
                rend = entry
            if rend is None:
                continue
            lang_norm = "zh" if lang == "zh" else "en"
            o_norm = normalize_text(original, lang_norm)
            r_norm = normalize_text(rend, lang_norm)
            # If the "old" text is legitimately part of any expected language
            # version (e.g., a label unchanged in English inside a bilingual
            # block), do not treat its presence as wrong-text residue.
            legit = any(o_norm and (o_norm == ev or o_norm in ev) for ev in expected_variants)
            if o_norm and not legit and o_norm in r_norm:
                msg = f"old text residue '{original}' present in {lang} rendered text"
                if msg not in issues:
                    issues.append(msg)

    status = "pass" if not issues else "fail"
    return {
        "id": lid,
        "status": status,
        "expected": exp,
        "rendered": entry if isinstance(entry, (str, dict)) else str(entry),
        "checks": checks,
        "issues": issues,
        "warnings": exp_warnings,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--brief", required=True, help="input_brief.json")
    ap.add_argument("--rendered", required=True, help="rendered_labels.json")
    ap.add_argument("--out", default=None, help="Output label_check.json")
    ap.add_argument("--language", default=None, help="Override language: zh|en|bilingual")
    args = ap.parse_args()

    brief = json.loads(Path(args.brief).read_text(encoding="utf-8"))
    rendered_raw = json.loads(Path(args.rendered).read_text(encoding="utf-8"))
    rendered, r_warnings = normalize_rendered(rendered_raw)
    language = args.language or infer_language(brief, rendered)
    labels = brief.get("labels", [])

    results = []
    all_warnings = list(brief.get("warnings", [])) + r_warnings
    for lab in labels:
        lid = str(lab.get("id"))
        entry = rendered.get(lid)
        if entry is None:
            # tolerate numeric/case difference
            for k, v in rendered.items():
                if str(k).lower() == lid.lower():
                    entry = v
                    break
        result = compare_label(lab, entry, language)
        results.append(result)
        all_warnings.extend(result.get("warnings", []))

    brief_ids = {str(l.get("id")) for l in labels}
    extra_ids = [k for k in rendered.keys() if str(k) not in brief_ids]
    if extra_ids:
        all_warnings.append("rendered JSON contains extra label ids not in brief: " + ", ".join(sorted(map(str, extra_ids))))

    passed = sum(1 for r in results if r["status"] == "pass")
    failed = len(results) - passed
    report = {
        "case_id": brief.get("case_id"),
        "language": language,
        "checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "summary": {
            "total": len(results),
            "passed": passed,
            "failed": failed,
            "warnings": len(all_warnings),
            "all_passed": failed == 0 and len(results) > 0,
        },
        "passed": failed == 0 and len(results) > 0,
        "labels": results,
        "warnings": all_warnings,
        "method": "Exact Unicode comparison (NFC, line-wrap whitespace ignored) against the strings in input_brief.json; plus language completeness, extra-language, old-text residue, and scientific-symbol checks.",
    }
    out_text = json.dumps(report, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(out_text, encoding="utf-8")
    print(out_text)
    return 0 if report["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
