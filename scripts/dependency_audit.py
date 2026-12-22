"""Extract supported Fabric dependency metadata and report reference impact."""

import argparse
import json
import sys
from pathlib import Path
from urllib.error import HTTPError

from fabric_promotion import API_ROOT, FabricClient, read_json, write_json


ROOT = Path.cwd()


def report_model_references(report_folder):
    references = []
    for path in sorted(report_folder.rglob("*.json")):
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
        except json.JSONDecodeError:
            continue
        text = json.dumps(value)
        if "datasetReference" in text or "semanticModelId" in text or "semanticmodelid" in text.lower():
            references.append(path.relative_to(report_folder).as_posix())
    return references


def audit(args):
    manifest = read_json(ROOT / args.manifest)
    report = ROOT / manifest["report_path"]
    model = ROOT / manifest["semantic_model_path"]
    dependencies = []
    coverage = "git-and-report-definitions"
    unavailable = []

    if args.metadata:
        metadata = read_json(ROOT / args.metadata)
        for item in metadata.get("value", metadata if isinstance(metadata, list) else []):
            if isinstance(item, dict):
                dependencies.append(item)

    if args.workspace_id:
        client = FabricClient(__import__("os").environ.get("FABRIC_ACCESS_TOKEN"))
        for item_id, item_type in (
            (manifest["report_item_id"], "Report"),
            (manifest["semantic_model_item_id"], "SemanticModel"),
        ):
            url = f"{API_ROOT}/workspaces/{args.workspace_id}/items/{item_id}/dependencies"
            try:
                status, _, body = client.request("GET", url)
                if status != 200:
                    unavailable.append(f"{item_type}:{item_id}:HTTP-{status}")
                    continue
                values = body.get("value", []) if isinstance(body, dict) else []
                dependencies.extend(
                    dict(item, sourceItemId=item_id, sourceItemType=item_type)
                    for item in values if isinstance(item, dict)
                )
            except HTTPError as error:
                unavailable.append(f"{item_type}:{item_id}:HTTP-{error.code}")
            except ValueError as error:
                unavailable.append(f"{item_type}:{item_id}:{error}")

    report_references = report_model_references(report)
    result = {
        "schema_version": "1.0",
        "coverage": coverage,
        "dependencies": dependencies,
        "report_model_references": report_references,
        "downstream_reports": [
            item for item in dependencies
            if item.get("type") == "Report" or item.get("itemType") == "Report"
        ],
        "unavailable": unavailable,
        "caveat": "Lineage establishes only potential downstream impact; report definitions are required to establish exact visual impact.",
    }
    write_json(ROOT / args.output, result)
    print(json.dumps(result))
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workspace-id")
    parser.add_argument("--metadata", type=Path)
    args = parser.parse_args()
    try:
        return audit(args)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"Dependency audit failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
