---
name: impact-and-audit-summary
description: Consolidate deterministic findings, live-test evidence and downstream impact into a reviewer-facing assessment.
---

Consume change/standards output, `outputs/fabric-audit.json`, correction output, dependency metadata and Playwright results.

- Summarize potentially affected artifacts and distinguish observed lineage from exact visual impact.
- Separate blocking failures, warnings, applied corrections and reviewer recommendations.
- Report authentication/access failures separately from report and page loading failures.
- Include baseline/candidate identifiers and the workflow run ID where available.
- Make no unsupported impact claim and do not approve or bypass promotion gates.
- State unresolved blocking issues as requiring user action before promotion proceeds.
