"""Deterministic PBIR/TMDL comparison and low-risk CSX validation."""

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


def pbir_evidence(folder):
    pages_root = folder / "definition" / "pages"
    if not pages_root.exists():
        legacy = folder / "report.json"
        if legacy.exists():
            try:
                sections = read_json(legacy)["sections"]
                pages = {
                    str(index): {"name": f"Page {index + 1}", "visuals": {
                        f"visual{visual_index}": {} for visual_index in range(len(section["visualContainers"]))
                    }}
                    for index, section in enumerate(sections)
                }
                return {"kind": "legacy", "pages": pages, "error": None}
            except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
                return {"kind": "legacy", "pages": {}, "error": str(error)}
        return {"kind": "unknown", "pages": {}, "error": "No PBIR or legacy report definition found"}
    try:
        page_order = read_json(pages_root / "pages.json").get("pageOrder", [])
        pages = {}
        for page_dir in sorted(pages_root.iterdir()):
            if not page_dir.is_dir():
                continue
            page_json = read_json(page_dir / "page.json")
            visual_root = page_dir / "visuals"
            visuals = {}
            if visual_root.exists():
                for visual_dir in sorted(visual_root.iterdir()):
                    visual_file = visual_dir / "visual.json"
                    if visual_file.exists():
                        visuals[visual_dir.name] = read_json(visual_file)
            pages[page_dir.name] = {
                "name": page_json.get("name", page_dir.name),
                "visuals": visuals,
            }
        if not isinstance(page_order, list):
            raise ValueError("PBIR pageOrder must be an array")
        return {"kind": "pbir", "page_order": page_order, "pages": pages, "error": None}
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as error:
        return {"kind": "pbir", "pages": {}, "error": str(error)}


def tmdl_evidence(folder):
    table_root = folder / "definition" / "tables"
    tables = {}
    if table_root.exists():
        for path in sorted(table_root.glob("*.tmdl")):
            tables[path.name] = path.read_text(encoding="utf-8-sig")
    return {"tables": tables}


def finding(rule, status, evidence, artifact):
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
            findings.append(finding("malformed_definition", "fail", evidence["error"], "PBIR"))
    left_pages, right_pages = left["pages"], right["pages"]
    for page_id in sorted(set(left_pages) | set(right_pages)):
        if page_id not in left_pages:
            findings.append(finding("page_added", "warning", page_id, "PBIR"))
        elif page_id not in right_pages:
            findings.append(finding("page_removed", "fail", page_id, "PBIR"))
        else:
            left_visuals = left_pages[page_id]["visuals"]
            right_visuals = right_pages[page_id]["visuals"]
            if set(left_visuals) != set(right_visuals):
                findings.append(finding("visual_set_changed", "warning", {
                    "page": page_id,
                    "added": sorted(set(right_visuals) - set(left_visuals)),
                    "removed": sorted(set(left_visuals) - set(right_visuals)),
                }, "PBIR"))
            for visual_id in sorted(set(left_visuals) & set(right_visuals)):
                if left_visuals[visual_id] != right_visuals[visual_id]:
                    findings.append(finding("visual_modified", "warning", {
                        "page": page_id,
                        "visual": visual_id,
                    }, "PBIR"))
    return findings


def compare_tmdl(left_folder, right_folder):
    left, right = tmdl_evidence(left_folder), tmdl_evidence(right_folder)
    findings = []
    for file_name in sorted(set(left["tables"]) | set(right["tables"])):
        if file_name not in left["tables"]:
            findings.append(finding("table_added", "warning", file_name, "TMDL"))
        elif file_name not in right["tables"]:
            findings.append(finding("table_removed", "fail", file_name, "TMDL"))
        elif left["tables"][file_name] != right["tables"][file_name]:
            findings.append(finding("table_modified", "warning", file_name, "TMDL"))
            left_text, right_text = left["tables"][file_name], right["tables"][file_name]
            if re.findall(r"(?im)^measure\s+", left_text) != re.findall(r"(?im)^measure\s+", right_text):
                findings.append(finding("measure_change", "warning", file_name, "TMDL"))
            if re.search(r"(?i)dataType", left_text) != re.search(r"(?i)dataType", right_text):
                findings.append(finding("changed_data_type", "fail", file_name, "TMDL"))
    return findings


def audit(args):
    rules = read_json(ROOT / "config/fabric_audit_rules.json")
    manifest = read_json(ROOT / args.manifest)
    candidate_report = ROOT / manifest["report_path"]
    candidate_model = ROOT / manifest["semantic_model_path"]
    findings = []
    report = pbir_evidence(candidate_report)
    if report["error"]:
        findings.append(finding("malformed_definition", "fail", report["error"], "PBIR"))
    if len(report["pages"]) < rules["pbir"]["minimum_report_pages"]:
        findings.append(finding("minimum_report_pages", "fail", len(report["pages"]), "PBIR"))
    for page_id, page in report["pages"].items():
        visual_count = len(page["visuals"])
        if visual_count >= rules["pbir"]["maximum_visuals_per_page_exclusive"]:
            findings.append(finding("maximum_visuals_per_page", "fail", {
                "page": page_id,
                "visual_count": visual_count,
            }, "PBIR"))
    table_count = len(tmdl_evidence(candidate_model)["tables"])
    if table_count < rules["tmdl"]["minimum_tables"]:
        findings.append(finding("minimum_semantic_model_tables", "fail", table_count, "TMDL"))
    with tempfile.TemporaryDirectory() as temporary:
        baseline_root = Path(temporary)
        git_export(args.baseline_ref, baseline_root)
        baseline_report = baseline_root / manifest["report_path"]
        baseline_model = baseline_root / manifest["semantic_model_path"]
        if baseline_report.exists():
            findings.extend(compare_pbir(baseline_report, candidate_report))
        if baseline_model.exists():
            findings.extend(compare_tmdl(baseline_model, candidate_model))
    blocking = [item for item in findings if item["severity"] == "blocking"]
    result = {
        "schema_version": "1.0",
        "baseline": args.baseline_ref,
        "candidate": manifest,
        "findings": findings,
        "counts": {
            "blocking": len(blocking),
            "warning": len(findings) - len(blocking),
            "total": len(findings),
        },
        "decision": "fail" if blocking else "pass",
    }
    write_json(ROOT / args.output, result)
    print(json.dumps(result))
    return 1 if blocking else 0


def autofix(args):
    rules = read_json(ROOT / "config/fabric_audit_rules.json")
    manifest = read_json(ROOT / args.manifest)
    model = ROOT / manifest["semantic_model_path"]
    corrections = []
    if rules["corrections"]["approved_tmdl_measure_display_folder"]:
        display_folder = rules["tmdl"]["measure_display_folder"]
        table_root = model / "definition" / "tables"
        for path in sorted(table_root.glob("*.tmdl")):
            text = path.read_text(encoding="utf-8-sig")
            updated = re.sub(
                r"(?m)^([ \t]*measure[ \t]+.*)$",
                lambda match: match.group(1) if "displayFolder" in match.group(1)
                else match.group(1) + f"\n\tdisplayFolder: '{display_folder}'",
                text,
            )
            if updated != text:
                path.write_text(updated, encoding="utf-8")
                corrections.append({
                    "artifact": "TMDL",
                    "path": str(path.relative_to(ROOT)),
                    "correction": "measure_display_folder",
                    "value": display_folder,
                    "status": "applied",
                })
    result = {"schema_version": "1.0", "corrections": corrections, "status": "success"}
    write_json(ROOT / args.output, result)
    print(json.dumps(result))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    audit_parser = commands.add_parser("audit")
    audit_parser.add_argument("--baseline-ref", default="HEAD")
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
