import base64
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "fabric_promotion", ROOT / "scripts" / "fabric_promotion.py"
)
promotion = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(promotion)
SKILL = ROOT / "skills" / "fabric-promotion-validation" / "SKILL.md"
WORKSPACE_ID, REPORT_ID, MODEL_ID = [str(uuid4()) for _ in range(3)]


def response(parts):
    return {
        "definition": {
            "parts": [
                {
                    "path": name,
                    "payloadType": "InlineBase64",
                    "payload": base64.b64encode(
                        (json.dumps(value) if isinstance(value, dict) else value).encode()
                    ).decode().rstrip("="),
                }
                for name, value in parts.items()
            ]
        }
    }


def report_parts(counts=(9,), legacy=False):
    parts = {
        "definition.pbir": {
            "version": "4.0",
            "datasetReference": {
                "byConnection": {"connectionString": f"semanticmodelid={MODEL_ID}"}
            },
        }
    }
    if legacy:
        parts["report.json"] = {
            "sections": [{"visualContainers": [{} for _ in range(count)]} for count in counts]
        }
        return parts
    parts.update(
        {
            "definition/report.json": {},
            "definition/version.json": {"version": "4.0"},
            "definition/pages/pages.json": {
                "pageOrder": [f"page{index}" for index in range(len(counts))]
            },
        }
    )
    for index, count in enumerate(counts):
        prefix = f"definition/pages/page{index}"
        parts[f"{prefix}/page.json"] = {"name": f"page{index}"}
        for visual in range(count):
            parts[f"{prefix}/visuals/v{visual}/visual.json"] = {"name": f"v{visual}"}
    return parts


def model_parts():
    return {
        "definition.pbism": {"version": "4.2"},
        "definition/database.tmdl": "database Model\n",
        "definition/model.tmdl": "model Model\n",
        "definition/tables/Sales.tmdl": "table Sales\n\tcolumn Amount\n",
    }


class FakeClient:
    def __init__(self, counts=(9,), legacy=False):
        self.report = report_parts(counts, legacy)
        self.model = model_parts()
        for parts, item_type in ((self.report, "Report"), (self.model, "SemanticModel")):
            parts[".platform"] = {
                "$schema": promotion.PLATFORM_SCHEMA,
                "config": {
                    "version": "2.0",
                    "logicalId": "00000000-0000-0000-0000-000000000000",
                },
                "metadata": {"type": item_type, "displayName": f"Example {item_type}"},
            }

    def item(self, workspace_id, item_id, item_type):
        return {"displayName": f"Example {item_type}", "type": item_type}

    def definition(self, workspace_id, item_id, item_type):
        return response(self.report if item_type == "Report" else self.model)


class PromotionTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)

    def extract(self, client=None, request_id="123-1"):
        manifest_path = promotion.extract(
            client or FakeClient(), WORKSPACE_ID, REPORT_ID, MODEL_ID, request_id, self.root
        )
        manifest = promotion.read_json(manifest_path)
        return manifest_path, self.root / manifest["report_path"], self.root / manifest["semantic_model_path"]

    def test_exact_page_and_visual_boundaries_in_both_report_formats(self):
        for legacy in (False, True):
            for counts, passes in (
                ((), False),
                ((0,), True),
                ((9,), True),
                ((10,), False),
                ((11,), False),
                ((1, 10), False),
                ((9, 9), True),
            ):
                with self.subTest(legacy=legacy, counts=counts):
                    manifest, _, _ = self.extract(FakeClient(counts, legacy))
                    if passes:
                        result = promotion.validate(manifest, SKILL, self.root)
                        self.assertEqual(result["visuals_per_page"], list(counts))
                    else:
                        with self.assertRaises(ValueError):
                            promotion.validate(manifest, SKILL, self.root)

    def test_model_requires_a_real_table_not_an_empty_file_or_comment(self):
        for text in ("", "// table Sales\n", "\t// table Sales\n"):
            with self.subTest(text=text):
                client = FakeClient()
                client.model["definition/tables/Sales.tmdl"] = text
                manifest, _, _ = self.extract(client)
                with self.assertRaisesRegex(ValueError, "root table declaration"):
                    promotion.validate(manifest, SKILL, self.root)
        client = FakeClient()
        del client.model["definition/tables/Sales.tmdl"]
        manifest, _, _ = self.extract(client)
        with self.assertRaisesRegex(ValueError, "at least one table"):
            promotion.validate(manifest, SKILL, self.root)

    def test_conversion_writes_platforms_and_local_model_reference(self):
        client = FakeClient()
        client.report["StaticResources/logo.bin"] = "binary fixture"
        manifest, report, model = self.extract(client)
        result = promotion.validate(manifest, SKILL, self.root)
        self.assertEqual(result, {"pages": 1, "visuals_per_page": [9], "tables": 1})
        self.assertEqual(
            promotion.read_json(report / "definition.pbir")["datasetReference"],
            {"byPath": {"path": f"../../Models/{model.name}"}},
        )
        self.assertEqual((report / "StaticResources/logo.bin").read_bytes(), b"binary fixture")
        logical_ids = []
        for folder in (report, model):
            platform = promotion.read_json(folder / ".platform")
            self.assertEqual(platform["config"]["version"], "2.0")
            self.assertNotIn("version", platform)
            self.assertEqual(platform["$schema"], promotion.PLATFORM_SCHEMA)
            logical_ids.append(platform["config"]["logicalId"])
        self.assertNotEqual(logical_ids[0], logical_ids[1])
        self.assertNotIn("00000000-0000-0000-0000-000000000000", logical_ids)

    def test_missing_platform_uses_the_canonical_git_schema(self):
        client = FakeClient()
        del client.report[".platform"]
        del client.model[".platform"]
        manifest, _, _ = self.extract(client)
        self.assertEqual(promotion.validate(manifest, SKILL, self.root)["tables"], 1)

    def test_invalid_or_unassigned_git_metadata_is_rejected_explicitly(self):
        for version in (None, "1.0"):
            manifest, report, _ = self.extract()
            platform = promotion.read_json(report / ".platform")
            if version is None:
                del platform["config"]["version"]
            else:
                platform["config"]["version"] = version
            promotion.write_json(report / ".platform", platform)
            with self.assertRaisesRegex(ValueError, "Invalid Fabric Git platform metadata"):
                promotion.validate(manifest, SKILL, self.root)
        manifest, report, _ = self.extract()
        platform = promotion.read_json(report / ".platform")
        platform["config"]["logicalId"] = "00000000-0000-0000-0000-000000000000"
        promotion.write_json(report / ".platform", platform)
        with self.assertRaisesRegex(ValueError, "unassigned logical ID"):
            promotion.validate(manifest, SKILL, self.root)

    def test_unsupported_export_metadata_version_fails_before_branch_creation(self):
        client = FakeClient()
        client.report[".platform"]["config"]["version"] = "1.0"
        with self.assertRaisesRegex(ValueError, "config.version 2.0"):
            self.extract(client)

    def test_repeated_export_preserves_identity_and_removes_deleted_pages(self):
        manifest, report, model = self.extract(FakeClient((2, 3)))
        platform = (report / ".platform").read_bytes()
        manifest, next_report, next_model = self.extract(FakeClient((1,)), "124-1")
        self.assertEqual((report, model), (next_report, next_model))
        self.assertEqual((report / ".platform").read_bytes(), platform)
        self.assertFalse((report / "definition/pages/page1").exists())
        self.assertEqual(promotion.validate(manifest, SKILL, self.root)["pages"], 1)

    def test_exported_logical_ids_are_preserved(self):
        client = FakeClient()
        logical_id = str(uuid4())
        client.report[".platform"] = {
            "version": "2.0",
            "config": {"logicalId": logical_id},
            "metadata": {"type": "Report", "displayName": "Old name"},
        }
        _, report, _ = self.extract(client)
        self.assertEqual(promotion.read_json(report / ".platform")["config"]["logicalId"], logical_id)

    def test_unmapped_same_name_baseline_item_fails_closed(self):
        _, report, _ = self.extract()
        platform = promotion.read_json(report / ".platform")
        platform["config"]["logicalId"] = str(uuid4())
        promotion.write_json(report / ".platform", platform)
        with self.assertRaisesRegex(ValueError, "baseline item mapping"):
            self.extract()

    def test_selected_model_must_match_source_report_binding(self):
        client = FakeClient()
        client.report["definition.pbir"]["datasetReference"]["byConnection"][
            "connectionString"
        ] = f"semanticmodelid={uuid4()}"
        with self.assertRaisesRegex(ValueError, "refusing to silently rebind"):
            self.extract(client)
        self.assertEqual(list((self.root / "Reports").iterdir()), [])
        self.assertEqual(list((self.root / "Models").iterdir()), [])

    def test_unsafe_duplicate_or_unsupported_parts_are_rejected(self):
        for name in ("../escape", "/absolute", "C:/escape", ".git/config", "x//file", "x/./file"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                promotion.decode_parts(response({name: "value"}), self.root)
        parts = response({"A.json": "{}", "a.json": "{}"})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            promotion.decode_parts(parts, self.root)
        parts = response({"safe.txt": "value"})
        parts["definition"]["parts"][0]["payloadType"] = "Unknown"
        with self.assertRaisesRegex(ValueError, "payload type"):
            promotion.decode_parts(parts, self.root)

    def test_missing_page_or_visual_definition_does_not_reduce_counts(self):
        manifest, report, _ = self.extract()
        visual = next((report / "definition/pages/page0/visuals").glob("*/visual.json"))
        visual.unlink()
        with self.assertRaisesRegex(ValueError, "missing visual.json"):
            promotion.validate(manifest, SKILL, self.root)
        manifest, report, _ = self.extract()
        promotion.write_json(report / "definition/pages/pages.json", {"pageOrder": []})
        with self.assertRaisesRegex(ValueError, "pageOrder"):
            promotion.validate(manifest, SKILL, self.root)

    def test_skill_is_executed_not_just_documentation(self):
        manifest, _, _ = self.extract()
        skill = self.root / "SKILL.md"
        skill.write_text(
            SKILL.read_text().replace('"minimum_report_pages": 1', '"minimum_report_pages": 2'),
            encoding="utf-8",
        )
        with self.assertRaises(ValueError):
            promotion.validate(manifest, skill, self.root)

    def test_malformed_skill_and_manifest_fail_closed(self):
        manifest, _, _ = self.extract()
        skill = self.root / "SKILL.md"
        skill.write_text("No rules", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            promotion.validate(manifest, skill, self.root)
        request = promotion.read_json(manifest)
        request["report_path"] = "../outside"
        promotion.write_json(manifest, request)
        with self.assertRaisesRegex(ValueError, "immediate Reports/Models item folders"):
            promotion.validate(manifest, SKILL, self.root)

    def test_existing_named_folders_are_reused_without_changing_other_items(self):
        _, report, model = self.extract()
        named_report = report.with_name("Existing report.Report")
        named_model = model.with_name("Existing model.SemanticModel")
        report.rename(named_report)
        model.rename(named_model)
        unrelated = self.root / "Notebooks" / "Existing.Notebook" / "notebook-content.py"
        unrelated.parent.mkdir(parents=True)
        unrelated.write_bytes(b"existing notebook content")
        manifest, next_report, next_model = self.extract(request_id="124-1")
        self.assertEqual(next_report, named_report)
        self.assertEqual(next_model, named_model)
        self.assertEqual(unrelated.read_bytes(), b"existing notebook content")
        self.assertEqual(promotion.validate(manifest, SKILL, self.root)["tables"], 1)
        self.assertEqual(
            promotion.read_json(next_report / "definition.pbir")["datasetReference"],
            {"byPath": {"path": "../../Models/Existing model.SemanticModel"}},
        )

    def test_cli_returns_failure_for_ten_visuals(self):
        manifest, _, _ = self.extract(FakeClient((10,)))
        result = subprocess.run(
            [
                sys.executable, "-B", str(ROOT / "scripts/fabric_promotion.py"),
                "validate", "--manifest", str(manifest), "--skill", str(SKILL),
            ],
            cwd=self.root, capture_output=True, text=True,
        )
        self.assertEqual(result.returncode, 1)
        self.assertIn("Page 1 has 10 visuals", result.stderr)

    def test_missing_token_is_an_explicit_failure(self):
        with self.assertRaisesRegex(ValueError, "FABRIC_ACCESS_TOKEN is missing"):
            promotion.FabricClient("")

    def test_expired_token_error_does_not_expose_token_or_response_body(self):
        client = promotion.FabricClient("secret-test-token")
        with patch.object(
            client.opener, "open",
            side_effect=HTTPError(promotion.API_ROOT, 401, "private response", {}, None),
        ), self.assertRaisesRegex(ValueError, "HTTP 401") as error:
            client.request("GET", promotion.API_ROOT)
        self.assertNotIn("secret-test-token", str(error.exception))
        self.assertNotIn("private response", str(error.exception))

    @patch.object(promotion.time, "sleep")
    def test_throttling_retries_are_bounded(self, sleep):
        client = promotion.FabricClient("test-token")
        with patch.object(
            client.opener, "open",
            side_effect=HTTPError(promotion.API_ROOT, 429, "", {"Retry-After": "1"}, None),
        ) as request, self.assertRaisesRegex(ValueError, "HTTP 429"):
            client.request("POST", promotion.API_ROOT)
        self.assertEqual(request.call_count, 4)
        self.assertEqual(sleep.call_count, 3)

    def test_token_cannot_be_forwarded_to_another_host(self):
        client = promotion.FabricClient("test-token")
        with patch.object(client.opener, "open") as request:
            with self.assertRaisesRegex(ValueError, "unexpected host"):
                client.request("GET", "https://example.com/operations/test")
            request.assert_not_called()
        with self.assertRaisesRegex(ValueError, "refusing to forward"):
            promotion.NoRedirect().redirect_request(
                None, None, 302, "", {}, "https://example.com"
            )

    @patch.object(promotion.time, "sleep")
    def test_async_extraction_polls_and_returns_result(self, sleep):
        operation = str(uuid4())
        client = promotion.FabricClient("test-token")
        expected = response(report_parts())
        with patch.object(client, "request", side_effect=[
            (202, {"x-ms-operation-id": operation, "Retry-After": "1"}, {}),
            (200, {"Retry-After": "2"}, {"status": "Running"}),
            (200, {}, {"status": "Succeeded"}),
            (200, {}, expected),
        ]) as request:
            self.assertEqual(client.definition(WORKSPACE_ID, REPORT_ID, "Report"), expected)
        self.assertEqual(sleep.call_args_list[1].args, (2,))
        self.assertEqual(request.call_args_list[-1].args[1], f"{promotion.API_ROOT}/operations/{operation}/result")

    @patch.object(promotion.time, "sleep")
    def test_failed_or_timed_out_operation_never_returns_a_definition(self, sleep):
        for state in ("Failed", "Canceled", "Running"):
            with self.subTest(state=state):
                client = promotion.FabricClient("test-token")
                with patch.object(client, "request", side_effect=[
                    (202, {"x-ms-operation-id": str(uuid4())}, {}),
                    *[(200, {}, {"status": state})] * 60,
                ]):
                    with self.assertRaises(ValueError):
                        client.definition(WORKSPACE_ID, MODEL_ID, "SemanticModel")


if __name__ == "__main__":
    unittest.main()
