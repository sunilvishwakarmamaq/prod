"""Consolidate evidence and optionally invoke an external Copilot CLI command."""

import argparse
import json
import shlex
import subprocess
import sys
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener


ROOT = Path.cwd()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def load_optional(path):
    return read_json(ROOT / path) if (ROOT / path).exists() else None


def generate(args):
    audit = read_json(ROOT / args.audit)
    corrections = load_optional(Path(args.corrections))
    live = load_optional(Path(args.live))
    dependencies = load_optional(Path(args.dependencies))
    report_rules = load_optional(Path(args.report_rules))
    manifest = audit["candidate"]["manifest"]

    prompt_parts = [
        (ROOT / ".github/skills/change-and-standards/SKILL.md").read_text(encoding="utf-8"),
        (ROOT / ".github/skills/impact-and-summary/SKILL.md").read_text(encoding="utf-8"),
        (ROOT / ".github/skills/report-construction/SKILL.md").read_text(encoding="utf-8"),
        json.dumps({"audit": audit, "corrections": corrections, "live": live, "dependencies": dependencies, "report_rules": report_rules}, indent=2),
    ]
    prompt = "\n\n".join(prompt_parts)
    ai_assessment = None
    cli = __import__("os").environ.get("COPILOT_CLI_COMMAND")
    if cli:
        try:
            command = shlex.split(cli) + ["-p", prompt]
            completed = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=180)
            ai_assessment = {
                "status": "success" if completed.returncode == 0 else "failed",
                "output": completed.stdout.strip(),
                "error": completed.stderr.strip() if completed.returncode else "",
            }
        except (OSError, subprocess.TimeoutExpired) as error:
            ai_assessment = {"status": "failed", "output": "", "error": str(error)}

    blocking = [
        item for item in audit["findings"]
        if item["severity"] == "blocking"
    ]
    live_blocking = bool(live and live.get("decision") == "fail")
    report_rule_blocking = bool(report_rules and report_rules.get("decision") == "fail")
    assessment = {
        "schema_version": "1.0",
        "run_id": __import__("os").environ.get("GITHUB_RUN_ID", ""),
        "workflow_url": __import__("os").environ.get("GITHUB_SERVER_URL", "").rstrip("/") + "/" + __import__("os").environ.get("GITHUB_REPOSITORY", "") + "/actions/runs/" + __import__("os").environ.get("GITHUB_RUN_ID", ""),
        "baseline": audit["baseline"],
        "candidate": audit["candidate"],
        "manifest": manifest,
        "deterministic": {
            "decision": "fail" if blocking or live_blocking or report_rule_blocking else audit["decision"],
            "blocking_count": len(blocking),
            "warning_count": audit["counts"]["warning"],
            "findings": audit["findings"],
            "corrections": corrections,
            "live_loading": live,
            "dependencies": dependencies,
            "report_construction": report_rules,
        },
        "ai_assessment": ai_assessment,
        "recommendation": "Block promotion: unresolved blocking findings require intervention." if blocking or live_blocking or report_rule_blocking else "Proceed only through the existing approval and validation workflow.",
        "promotion_authority": "none",
    }
    write_json(ROOT / args.output, assessment)

    if args.callback_url:
        token = __import__("os").environ.get("RAYFIN_CALLBACK_TOKEN", "")
        request = Request(
            args.callback_url,
            data=json.dumps(assessment).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}" if token else "",
            },
        )
        try:
            with build_opener().open(request, timeout=60) as response:
                assessment["rayfin_callback"] = {"status": response.status, "delivered": 200 <= response.status < 300}
        except (HTTPError, URLError, TimeoutError, OSError) as error:
            assessment["rayfin_callback"] = {"status": "failed", "delivered": False, "error": str(error)}
            write_json(ROOT / args.output, assessment)
            print(f"Rayfin callback failed: {error}", file=sys.stderr)
            return 1
        write_json(ROOT / args.output, assessment)
    print(json.dumps(assessment))
    return 0 if assessment["deterministic"]["decision"] == "pass" else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--audit", type=Path, required=True)
    parser.add_argument("--corrections", default="outputs/fabric-autofix.json")
    parser.add_argument("--live", default="outputs/playwright-results.json")
    parser.add_argument("--dependencies", default="outputs/dependency-audit.json")
    parser.add_argument("--report-rules", default="outputs/report-construction-rules.json")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--callback-url")
    args = parser.parse_args()
    try:
        return generate(args)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"Assessment generation failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
