import base64
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
from uuid import uuid4

from test_fabric_promotion import FakeClient, MODEL_ID, REPORT_ID, SKILL, WORKSPACE_ID, response


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import deploy_fabric_items as deployment
import fabric_promotion as promotion


class TargetClient(promotion.FabricClient):
    def __init__(self, existing=True):
        super().__init__("test-token")
        self.items = []
        self.definitions = {}
        self.calls = []
        self.writes = []
        self.fail_report = False
        self.wrong_binding = False
        if existing:
            fixture = FakeClient()
            for item_type, parts in (("SemanticModel", fixture.model), ("Report", fixture.report)):
                item_id = str(uuid4())
                self.items.append({
                    "id": item_id, "type": item_type,
                    "displayName": f"Example {item_type}",
                })
                self.definitions[item_id] = response(parts)

    def request(self, method, url, body=None):
        self.calls.append((method, url, copy.deepcopy(body)))
        if method == "GET" and urlparse(url).path.endswith("/items"):
            return 200, {}, {"value": copy.deepcopy(self.items)}
        if method != "POST":
            raise AssertionError(f"Unexpected request: {method} {url}")
        if body.get("type") == "Report" or url.endswith(
            "/" + next((item["id"] for item in self.items if item["type"] == "Report"), "_")
            + "/updateDefinition"
        ):
            if self.fail_report:
                raise ValueError("Simulated report deployment failure")
        if url.endswith("/updateDefinition"):
            target_id = url.split("/")[-2]
            self.definitions[target_id] = copy.deepcopy(body)
            self.writes.append(target_id)
            return 200, {}, {}
        if url.endswith("/items"):
            target_id = str(uuid4())
            item = {
                "id": target_id, "displayName": body["displayName"], "type": body["type"],
            }
            self.items.append(item)
            self.definitions[target_id] = {"definition": copy.deepcopy(body["definition"])}
            self.writes.append(target_id)
            return 201, {}, copy.deepcopy(item)
        raise AssertionError(f"Unexpected request: {method} {url}")

    def definition(self, workspace_id, item_id, item_type):
        result = copy.deepcopy(self.definitions[item_id])
        if self.wrong_binding and self.writes and item_type == "Report":
            for part in result["definition"]["parts"]:
                if part["path"] == "definition.pbir":
                    properties = json.loads(base64.b64decode(part["payload"]))
                    properties["datasetReference"] = {
                        "byConnection": {"connectionString": f"semanticmodelid={uuid4()}"}
                    }
                    part["payload"] = base64.b64encode(json.dumps(properties).encode()).decode()
        return result

    def item(self, workspace_id, item_id, item_type):
        item = next(item for item in self.items if item["id"] == item_id)
        if item["type"] != item_type:
            raise ValueError("Unexpected target type")
        return item


class DirectDeploymentTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        skill = self.root / promotion.SKILL_PATH
        skill.parent.mkdir(parents=True)
        skill.write_bytes(SKILL.read_bytes())
        self.manifest = promotion.extract(
            FakeClient(), WORKSPACE_ID, REPORT_ID, MODEL_ID, "123-1", self.root
        )
        self.workspace = str(uuid4())

    def plan(self, client):
        return deployment.plan_deployment(client, self.workspace, self.manifest, self.root)

    def test_planning_is_read_only_and_selects_unique_same_name_and_type(self):
        client = TargetClient()
        client.items.append({"id": str(uuid4()), "displayName": "Example Report", "type": "Notebook"})
        plan = self.plan(client)
        self.assertEqual([item["action"] for item in plan["items"]], ["update", "update"])
        self.assertFalse(client.writes)
        self.assertFalse(any("/git/" in url for _, url, _ in client.calls))

    def test_duplicate_names_fail_before_any_writes(self):
        client = TargetClient()
        client.items.append({
            "id": str(uuid4()), "displayName": "EXAMPLE REPORT", "type": "Report",
        })
        with self.assertRaisesRegex(ValueError, "Multiple Source Report"):
            self.plan(client)
        self.assertFalse(client.writes)

    def test_updates_model_before_report_and_rebinds_without_git_metadata(self):
        client = TargetClient()
        plan = self.plan(client)
        original_ids = [item["target_id"] for item in plan["items"]]
        result = deployment.deploy(client, plan, self.manifest, self.root)
        self.assertEqual(client.writes, original_ids)
        self.assertEqual(result["semantic_model_id"], original_ids[0])
        self.assertEqual(result["report_id"], original_ids[1])
        self.assertEqual(result["readback_validation"], {
            "pages": 1, "visuals_per_page": [9], "tables": 1,
        })
        for item_id in original_ids:
            self.assertNotIn(".platform", [
                part["path"] for part in client.definitions[item_id]["definition"]["parts"]
            ])
        report = client.definitions[original_ids[1]]
        properties = next(part for part in report["definition"]["parts"] if part["path"] == "definition.pbir")
        properties = json.loads(base64.b64decode(properties["payload"]))
        self.assertEqual(promotion.referenced_model_ids(properties), {original_ids[0]})
        self.assertNotIn("byPath", properties["datasetReference"])

    def test_absent_items_are_created_and_unrelated_items_are_untouched(self):
        client = TargetClient(existing=False)
        unrelated = {"id": str(uuid4()), "type": "Report", "displayName": "Unrelated report"}
        client.items.append(unrelated)
        plan = self.plan(client)
        self.assertEqual([item["action"] for item in plan["items"]], ["create", "create"])
        result = deployment.deploy(client, plan, self.manifest, self.root)
        self.assertEqual(len(client.items), 3)
        self.assertNotIn(unrelated["id"], client.writes)
        self.assertEqual(result["semantic_model_id"], client.writes[0])
        self.assertEqual(result["report_id"], client.writes[1])

    def test_target_definition_changes_since_plan_block_deployment(self):
        client = TargetClient()
        plan = self.plan(client)
        client.definitions[plan["items"][0]["target_id"]]["definition"]["parts"].append({
            "path": "extra.txt", "payloadType": "InlineText", "payload": "concurrent edit",
        })
        with self.assertRaisesRegex(ValueError, "changed since planning"):
            deployment.deploy(client, plan, self.manifest, self.root)
        self.assertFalse(client.writes)

    def test_new_same_name_item_since_plan_blocks_duplicate_creation(self):
        client = TargetClient(existing=False)
        plan = self.plan(client)
        existing = TargetClient()
        client.items = existing.items
        client.definitions = existing.definitions
        with self.assertRaisesRegex(ValueError, "changed since planning"):
            deployment.deploy(client, plan, self.manifest, self.root)
        self.assertFalse(client.writes)

    def test_source_definition_changes_since_plan_block_deployment(self):
        client = TargetClient()
        plan = self.plan(client)
        folder = self.root / plan["items"][0]["path"]
        (folder / "definition/tables/Sales.tmdl").write_text("table Sales\n\tmeasure New = 1\n")
        with self.assertRaisesRegex(ValueError, "changed since planning"):
            deployment.deploy(client, plan, self.manifest, self.root)
        self.assertFalse(client.writes)

    def test_wrong_report_binding_in_readback_fails_verification(self):
        client = TargetClient()
        plan = self.plan(client)
        client.wrong_binding = True
        with self.assertRaisesRegex(ValueError, "not bound to the deployed semantic model"):
            deployment.deploy(client, plan, self.manifest, self.root)

    def test_report_failure_is_surfaced_after_model_update_without_rollback(self):
        client = TargetClient()
        plan = self.plan(client)
        client.fail_report = True
        with self.assertRaisesRegex(ValueError, "Simulated report deployment failure"):
            deployment.deploy(client, plan, self.manifest, self.root)
        self.assertEqual(client.writes, [plan["items"][0]["target_id"]])

    def test_item_pagination_encodes_tokens_and_rejects_repeated_pages(self):
        client = promotion.FabricClient("test-token")
        with patch.object(client, "request", side_effect=[
            (200, {}, {"value": [{"id": "first"}], "continuationToken": "a&b"}),
            (200, {}, {"value": [{"id": "second"}]}),
        ]) as request:
            self.assertEqual(len(deployment.list_items(client, self.workspace)), 2)
        self.assertEqual(parse_qs(urlparse(request.call_args_list[1].args[1]).query), {
            "continuationToken": ["a&b"],
        })
        with patch.object(client, "request", return_value=(
            200, {}, {"value": [], "continuationToken": "repeated"}
        )), self.assertRaisesRegex(ValueError, "repeated"):
            deployment.list_items(client, self.workspace)

    def test_json_request_body_and_201_create_response_are_supported(self):
        client = promotion.FabricClient("test-token")
        payload = {"displayName": "Example", "type": "SemanticModel"}
        with patch.object(client.opener, "open") as opener:
            response = opener.return_value.__enter__.return_value
            response.status = 201
            response.headers = {}
            response.read.return_value = b'{"id":"created"}'
            result = client.request("POST", promotion.API_ROOT + "/items", payload)
            self.assertEqual(json.loads(opener.call_args.args[0].data), payload)
        self.assertEqual(client.complete_operation(*result, "create"), {"id": "created"})

    @patch.object(promotion.time, "sleep")
    def test_async_update_waits_without_fetching_a_nonexistent_result(self, sleep):
        client = promotion.FabricClient("test-token")
        with patch.object(client, "request", return_value=(
            200, {}, {"status": "Succeeded"}
        )) as request:
            result = client.complete_operation(
                202, {"x-ms-operation-id": str(uuid4())}, {}, "update", fetch_result=False
            )
        self.assertEqual(result["status"], "Succeeded")
        self.assertEqual(request.call_count, 1)
        self.assertFalse(request.call_args.args[1].endswith("/result"))


if __name__ == "__main__":
    unittest.main()
