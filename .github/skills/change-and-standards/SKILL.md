---
name: change-and-standards-assessment
description: Interpret deterministic PBIR and TMDL findings and recommend approved corrections without overriding failures.
---

Consume `outputs/fabric-audit.json`, Git diffs, `config/fabric_audit_rules.json`, and live-loading evidence.

- Summarize observed PBIR/TMDL changes by report, page, visual and semantic model.
- Explain exact evidence for failed standards and reference checks.
- Never claim intent or impact absent from evidence.
- Invoke `python scripts/fabric_audit.py autofix --manifest <manifest> --output <correction-output>` only for rules marked approved in configuration.
- Never auto-correct business logic, DAX, relationships, filters, data types or security.
- Re-run deterministic validation after every correction.
- Escalate ambiguous or functionally significant issues for reviewer intervention.
- The skill has no promotion authority; deterministic blocking findings remain blocking.
