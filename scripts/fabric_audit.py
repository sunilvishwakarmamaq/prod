"""Deterministic PBIR/TMDL comparison and low-risk metadata corrections."""

import argparse
import io
import json
import re
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path


ROOT = Path.cwd()
BLOCK_RULES = {
    "malformed_definition",
    "missing_model_binding",
    "changed_dax",
    "changed_relationship",
    "changed_security",
    "changed_data_type",
    "changed_filter",
}


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def git_export(ref, destination):
    result = subprocess.run(
        ["git", "archive", "--format=tar", ref],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        check=False,
    )
    if result.returncode:
        raise ValueError(result.stderr.decode("utf-8", "replace").strip())
    with tarfile.open(fileobj=io.BytesIO(result.stdout), mode="r:") as archive:
        archive.extractall(destination)


def flatten(value, prefix=""):
    values = {}
    if isinstance(value, dict):
        for key in sorted(value):
            child = f"{prefix}.{key}" if prefix else key
            values.update(flatten(value[key], child))
    elif isinstance(value, list):
        values[prefix] = json.dumps(value, sort_keys=True)
    else:
        values[prefix] = value
    return values


def pbir_evidence(folder):
    pages_root = folder / "definition" / "pages"
    report_json = folder / "definition" / "report.json"
    result = {"kind": "unknown", "pages": {}, "report": {}, "filters": {}, "binding": {}, "error": None}
    pbir = read_json(folder / "definition.pbir") if (folder / "definition.pbir").exists() else None
    if pbir:
        result["binding"] = pbir.get("datasetReference", {})
    if report_json.exists():
        result["report"] = read_json(report_json)
    if not pages_root.exists():
        legacy = folder / "report.json"
        if legacy.exists():
            try:
                sections = read_json(legacy)["sections"]
                result["kind"] = "legacy"
                for index, section in enumerate(sections):
                    visuals = {}
                    for visual_index, visual in enumerate(section.get("visualContainers", [])):
                        visuals[f"visual{visual_index}"] = visual
                    result["pages"][str(index)] = {
                        "name": section.get("displayName", f"Page {index + 1}"),
                        "metadata": section,
                        "visuals": visuals,
                        "dimensions": {"width": section.get("width"), "height": section.get("height")},
                        "visibility": section.get("visibility"),
                    }
                return result
            except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
                result["error"] = str(error)
                return result
        result["error"] = "No PBIR or legacy report definition found"
        return result
    try:
        result["kind"] = "pbir"
        page_order = read_json(pages_root / "pages.json").get("pageOrder", [])
        if not isinstance(page_order, list):
            raise ValueError("PBIR pageOrder must be an array")
        result["page_order"] = page_order
        for page_dir in sorted(pages_root.iterdir()):
            if not page_dir.is_dir():
                continue
            metadata = read_json(page_dir / "page.json")
            visuals = {}
            visual_root = page_dir / "visuals"
            if visual_root.exists():
                for visual_dir in sorted(visual_root.iterdir()):
                    visual_file = visual_dir / "visual.json"
                    if not visual_file.exists():
                        raise ValueError(f"Missing visual definition: {visual_file.relative_to(folder)}")
                    visuals[visual_dir.name] = read_json(visual_file)
            result["pages"][page_dir.name] = {
                "name": metadata.get("name", metadata.get("displayName", page_dir.name)),
                "metadata": metadata,
                "visuals": visuals,
                "dimensions": {
                    "width": metadata.get("width"),
                    "height": metadata.get("height"),
                },
                "visibility": metadata.get("visibility"),
            }
        return result
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        result["error"] = str(error)
        return result


def finding(rule, status, evidence, artifact="PBIR"):
    return {
        "rule": rule,
        "status": status,
        "severity": "blocking" if status == "fail" else "warning",
        "evidence": evidence,
        "artifact": artifact,
    }


def compare_pbir(left_folder, right_folder):
    left, right = pbir_evidence(left_folder), pbir_evidence(right_folder)
    findings = []
    for evidence in (left, right):
        if evidence["error"]:
            findings.append(finding("malformed_definition", "fail", evidence["error"]))
    if left.get("report") != right.get("report"):
        findings.append(finding("report_theme_or_format_modified", "warning", "definition/report.json changed"))
    if left.get("binding") != right.get("binding"):
        findings.append(finding("missing_model_binding", "fail", {
            "baseline": left.get("binding"),
            "candidate": right.get("binding"),
        }))
    if left.get("page_order") != right.get("page_order"):
        findings.append(finding("page_order_modified", "warning", {
            "baseline": left.get("page_order"),
            "candidate": right.get("page_order"),
        }))
    left_pages, right_pages = left["pages"], right["pages"]
    for page_id in sorted(set(left_pages) | set(right_pages)):
        if page_id not in left_pages:
            findings.append(finding("page_added", "warning", page_id))
            continue
        if page_id not in right_pages:
            findings.append(finding("page_removed", "fail", page_id))
            continue
        left_page, right_page = left_pages[page_id], right_pages[page_id]
        if left_page["name"] != right_page["name"]:
            findings.append(finding("page_renamed", "warning", {
                "page": page_id,
                "baseline": left_page["name"],
                "candidate": right_page["name"],
            }))
        if left_page["dimensions"] != right_page["dimensions"]:
            findings.append(finding("page_dimensions_modified", "warning", {
                "page": page_id,
                "baseline": left_page["dimensions"],
                "candidate": right_page["dimensions"],
            }))
        if left_page["visibility"] != right_page["visibility"]:
            findings.append(finding("page_visibility_modified", "warning", {
                "page": page_id,
                "baseline": left_page["visibility"],
                "candidate": right_page["visibility"],
            }))
        left_visuals, right_visuals = left_page["visuals"], right_page["visuals"]
        for visual_id in sorted(set(left_visuals) - set(right_visuals)):
            findings.append(finding("visual_removed", "warning", {"page": page_id, "visual": visual_id}))
        for visual_id in sorted(set(right_visuals) - set(left_visuals)):
            findings.append(finding("visual_added", "warning", {"page": page_id, "visual": visual_id}))
        for visual_id in sorted(set(left_visuals) & set(right_visuals)):
            left_flat, right_flat = flatten(left_visuals[visual_id]), flatten(right_visuals[visual_id])
            if left_flat == right_flat:
                continue
            evidence = {"page": page_id, "visual": visual_id, "changed_paths": []}
            for path in sorted(set(left_flat) | set(right_flat)):
                if left_flat.get(path) != right_flat.get(path):
                    evidence["changed_paths"].append(path)
            category = "visual_modified"
            if any(re.search(r"(filter|slicer|query|field|measure)", path, re.I) for path in evidence["changed_paths"]):
                category = "changed_filter"
            elif any(re.search(r"(position|size|x|y|width|height|font|color|background|theme|alignment)", path, re.I) for path in evidence["changed_paths"]):
                category = "layout_format_modified"
            findings.append(finding(category, "fail" if category == "changed_filter" else "warning", evidence))
    return findings


def tmdl_evidence(folder):
    evidence = {}
    for path in sorted(folder.rglob("*.tmdl")):
        evidence[path.relative_to(folder).as_posix()] = path.read_text(encoding="utf-8-sig")
    return evidence


def tmdl_objects(text):
    objects = {"measures": {}, "columns": {}, "tables": {}, "relationships": {}, "roles": {}, "partitions": {}, "expressions": {}}
    for match in re.finditer(r"(?im)^([ \t]*)(table|measure|column|relationship|role|partition|expression)\s+(.+)$", text):
        kind = match.group(2).lower()
        name = match.group(3).strip().rstrip()
        block_end = re.search(r"(?m)^\S", text[match.end():])
        end = match.end() + block_end.start() if block_end else len(text)
        block = text[match.start():end]
        key = f"{kind}:{name}"
        if kind in ("table", "measure", "column", "relationship", "role", "partition", "expression"):
            plural = {
                "table": "tables", "measure": "measures", "column": "columns",
                "relationship": "relationships", "role": "roles",
                "partition": "partitions", "expression": "expressions",
            }[kind]
            objects[plural][key] = block
    return objects


def compare_tmdl(left_folder, right_folder):
    left, right = tmdl_evidence(left_folder), tmdl_evidence(right_folder)
    findings = []
    for path in sorted(set(left) | set(right)):
        if path not in left:
            findings.append(finding("tmdl_object_added", "warning", path, "TMDL"))
            continue
        if path not in right:
            findings.append(finding("tmdl_object_removed", "fail", path, "TMDL"))
            continue
        if left[path] == right[path]:
            continue
        left_text, right_text = left[path], right[path]
        left_objects, right_objects = tmdl_objects(left_text), tmdl_objects(right_text)
        for kind in ("tables", "measures", "columns", "relationships", "roles", "partitions", "expressions"):
            left_values, right_values = left_objects[kind], right_objects[kind]
            for name in sorted(set(left_values) | set(right_values)):
                if name not in left_values:
                    findings.append(finding(f"{kind[:-1]}_added" if kind.endswith("s") else "tmdl_object_added", "warning", {"file": path, "object": name}, "TMDL"))
                elif name not in right_values:
                    findings.append(finding(f"{kind[:-1]}_removed" if kind.endswith("s") else "tmdl_object_removed", "fail", {"file": path, "object": name}, "TMDL"))
                elif left_values[name] != right_values[name]:
                    if kind == "measures" or kind == "expressions":
                        rule = "changed_dax"
                    elif kind == "relationships":
                        rule = "changed_relationship"
                    elif kind == "roles":
                        rule = "changed_security"
                    elif kind == "columns":
                        rule = "changed_data_type"
                    else:
                        rule = "tmdl_object_modified"
                    status = "fail" if rule in BLOCK_RULES else "warning"
                    findings.append(finding(rule, status, {"file": path, "object": name}, "TMDL"))
    return findings


def validate_candidate(report, model, rules):
    findings = []
    evidence = pbir_evidence(report)
    if evidence["error"]:
        findings.append(finding("malformed_definition", "fail", evidence["error"]))
    if len(evidence["pages"]) < rules["pbir"]["minimum_report_pages"]:
        findings.append(finding("minimum_report_pages", "fail", len(evidence["pages"])))
    for page_id, page in evidence["pages"].items():
        visual_count = len(page["visuals"])
        if visual_count >= rules["pbir"]["maximum_visuals_per_page_exclusive"]:
            findings.append(finding("maximum_visuals_per_page", "fail", {
                "page": page_id,
                "visual_count": visual_count,
            }))
    table_count = sum(path.name.endswith(".tmdl") for path in (model / "definition" / "tables").glob("*.tmdl")) if (model / "definition" / "tables").exists() else 0
    if table_count < rules["tmdl"]["minimum_tables"]:
        findings.append(finding("minimum_semantic_model_tables", "fail", table_count, "TMDL"))
    return findings


def audit(args):
    rules = read_json(ROOT / "config/fabric_audit_rules.json")
    manifest = read_json(ROOT / args.manifest)
    baseline_ref = manifest.get("baseline_ref") or args.baseline_ref
    candidate_ref = manifest.get("candidate_ref") or args.candidate_ref
    candidate_report = ROOT / manifest["report_path"]
    candidate_model = ROOT / manifest["semantic_model_path"]
    findings = validate_candidate(candidate_report, candidate_model, rules)
    with tempfile.TemporaryDirectory() as temporary:
        baseline_root = Path(temporary)
        git_export(baseline_ref, baseline_root)
        baseline_report = baseline_root / manifest["report_path"]
        baseline_model = baseline_root / manifest["semantic_model_path"]
        if baseline_report.exists():
            findings.extend(compare_pbir(baseline_report, candidate_report))
        if baseline_model.exists():
            findings.extend(compare_tmdl(baseline_model, candidate_model))
    configured_blocking = set(rules.get("blocking", []))
    blocking = [
        item for item in findings
        if item["severity"] == "blocking" or item["rule"] in configured_blocking
    ]
    result = {
        "schema_version": "1.0",
        "baseline": {"ref": baseline_ref},
        "candidate": {"ref": candidate_ref, "manifest": manifest},
        "findings": findings,
        "counts": {"blocking": len(blocking), "warning": len(findings) - len(blocking), "total": len(findings)},
        "decision": "fail" if blocking else "pass",
    }
    write_json(ROOT / args.output, result)
    print(json.dumps(result))
    return 1 if blocking else 0


def measure_blocks(text):
    blocks = []
    for match in re.finditer(r"(?im)^([ \t]*)measure[ \t]+([^\r\n]+)$", text):
        line_end = text.find("\n", match.end())
        if line_end < 0:
            line_end = len(text)
        next_match = re.search(r"(?im)^[ \t]*(?:measure|column|table|calculationGroup)[ \t]+", text[line_end:])
        block_end = line_end + next_match.start() if next_match else len(text)
        blocks.append((match.start(), block_end, match.group(0), text[match.start():block_end]))
    return blocks


def autofix(args):
    rules = read_json(ROOT / "config/fabric_audit_rules.json")
    manifest = read_json(ROOT / args.manifest)
    model = ROOT / manifest["semantic_model_path"]
    corrections = []
    table_root = model / "definition" / "tables"
    correction = rules.get("corrections", {})
    for path in sorted(table_root.glob("*.tmdl")):
        text = path.read_text(encoding="utf-8-sig")
        blocks = measure_blocks(text)
        additions = []
        for start, end, declaration, block in reversed(blocks):
            insertions = []
            if correction.get("approved_tmdl_measure_display_folder"):
                if not re.search(r"(?i)displayFolder\s*:", block):
                    insertions.append(f"\tdisplayFolder: '{rules['tmdl']['measure_display_folder']}'")
            if correction.get("approved_tmdl_missing_description"):
                if not re.search(r"(?i)description\s*:", block):
                    insertions.append("\tdescription: 'CSX: Measure description pending review'")
            if correction.get("approved_tmdl_measure_format"):
                if not re.search(r"(?i)(formatString|format)\s*:", block):
                    insertions.append(f"\tformatString: '{rules['tmdl'].get('default_measure_format', '0.00')}'")
            if insertions:
                line = declaration + "\n" + "\n".join(insertions)
                text = text[:start] + text[start:].replace(declaration, line, 1)
                additions.append({"declaration": declaration.strip(), "properties": insertions})
        if text != path.read_text(encoding="utf-8-sig"):
            path.write_text(text, encoding="utf-8")
            corrections.append({"artifact": "TMDL", "path": str(path.relative_to(ROOT)), "correction": "approved_measure_metadata", "status": "applied", "details": additions})
    result = {"schema_version": "1.0", "corrections": corrections, "status": "success"}
    write_json(ROOT / args.output, result)
    print(json.dumps(result))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audit_parser = commands.add_parser("audit")
    audit_parser.add_argument("--baseline-ref", default="main")
    audit_parser.add_argument("--candidate-ref", default="")
    audit_parser.add_argument("--manifest", type=Path, required=True)
    audit_parser.add_argument("--output", type=Path, required=True)
    fix_parser = commands.add_parser("autofix")
    fix_parser.add_argument("--manifest", type=Path, required=True)
    fix_parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        return audit(args) if args.command == "audit" else autofix(args)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"Fabric audit failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
