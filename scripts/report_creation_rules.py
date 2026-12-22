"""Validate PBIR files against repository report-construction rules."""

import argparse
import json
import sys
from pathlib import Path


ROOT = Path.cwd()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def finding(rule, status, evidence):
    return {
        "rule": rule,
        "status": status,
        "severity": "blocking" if status == "fail" else "warning",
        "evidence": evidence,
        "artifact": "PBIR",
    }


def validate_report(folder, rules):
    findings = []
    report_json = folder / "definition" / "report.json"
    if not report_json.exists():
        findings.append(finding("missing_report_definition", "fail", str(report_json)))
    pages_root = folder / "definition" / "pages"
    if not pages_root.exists():
        findings.append(finding("missing_pbir_pages", "fail", str(pages_root)))
        return findings
    try:
        pages = read_json(pages_root / "pages.json")
        page_order = pages.get("pageOrder", [])
    except (OSError, json.JSONDecodeError, KeyError, TypeError) as error:
        return [finding("malformed_pages_manifest", "fail", str(error))]

    for page_dir in sorted(pages_root.iterdir()):
        if not page_dir.is_dir():
            continue
        page_path = page_dir / "page.json"
        try:
            page = read_json(page_path)
        except (OSError, json.JSONDecodeError) as error:
            findings.append(finding("malformed_page", "fail", {"page": page_dir.name, "error": str(error)}))
            continue
        width = page.get("width")
        height = page.get("height")
        if width is not None and width < rules["layout"]["minimum_page_width"]:
            findings.append(finding("page_width_below_standard", "warning", {"page": page_dir.name, "width": width}))
        if height is not None and height < rules["layout"]["minimum_page_height"]:
            findings.append(finding("page_height_below_standard", "warning", {"page": page_dir.name, "height": height}))
        visuals_root = page_dir / "visuals"
        if visuals_root.exists():
            for visual_dir in sorted(visuals_root.iterdir()):
                visual_path = visual_dir / "visual.json"
                if not visual_path.exists():
                    findings.append(finding("missing_visual_definition", "fail", str(visual_path)))
                    continue
                visual = read_json(visual_path)
                position = visual.get("position", {})
                for axis in ("x", "y"):
                    value = position.get(axis)
                    if isinstance(value, (int, float)) and value < rules["layout"]["minimum_visual_margin_px"]:
                        findings.append(finding("visual_margin_below_standard", "warning", {
                            "page": page_dir.name,
                            "visual": visual_dir.name,
                            "axis": axis,
                            "value": value,
                        }))
                tab_order = position.get("tabOrder")
                if rules["ui"]["tab_order_required"] and tab_order is None:
                    findings.append(finding("tab_order_missing", "warning", {
                        "page": page_dir.name,
                        "visual": visual_dir.name,
                    }))

    if not isinstance(page_order, list) or not page_order:
        findings.append(finding("page_order_missing", "fail", str(page_order)))
    return findings


def audit(args):
    rules = read_json(ROOT / "config/report_creation_rules.json")
    target = ROOT / args.report
    findings = validate_report(target, rules)
    result = {
        "schema_version": "1.0",
        "artifact": str(args.report),
        "findings": findings,
        "counts": {
            "blocking": len([item for item in findings if item["severity"] == "blocking"]),
            "warning": len([item for item in findings if item["severity"] == "warning"]),
            "total": len(findings),
        },
        "decision": "fail" if any(item["severity"] == "blocking" for item in findings) else "pass",
    }
    write_json(ROOT / args.output, result)
    print(json.dumps(result))
    return 1 if result["decision"] == "fail" else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        return audit(args)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"Report rule validation failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
