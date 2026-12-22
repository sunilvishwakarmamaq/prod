"""Extract Fabric definitions into Git layout and execute the validation skill."""

import argparse
import base64
import binascii
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from uuid import UUID, NAMESPACE_URL, uuid5


API_ROOT = "https://api.fabric.microsoft.com/v1"
SKILL_PATH = Path("skills/fabric-promotion-validation/SKILL.md")
PLATFORM_SCHEMA = (
    "https://developer.microsoft.com/json-schemas/fabric/"
    "gitIntegration/platformProperties/2.0.0/schema.json"
)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        raise ValueError("Unexpected Fabric redirect; refusing to forward the access token.")


def read_json(path):
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"{path}: expected a JSON object")
    return value


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def guid(value):
    return str(UUID(value))


class FabricClient:
    def __init__(self, token):
        if not token or not token.strip():
            raise ValueError("FABRIC_ACCESS_TOKEN is missing; refresh the repository secret.")
        self.token = token.strip()
        self.opener = build_opener(NoRedirect())

    def request(self, method, url, body=None):
        parsed = urlparse(url)
        if parsed.scheme != "https" or parsed.netloc != "api.fabric.microsoft.com":
            raise ValueError("Refusing to send the Fabric token to an unexpected host.")
        request = Request(
            url,
            data=json.dumps(body).encode("utf-8") if body is not None else (b"" if method == "POST" else None),
            method=method,
            headers={
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            },
        )
        for attempt in range(4):
            try:
                with self.opener.open(request, timeout=60) as response:
                    return (
                        response.status,
                        response.headers,
                        json.loads(response.read() or b"{}"),
                    )
            except HTTPError as error:
                if error.code == 429 and attempt < 3:
                    time.sleep(int(error.headers.get("Retry-After", "5")))
                    continue
                raise ValueError(
                    f"Fabric HTTP {error.code}; verify token expiry, item IDs, "
                    "workspace permissions, and report/model read-write scopes."
                ) from None
        raise ValueError("Fabric request retry limit exceeded.")

    def definition(self, workspace_id, item_id, item_type):
        collection, format_name = {
            "Report": ("reports", "PBIR"),
            "SemanticModel": ("semanticModels", "TMDL"),
        }[item_type]
        url = (
            f"{API_ROOT}/workspaces/{workspace_id}/{collection}/{item_id}"
            f"/getDefinition?format={format_name}"
        )
        return self.complete_operation(*self.request("POST", url), f"{item_type} extraction")

    def complete_operation(self, status, headers, body, label, fetch_result=True):
        if status in (200, 201):
            return body
        if status != 202:
            raise ValueError(f"Unexpected {label} response: HTTP {status}")
        operation = headers.get("x-ms-operation-id")
        if not operation:
            raise ValueError(f"Fabric accepted {label} without an operation ID.")
        operation_url = f"{API_ROOT}/operations/{guid(operation)}"
        retry_after = max(1, int(headers.get("Retry-After", "5")))
        for _ in range(60):
            time.sleep(retry_after)
            _, poll_headers, progress = self.request("GET", operation_url)
            if progress.get("status") == "Succeeded":
                if not fetch_result:
                    return progress
                status, _, body = self.request("GET", operation_url + "/result")
                if status != 200:
                    raise ValueError("Fabric operation result was not ready.")
                return body
            if progress.get("status") in {"Failed", "Canceled", "Cancelled"}:
                raise ValueError(f"Fabric {label} failed or was canceled.")
            if progress.get("status") not in {"NotStarted", "Running"}:
                raise ValueError("Fabric returned an unknown operation status.")
            retry_after = max(1, int(poll_headers.get("Retry-After", str(retry_after))))
        raise ValueError(f"Timed out waiting for Fabric {label}.")

    def item(self, workspace_id, item_id, item_type):
        status, _, item = self.request(
            "GET", f"{API_ROOT}/workspaces/{workspace_id}/items/{item_id}"
        )
        if (
            status != 200
            or item.get("type") != item_type
            or not isinstance(item.get("displayName"), str)
            or not item["displayName"].strip()
        ):
            raise ValueError(f"The supplied item is not a named {item_type}.")
        return item


def referenced_model_ids(properties):
    reference = properties.get("datasetReference", {}).get("byConnection", {})
    linked_ids = {
        match.lower()
        for match in re.findall(
            r"(?:semanticmodelid|initial catalog)\s*=\s*['\"]?"
            r"([0-9a-fA-F-]{36})(?:['\"]?(?:;|$))",
            reference.get("connectionString", ""),
            re.IGNORECASE,
        )
    }
    for key in ("pbiModelDatabaseName", "semanticModelId"):
        if reference.get(key):
            linked_ids.add(guid(reference[key]))
    return linked_ids


def decode_parts(response, destination):
    parts = response.get("definition", {}).get("parts")
    if not isinstance(parts, list) or not parts:
        raise ValueError("Fabric returned no definition parts.")
    seen = set()
    for part in parts:
        path = part["path"].replace("\\", "/")
        relative = PurePosixPath(path)
        components = path.split("/")
        if (
            not path
            or relative.is_absolute()
            or any(component in {"", ".", ".."} for component in components)
            or any(re.search(r'[<>:"|?*\x00-\x1f]', component) for component in components)
            or any(component.endswith((" ", ".")) for component in components)
            or any(component.casefold() == ".git" for component in components)
            or path.casefold() in seen
        ):
            raise ValueError("Unsafe or duplicate Fabric definition part path.")
        seen.add(path.casefold())
        payload = part["payload"]
        if part["payloadType"] == "InlineBase64":
            payload = payload.replace("-", "+").replace("_", "/")
            data = base64.b64decode(payload + "=" * (-len(payload) % 4), validate=True)
        elif part["payloadType"] == "InlineText":
            data = payload.encode("utf-8")
        else:
            raise ValueError("Unsupported Fabric definition payload type.")
        target = destination.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


def prepare_item(client, workspace_id, item_id, item_type, destination, item_root):
    item = client.item(workspace_id, item_id, item_type)
    decode_parts(client.definition(workspace_id, item_id, item_type), destination)
    platform_path = destination / ".platform"
    if platform_path.exists():
        platform = read_json(platform_path)
        logical_id = guid(platform["config"]["logicalId"])
        if platform["metadata"]["type"] != item_type:
            raise ValueError("Exported platform type does not match the selected item.")
        if platform["config"].get("version", platform.get("version")) != "2.0":
            raise ValueError("Exported platform metadata must specify config.version 2.0.")
    else:
        logical_id = str(UUID(int=0))
        platform = {
            "metadata": {"type": item_type},
            "config": {},
        }
    if UUID(logical_id).int == 0:
        logical_id = str(uuid5(NAMESPACE_URL, f"fabric:{workspace_id}:{item_id}"))
    platform["$schema"] = PLATFORM_SCHEMA
    platform.pop("version", None)
    platform["config"].update({"version": "2.0", "logicalId": logical_id})
    platform["metadata"]["displayName"] = item["displayName"]
    write_json(platform_path, platform)
    if any((destination / name).exists() for name in ("item.metadata.json", "item.config.json")):
        raise ValueError("Mixed Fabric platform metadata versions are unsupported.")
    folder_name = f"{logical_id}.{item_type}"
    matches = []
    for existing_path in item_root.glob("*/.platform"):
        existing = read_json(existing_path)
        existing_id = guid(existing["config"]["logicalId"])
        if UUID(existing_id).int == 0:
            raise ValueError("The Git baseline contains an unassigned logical ID.")
        if existing_id == logical_id:
            if existing["metadata"]["type"] != item_type:
                raise ValueError("Existing logical ID belongs to a different item type.")
            matches.append(existing_path.parent.name)
        elif (
            existing["metadata"]["type"] == item_type
            and existing["metadata"]["displayName"] == item["displayName"]
        ):
            raise ValueError(
                "A same-name item has a different logical ID in dev. "
                "Establish the baseline item mapping before promoting."
            )
    if len(matches) > 1:
        raise ValueError("Duplicate logical IDs in the Fabric Git baseline.")
    return matches[0] if matches else folder_name


def extract(
    client,
    workspace_id,
    report_id,
    model_id,
    request_id,
    root,
    baseline_ref=None,
    candidate_ref=None,
):
    workspace_id, report_id, model_id = map(guid, (workspace_id, report_id, model_id))
    if not re.fullmatch(r"[0-9]+-[0-9]+", request_id):
        raise ValueError("Request ID must be the workflow run ID and attempt.")
    report_root, model_root = root / "Reports", root / "Models"
    report_root.mkdir(parents=True, exist_ok=True)
    model_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temporary:
        staging = Path(temporary)
        report, model = staging / "Report", staging / "SemanticModel"
        report_name = prepare_item(
            client, workspace_id, report_id, "Report", report, report_root
        )
        model_name = prepare_item(
            client, workspace_id, model_id, "SemanticModel", model, model_root
        )
        properties = read_json(report / "definition.pbir")
        if referenced_model_ids(properties) != {model_id}:
            raise ValueError(
                "Cannot verify the report references the selected semantic model; "
                "refusing to silently rebind it."
            )
        model_reference = os.path.relpath(
            model_root / model_name, report_root / report_name
        ).replace("\\", "/")
        properties["datasetReference"] = {"byPath": {"path": model_reference}}
        write_json(report / "definition.pbir", properties)
        for source, item_root, name in (
            (report, report_root, report_name),
            (model, model_root, model_name),
        ):
            target = item_root / name
            if target.is_symlink() or not target.resolve().is_relative_to(item_root.resolve()):
                raise ValueError("Unsafe target item folder.")
            if target.exists():
                if any(path.is_symlink() for path in target.rglob("*")):
                    raise ValueError("Symlinks are not supported in Fabric item folders.")
                shutil.rmtree(target)
            shutil.copytree(source, target)
    manifest_path = root / "promotion-requests" / f"{request_id}.json"
    write_json(
        manifest_path,
        {
            "workspace_id": workspace_id,
            "report_item_id": report_id,
            "semantic_model_item_id": model_id,
            "report_path": f"Reports/{report_name}",
            "semantic_model_path": f"Models/{model_name}",
            "baseline_ref": baseline_ref or "main",
            "candidate_ref": candidate_ref or "",
        },
    )
    return manifest_path


def load_rules(skill):
    blocks = re.findall(r"```json\s*\n(.*?)\n```", skill.read_text(encoding="utf-8"), re.S)
    if len(blocks) != 1:
        raise ValueError("The validation skill must contain exactly one JSON rule block.")
    rules = json.loads(blocks[0])
    expected = {
        "minimum_report_pages",
        "maximum_visuals_per_page_exclusive",
        "minimum_semantic_model_tables",
    }
    if set(rules) != expected or any(type(value) is not int or value < 1 for value in rules.values()):
        raise ValueError("Invalid or unsupported validation skill rules.")
    return rules


def report_counts(folder):
    pages_root = folder / "definition" / "pages"
    legacy = folder / "report.json"
    if pages_root.exists() and legacy.exists():
        raise ValueError("The report contains conflicting PBIR and PBIR-Legacy definitions.")
    if pages_root.exists():
        read_json(folder / "definition" / "report.json")
        read_json(folder / "definition" / "version.json")
        page_order = read_json(pages_root / "pages.json")["pageOrder"]
        pages = sorted(path for path in pages_root.iterdir() if path.is_dir())
        if (
            not isinstance(page_order, list)
            or not all(isinstance(name, str) for name in page_order)
            or len(page_order) != len(set(page_order))
            or set(page_order) != {page.name for page in pages}
        ):
            raise ValueError("PBIR pageOrder does not match the exported page folders.")
        counts = []
        for page in pages:
            read_json(page / "page.json")
            visuals = sorted((page / "visuals").glob("*/visual.json"))
            visual_folders = [
                path for path in (page / "visuals").glob("*") if path.is_dir()
            ]
            if len(visuals) != len(visual_folders):
                raise ValueError("A PBIR visual folder is missing visual.json.")
            for visual in visuals:
                read_json(visual)
            counts.append(len(visuals))
        return counts
    sections = read_json(legacy)["sections"]
    if not isinstance(sections, list):
        raise ValueError("Legacy report sections must be an array.")
    counts = []
    for section in sections:
        if not isinstance(section, dict) or not isinstance(section.get("visualContainers"), list):
            raise ValueError("Legacy page must contain a visualContainers array.")
        if any(not isinstance(visual, dict) for visual in section["visualContainers"]):
            raise ValueError("Legacy visual containers must be objects.")
        counts.append(len(section["visualContainers"]))
    return counts


def validate(manifest_path, skill, root):
    manifest = read_json(manifest_path)
    rules = load_rules(skill)
    folders = []
    for key, parent in (("report_path", "Reports"), ("semantic_model_path", "Models")):
        relative = PurePosixPath(manifest[key])
        folder = root.joinpath(*relative.parts)
        if len(relative.parts) != 2 or relative.parts[0] != parent or ".." in relative.parts:
            raise ValueError("Request item paths must be immediate Reports/Models item folders.")
        if not folder.resolve().is_relative_to((root / parent).resolve()):
            raise ValueError("Request item path escapes its Reports/Models folder.")
        folders.append(folder)
    report, model = folders
    logical_ids = []
    for folder, item_type in ((report, "Report"), (model, "SemanticModel")):
        platform = read_json(folder / ".platform")
        if (
            platform.get("config", {}).get("version") != "2.0"
            or platform.get("metadata", {}).get("type") != item_type
        ):
            raise ValueError("Invalid Fabric Git platform metadata.")
        logical_id = guid(platform["config"]["logicalId"])
        if UUID(logical_id).int == 0:
            raise ValueError("Git item metadata contains an unassigned logical ID.")
        logical_ids.append(logical_id)
    if logical_ids[0] == logical_ids[1]:
        raise ValueError("Report and semantic model cannot share a logical ID.")
    properties = read_json(report / "definition.pbir")
    model_reference = os.path.relpath(model, report).replace("\\", "/")
    if properties["datasetReference"] != {"byPath": {"path": model_reference}}:
        raise ValueError("Report does not reference the promoted Git semantic model.")
    counts = report_counts(report)
    if len(counts) < rules["minimum_report_pages"]:
        raise ValueError("Report must contain at least one page.")
    for index, count in enumerate(counts, start=1):
        if count >= rules["maximum_visuals_per_page_exclusive"]:
            raise ValueError(f"Page {index} has {count} visuals; each page must have fewer than 10.")
    read_json(model / "definition.pbism")
    if (model / "model.bim").exists():
        raise ValueError("TMSL is not supported by this TMDL promotion flow.")
    for filename in ("database.tmdl", "model.tmdl"):
        if not (model / "definition" / filename).read_text(encoding="utf-8-sig").strip():
            raise ValueError(f"Empty semantic-model definition: {filename}")
    table_files = sorted((model / "definition" / "tables").glob("*.tmdl"))
    tables = 0
    for table in table_files:
        declarations = re.findall(
            r"^table[ \t]+(?:'(?:[^'\r\n]|'')+'|[^\s'\r\n][^\r\n]*)[ \t]*$",
            table.read_text(encoding="utf-8-sig"),
            re.MULTILINE,
        )
        if len(declarations) != 1:
            raise ValueError("Each TMDL table file must contain one root table declaration.")
        tables += 1
    if tables < rules["minimum_semantic_model_tables"]:
        raise ValueError("Semantic model must define at least one table.")
    return {"pages": len(counts), "visuals_per_page": counts, "tables": tables}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    extraction = commands.add_parser("extract")
    for name in ("workspace-id", "report-id", "semantic-model-id", "request-id"):
        extraction.add_argument(f"--{name}", required=True)
    extraction.add_argument("--baseline-ref", default="main")
    extraction.add_argument("--candidate-ref", default="")
    validation = commands.add_parser("validate")
    validation.add_argument("--manifest", type=Path, required=True)
    validation.add_argument("--skill", type=Path, default=SKILL_PATH)
    args = parser.parse_args()
    try:
        if args.command == "extract":
            path = extract(
                FabricClient(os.environ.get("FABRIC_ACCESS_TOKEN")),
                args.workspace_id,
                args.report_id,
                args.semantic_model_id,
                args.request_id,
                Path.cwd(),
                args.baseline_ref,
                args.candidate_ref,
            )
            print(f"Git-ready definitions extracted; request: {path.name}")
        else:
            result = validate(args.manifest, args.skill, Path.cwd())
            print("Validation passed: " + json.dumps(result))
    except (ValueError, KeyError, TypeError, OSError, URLError, binascii.Error) as error:
        print(f"Promotion failed: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
