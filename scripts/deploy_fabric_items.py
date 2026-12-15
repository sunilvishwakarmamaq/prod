"""Plan and deploy only the selected main-branch model and report via Fabric REST."""

import argparse
import base64
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import sys
import tempfile
from urllib.error import URLError
from urllib.parse import urlencode

from fabric_promotion import (
    API_ROOT, FabricClient, SKILL_PATH, decode_parts, guid, read_json,
    referenced_model_ids, validate, write_json,
)


ITEMS = (
    ("semantic_model_path", "Models", "SemanticModel"),
    ("report_path", "Reports", "Report"),
)


def selected_folder(root, relative, parent):
    relative = PurePosixPath(relative)
    if len(relative.parts) != 2 or relative.parts[0] != parent or ".." in relative.parts:
        raise ValueError("Deployment paths must be immediate Reports/Models item folders.")
    folder = root.joinpath(*relative.parts)
    if not folder.resolve().is_relative_to((root / parent).resolve()):
        raise ValueError("Deployment path escapes its expected folder.")
    if folder.is_symlink() or any(path.is_symlink() for path in folder.rglob("*")):
        raise ValueError("Deployment definitions cannot contain symlinks.")
    return folder


def folder_fingerprint(folder):
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path != folder / ".platform":
            name = path.relative_to(folder).as_posix().encode()
            data = path.read_bytes()
            digest.update(len(name).to_bytes(8, "big") + name)
            digest.update(len(data).to_bytes(8, "big") + data)
    return digest.hexdigest()


def remote_fingerprint(client, workspace_id, item_id, item_type):
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        decode_parts(client.definition(workspace_id, item_id, item_type), folder)
        return folder_fingerprint(folder)


def list_items(client, workspace_id):
    items, seen = [], set()
    url = f"{API_ROOT}/workspaces/{workspace_id}/items"
    while True:
        body = client.complete_operation(*client.request("GET", url), "list Source items")
        if not isinstance(body.get("value"), list):
            raise ValueError("Source item list is malformed.")
        items.extend(body["value"])
        token = body.get("continuationToken")
        if not token:
            return items
        if token in seen:
            raise ValueError("Source item pagination repeated a continuation token.")
        seen.add(token)
        url = f"{API_ROOT}/workspaces/{workspace_id}/items?" + urlencode({"continuationToken": token})


def plan_deployment(client, workspace_id, manifest_path, root):
    workspace_id = guid(workspace_id)
    validate(manifest_path, root / SKILL_PATH, root)
    manifest = read_json(manifest_path)
    items = list_items(client, workspace_id)
    plan = {"workspace_id": workspace_id, "items": []}
    for key, parent, item_type in ITEMS:
        folder = selected_folder(root, manifest[key], parent)
        platform = read_json(folder / ".platform")
        name = platform["metadata"]["displayName"]
        if not isinstance(name, str) or not name.strip():
            raise ValueError("Selected item must have a nonempty display name.")
        matches = [
            item for item in items
            if item.get("type") == item_type
            and item.get("displayName", "").casefold() == name.casefold()
        ]
        if len(matches) > 1:
            raise ValueError(f"Multiple Source {item_type} items match the selected name; provide an explicit mapping before retrying.")
        target_id = guid(matches[0]["id"]) if matches else None
        target_fingerprint = (
            remote_fingerprint(client, workspace_id, target_id, item_type) if target_id else None
        )
        plan["items"].append({
            "path": manifest[key],
            "type": item_type,
            "display_name": name,
            "source_fingerprint": folder_fingerprint(folder),
            "target_id": target_id,
            "target_fingerprint": target_fingerprint,
            "action": "update" if target_id else "create",
        })
    return plan


def definition_payload(folder, model_id=None):
    parts = []
    for path in sorted(folder.rglob("*")):
        if not path.is_file() or path == folder / ".platform":
            continue
        relative = path.relative_to(folder).as_posix()
        data = path.read_bytes()
        if relative == "definition.pbir" and model_id:
            properties = read_json(path)
            properties["datasetReference"] = {
                "byConnection": {"connectionString": f"semanticmodelid={guid(model_id)}"}
            }
            data = json.dumps(properties).encode("utf-8")
        parts.append({
            "path": relative,
            "payloadType": "InlineBase64",
            "payload": base64.b64encode(data).decode("ascii"),
        })
    payload = {"definition": {"parts": parts}}
    if len(json.dumps(payload).encode()) > 128 * 1024 * 1024:
        raise ValueError("Definition request exceeds the 128 MB API limit.")
    return payload


def apply_item(client, workspace_id, item, payload):
    target_id = item["target_id"]
    if target_id:
        client.complete_operation(
            *client.request(
                "POST", f"{API_ROOT}/workspaces/{workspace_id}/items/{target_id}/updateDefinition",
                payload,
            ),
            f"update {item['type']}", fetch_result=False,
        )
    else:
        result = client.complete_operation(
            *client.request(
                "POST", f"{API_ROOT}/workspaces/{workspace_id}/items",
                {**payload, "displayName": item["display_name"], "type": item["type"]},
            ),
            f"create {item['type']}",
        )
        target_id = guid(result["id"])
        if result.get("type") != item["type"]:
            raise ValueError("Fabric created an unexpected item type.")
    print(f"Completed {item['action']} {item['type']}: {target_id}", flush=True)
    client.item(workspace_id, target_id, item["type"])
    return target_id


def verify_deployment(client, plan, targets, manifest_path, root):
    manifest = read_json(manifest_path)
    with tempfile.TemporaryDirectory() as temporary:
        destination = Path(temporary)
        for target_id, (key, parent, item_type) in zip(targets, ITEMS):
            folder = destination.joinpath(*PurePosixPath(manifest[key]).parts)
            decode_parts(client.definition(plan["workspace_id"], target_id, item_type), folder)
            # Service IDs are not Git logical IDs. Use source Git metadata only
            # in this temporary validation copy, never in the deployment request.
            platform = read_json(selected_folder(root, manifest[key], parent) / ".platform")
            write_json(folder / ".platform", platform)
            if item_type == "Report":
                properties = read_json(folder / "definition.pbir")
                if referenced_model_ids(properties) != {targets[0]}:
                    raise ValueError("Deployed report is not bound to the deployed semantic model.")
                original = read_json(
                    selected_folder(root, manifest[key], parent) / "definition.pbir"
                )
                properties["datasetReference"] = original["datasetReference"]
                write_json(folder / "definition.pbir", properties)
        request = destination / "request.json"
        write_json(request, manifest)
        observed = validate(request, root / SKILL_PATH, destination)
    expected = validate(manifest_path, root / SKILL_PATH, root)
    if observed != expected:
        raise ValueError("Deployed page/visual/table counts differ from the selected main content.")
    return observed


def deploy(client, plan, manifest_path, root):
    current = plan_deployment(client, plan["workspace_id"], manifest_path, root)
    if current != plan:
        raise ValueError("Source items or selected definitions changed since planning; no deployment writes performed.")
    model, report = plan["items"]
    model_folder = selected_folder(root, model["path"], "Models")
    report_folder = selected_folder(root, report["path"], "Reports")
    model_payload = definition_payload(model_folder)
    # Validate report payload construction before the first write.
    definition_payload(report_folder, model["target_id"] or plan["workspace_id"])
    model_id = apply_item(client, plan["workspace_id"], model, model_payload)
    report_id = apply_item(
        client, plan["workspace_id"], report, definition_payload(report_folder, model_id)
    )
    counts = verify_deployment(client, plan, [model_id, report_id], manifest_path, root)
    return {
        "workspace_id": plan["workspace_id"],
        "semantic_model_id": model_id,
        "report_id": report_id,
        "readback_validation": counts,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    planning.add_argument("--workspace-id", required=True)
    planning.add_argument("--output", type=Path, required=True)
    deployment = commands.add_parser("deploy")
    deployment.add_argument("--plan", type=Path, required=True)
    for command in (planning, deployment):
        command.add_argument("--manifest", type=Path, required=True)
    args = parser.parse_args()
    try:
        client = FabricClient(os.environ.get("FABRIC_ACCESS_TOKEN"))
        if args.command == "plan":
            plan = plan_deployment(client, args.workspace_id, args.manifest, Path.cwd())
            write_json(args.output, plan)
            print("Read-only Source plan: " + json.dumps([
                {"type": item["type"], "action": item["action"], "target_id": item["target_id"]}
                for item in plan["items"]
            ]))
        else:
            result = deploy(client, read_json(args.plan), args.manifest, Path.cwd())
            print("Direct deployment and readback validation passed: " + json.dumps(result))
    except (ValueError, KeyError, TypeError, OSError, URLError) as error:
        print(f"Source deployment failed: {error}", file=sys.stderr)
        if args.command == "deploy":
            print("Fabric writes are not transactional; inspect completed item IDs above before retrying. No rollback was attempted.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
