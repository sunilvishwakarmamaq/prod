import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("report_creation_rules", ROOT / "scripts/report_creation_rules.py")
rules_module = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rules_module)


class ReportCreationRuleTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.previous = rules_module.ROOT
        rules_module.ROOT = self.root

    def tearDown(self):
        rules_module.ROOT = self.previous
        self.temporary.cleanup()

    def test_standard_page_and_visual_passes(self):
        (self.root / "config").mkdir()
        (self.root / "config/report_creation_rules.json").write_text(
            (ROOT / "config/report_creation_rules.json").read_text()
        )
        report = self.root / "Reports/Example.Report"
        pages = report / "definition/pages"
        (pages / "Overview/visuals/Visual1").mkdir(parents=True)
        (pages / "pages.json").write_text(json.dumps({"pageOrder": ["Overview"]}))
        (pages / "Overview/page.json").write_text(json.dumps({
            "width": 1280,
            "height": 720,
        }))
        (pages / "Overview/visuals/Visual1/visual.json").write_text(json.dumps({
            "position": {"x": 24, "y": 24, "tabOrder": 0},
        }))
        (report / "definition").mkdir(exist_ok=True)
        (report / "definition/report.json").write_text("{}")
        args = type("Args", (), {
            "report": Path("Reports/Example.Report"),
            "output": Path("report-rules.json"),
        })()
        self.assertEqual(rules_module.audit(args), 0)

    def test_small_page_is_reported_below_standard(self):
        (self.root / "config").mkdir()
        (self.root / "config/report_creation_rules.json").write_text(
            (ROOT / "config/report_creation_rules.json").read_text()
        )
        report = self.root / "Reports/Example.Report"
        pages = report / "definition/pages"
        pages.mkdir(parents=True)
        (pages / "pages.json").write_text(json.dumps({"pageOrder": ["Overview"]}))
        (pages / "Overview").mkdir()
        (pages / "Overview/page.json").write_text(json.dumps({
            "width": 800,
            "height": 600,
        }))
        args = type("Args", (), {
            "report": Path("Reports/Example.Report"),
            "output": Path("report-rules.json"),
        })()
        findings = rules_module.validate_report(report, rules_module.read_json(
            ROOT / "config/report_creation_rules.json"
        ))
        self.assertTrue(any(f["rule"] == "page_width_below_standard" for f in findings))
        self.assertTrue(any(f["rule"] == "page_height_below_standard" for f in findings))


if __name__ == "__main__":
    unittest.main()
