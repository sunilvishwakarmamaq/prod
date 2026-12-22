import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("fabric_audit", ROOT / "scripts/fabric_audit.py")
audit_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit_module)


class FabricAuditTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.previous = audit_module.ROOT
        audit_module.ROOT = self.root

    def tearDown(self):
        audit_module.ROOT = self.previous
        self.temporary.cleanup()

    def write_report(self, root, visual_count=1):
        pages = root / "definition/pages"
        (pages / "page1/visuals").mkdir(parents=True)
        (pages / "pages.json").write_text(json.dumps({"pageOrder": ["page1"]}))
        (pages / "page1/page.json").write_text(json.dumps({"name": "Page 1"}))
        for index in range(visual_count):
            visual = pages / f"page1/visuals/visual{index}"
            visual.mkdir()
            (visual / "visual.json").write_text(json.dumps({"title": f"V{index}"}))

    def write_model(self, root):
        (root / "definition/tables").mkdir(parents=True)
        (root / "definition.pbism").write_text("{}")
        (root / "definition/database.tmdl").write_text("database Model\n")
        (root / "definition/model.tmdl").write_text("model Model\n")
        (root / "definition/tables/Sales.tmdl").write_text("table Sales\n\tmeasure Revenue = 1\n")

    def test_pbir_comparison_detects_visual_set_changes(self):
        baseline, candidate = self.root / "baseline", self.root / "candidate"
        self.write_report(baseline)
        self.write_report(candidate, 2)
        findings = audit_module.compare_pbir(baseline, candidate)
        self.assertTrue(any(f["rule"] == "visual_added" for f in findings))

    def test_malformed_pbir_fails_closed(self):
        candidate = self.root / "candidate"
        (candidate / "definition/pages").mkdir(parents=True)
        (candidate / "definition/pages/pages.json").write_text("{")
        evidence = audit_module.pbir_evidence(candidate)
        self.assertIsNotNone(evidence["error"])

    def test_approved_measure_display_folder_correction_is_low_risk(self):
        model = self.root / "Models/Model.SemanticModel"
        self.write_model(model)
        (self.root / "config").mkdir()
        (self.root / "config/fabric_audit_rules.json").write_text(json.dumps({
            "tmdl": {"measure_display_folder": "CSX Measures"},
            "corrections": {"approved_tmdl_measure_display_folder": True},
        }))
        manifest = {
            "semantic_model_path": "Models/Model.SemanticModel",
            "report_path": "Reports/Model.Report",
        }
        (self.root / "promotion.json").write_text(json.dumps(manifest))
        args = type("Args", (), {
            "manifest": Path("promotion.json"),
            "output": Path("autofix.json"),
        })()
        audit_module.autofix(args)
        text = (model / "definition/tables/Sales.tmdl").read_text()
        self.assertIn("displayFolder: 'CSX Measures'", text)

    def test_table_removal_is_blocking(self):
        baseline, candidate = self.root / "baseline", self.root / "candidate"
        self.write_model(baseline)
        self.write_model(candidate)
        (baseline / "definition/tables/Removed.tmdl").write_text("table Removed\n")
        findings = audit_module.compare_tmdl(baseline, candidate)
        removed = [f for f in findings if f["rule"] == "tmdl_object_removed"]
        self.assertTrue(removed)
        self.assertEqual(removed[0]["severity"], "blocking")


if __name__ == "__main__":
    unittest.main()
