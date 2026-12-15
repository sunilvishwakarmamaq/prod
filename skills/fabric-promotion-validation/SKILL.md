---
name: fabric-promotion-validation
description: Validate extracted Fabric report and semantic-model definitions before a promotion PR can merge into dev.
---

# Fabric promotion validation

The workflow invokes this skill deterministically through
`python scripts/fabric_promotion.py validate --manifest <request.json> --skill skills/fabric-promotion-validation/SKILL.md`.
The runner reads the following rules from this file; an AI agent is not needed
and cannot override a failure.

```json
{
  "minimum_report_pages": 1,
  "maximum_visuals_per_page_exclusive": 10,
  "minimum_semantic_model_tables": 1
}
```

## Rules

- A report must contain at least one page, including hidden and tooltip pages.
- Every page must contain fewer than ten visuals: zero through nine pass;
  exactly ten fails. Count all visual containers, including group containers.
- A semantic model must contain at least one table declaration in its exported
  TMDL table files. An empty file or comment is not a table.
- Missing, malformed, conflicting, or unsupported definitions fail closed.

PBIR and PBIR-Legacy reports are supported. Semantic-model extraction requests
TMDL; this runner does not invent TMDL from TMSL or translate legacy report JSON
into PBIR. Both report formats already support Fabric Git integration.

These are basic structural checks, not a full PBIR schema validator, TMDL
compiler, refresh test, DAX validator, or deployment test. A pass permits the
workflow to merge only the exact validated PR head into `dev`. A failed run
leaves the PR open with a failing commit status.

The same rules run again on the pinned release head before merging into `main`.
After direct Fabric REST deployment, the workflow checks the target report's
model binding and reruns the structural rules on read-back definitions. These
checks do not require a workspace Git connection or configure model refresh.
