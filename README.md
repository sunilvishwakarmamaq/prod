# prod

Production branch for the prod workspace.

## Workflow-owned report/model promotion

The promotion scripts, validation skill, and active workflow live on `dev`.
The dispatch workflow YAML is also registered on default branch `main`, as
required by GitHub. No default-branch change is needed. Always dispatch with
`ref: dev`; the job deliberately skips runs against `main` or any other ref.
Registering the YAML on `main` does not deploy or change Fabric items.

Run **Extract Fabric definitions and open PR** against `dev` with:

- `workspace_id`
- `report_item_id`
- `semantic_model_item_id`, the model referenced by that report
- `confirm_repo_storage=true`, only after approval for this repository's visibility

**This repository is currently public.** Extracted definitions and their history
would be publicly readable. Do not approve storage unless the content is
non-sensitive and explicitly approved for public disclosure. The workflow warns
on public repositories. It does not change repository visibility or other settings.

```text
Workspace + report/model IDs
  -> Fabric REST extraction and Git-ready conversion
  -> Reports/<logical-id>.Report/ and Models/<logical-id>.SemanticModel/
  -> workflow creates promotion/<run-id>-<attempt> from current dev
  -> commit and PR to dev
  -> deterministic skill validates committed content
       PASS: merge exact validated head into dev
       FAIL: leave PR open and dev unchanged
  -> create/reuse release PR from dev to main
  -> revalidate the exact release head and build a read-only Source deployment plan
  -> merge the pinned release PR into main
  -> check out that exact main merge commit
  -> directly deploy the selected semantic model, then report, using Fabric REST
  -> read definitions back and verify the report binding and structural rules
```

Only the workflow creates the request branch. Existing named Git item folders are
reused when their logical IDs match. Other reports, models, notebooks, app
backends, and lakehouses are not rewritten. A report's Git reference points
across folders to `../../Models/<model-folder>`.

## Validation skill

[`skills/fabric-promotion-validation/SKILL.md`](skills/fabric-promotion-validation/SKILL.md)
contains the machine-readable rules:

1. At least one report page, including hidden/tooltip pages.
2. Fewer than ten visual containers on every page; exactly ten fails.
3. At least one semantic-model table declaration in TMDL.

The workflow invokes the skill with
[`scripts/fabric_promotion.py`](scripts/fabric_promotion.py). Python enforces
the rules; cloud Copilot CLI is not required and AI cannot override a failure.
These are structural checks, not full PBIR/TMDL compilation, DAX or refresh tests.

## One-time setup and dispatch

- Keep `main` as the default branch and retain the dispatch workflow YAML on
  both `main` and `dev`. Select `dev` when manually running it; Rayfin must send
  `ref: dev`. Keep the registered YAML aligned when changing workflow inputs.
- Store a fresh delegated Fabric token as the Actions repository secret
  `FABRIC_ACCESS_TOKEN`. Secrets do not transfer from another repository and
  short-lived tokens expire; never put the token in source, inputs, or logs.
- The Fabric user needs report/model read-write permissions and delegated scopes
  `Report.ReadWrite.All` and `SemanticModel.ReadWrite.All`, or `Item.ReadWrite.All`.
  The same user needs Contributor or higher access to the Source workspace to
  create items. No Source workspace Git connection or Git-update scope is needed.
- Allow GitHub Actions to create pull requests. The workflow requests contents,
  pull-request, and commit-status write permissions and uses hosted Ubuntu.
- Merge commits must be enabled. Protect branches and require the
  `fabric-promotion/validation` status where available. Without protection,
  direct pushes or manual merges can bypass the workflow.
  The workflow never bypasses required reviews or other branch rules; those can
  block the automatic main merge until their requirements are satisfied.

Rayfin should dispatch:

```http
POST /repos/sunilvishwakarmamaq/prod/actions/workflows/extract-definitions-and-pr.yml/dispatches
```

```json
{
  "ref": "dev",
  "inputs": {
    "workspace_id": "<workspace-guid>",
    "report_item_id": "<report-guid>",
    "semantic_model_item_id": "<model-guid>",
    "confirm_repo_storage": true
  }
}
```

Set storage approval only after the caller has the required organizational
approval; do not silently hardcode approval in the app.

## Git identity and branch synchronization

Fabric definitions are decoded into Git item layout with canonical `.platform`
metadata (`config.version: "2.0"`). Assigned logical IDs are preserved. Missing
or all-zero IDs receive distinct deterministic IDs based on source workspace
and item IDs. PBIR and PBIR-Legacy reports and TMDL models are supported.

The selected report must reference the selected model before its source
connection is replaced with the relative Git reference. A same-name baseline
item with a different logical ID fails until cross-workspace mapping is resolved.
An assigned logical ID in another folder is not automatically remapped by name.

`main` was reverse-merged into `dev` before this automation was installed.
After production-only changes, merge `main` into `dev` through a reviewed
operation rather than resetting either branch. Dev normally stays ahead while
there are unreleased changes.

## Direct Source deployment

Source workspace is configured as
`f1968eb1-c6f9-48fe-96a7-05f3e7c9eca0` in the workflow. Deployment is implemented
in [`scripts/deploy_fabric_items.py`](scripts/deploy_fabric_items.py).

- Git integration is not required. The workflow never connects, initializes,
  or changes the Source workspace Git configuration.
- Match Source items by unique, case-insensitive display name and item type.
  Update an existing match; create an item when no match exists. Ambiguous
  matches fail rather than guess. Renaming a source item can create a new target;
  this flow does not rename or delete existing target items.
- The read-only plan checks existing definitions and records their fingerprints.
  Before writing, the deployment checks that the targets and selected main files
  still match that plan. This is a concurrency guard, not an atomic lock.
- Deploy the model first. Rewrite the report's Git `byPath` reference into
  `byConnection` using the actual target semantic-model ID, then deploy the report.
- Never send Git `.platform` metadata or unrelated notebooks, apps, lakehouses,
  reports, or models in deployment requests.
- Wait for asynchronous API operations. Read definitions back, verify the target
  report-to-model binding, and rerun structural validation. Page/visual/table
  counts must match the selected main definitions. This is not a byte-for-byte
  comparison, full semantic compilation, or interactive report-rendering test.

The three jobs separate promotion, main release, and Source deployment. The main
merge is already complete if the final deployment job fails. Fabric item updates
are **not transactional**: the model can update before a report failure. The run
fails explicitly, reports completed item IDs, and does not roll back or delete
anything automatically. Inspect partial results before retrying. If a target has
changed since planning, generate a fresh plan in a new run instead of bypassing
the concurrency check.

This deploys definitions only. It does not configure data-source credentials,
gateway/capacity bindings, sensitivity labels for newly created items, model
refresh, notifications, or workspace Git sync metadata. Verify those separately
before production use. If Source is Git-connected, REST updates can appear as
uncommitted workspace changes; do not mix the two deployment modes blindly.

## Local checks

No Python dependencies are required:

```powershell
python -B -m unittest discover -s tests -v
```

## Fabric promotion audit

The promotion workflow can run deterministic PBIR/TMDL comparison and low-risk
TMDL corrections before opening the promotion PR. Configuration is in
`config/fabric_audit_rules.json`; approved correction rules are applied by
`scripts/fabric_audit.py`.

The audit writes `outputs/fabric-audit.json`, and after corrections
`outputs/fabric-audit-after-autofix.json`. The workflow uploads these files
and Playwright results as run artifacts. A blocking audit finding fails the
workflow and prevents promotion; warnings do not override blocking rules.

Optional report loading uses `live-testing/report-load.spec.js`. Supply
`report_url` when dispatching the workflow and use an authorized test identity
or browser storage state that is handled outside source control.

## Complete audit evidence

Dispatching from `dev` accepts `production_baseline_ref` and defaults it to
`main`. The manifest records both baseline and candidate identities. The workflow
runs:

1. PBIR page, visual, filter, slicer, layout, navigation and binding comparison.
2. TMDL table, measure/DAX, column/data-type, relationship, role/security,
   partition and expression comparison.
3. Supported lineage/dependency extraction and report model-reference evidence.
4. Optional Playwright report loading with authentication/access classification,
   elapsed time, console failures and screenshots.
5. Approved low-risk TMDL metadata corrections, followed by deterministic
   revalidation.
6. Copilot skill interpretation when `COPILOT_CLI_COMMAND` is configured.
7. A consolidated `fabric-assessment.json` payload for Rayfin.

Set repository variable `COPILOT_CLI_COMMAND` only to an authorized Copilot CLI
invocation. Set repository secret `RAYFIN_CALLBACK_TOKEN` for authenticated
callback delivery. Supply `rayfin_callback_url` when dispatching the workflow.
The consolidated payload is always retained as workflow evidence.

CSX standards remain intentionally out of scope. Corrections are limited to
predefined TMDL display-folder, description and format properties. DAX,
relationships, filters, data types and security objects are never auto-corrected.

## Report construction rules

When creating or editing PBIR reports, apply
`config/report_creation_rules.json` and the
`.github/skills/report-construction/SKILL.md` instructions. The deterministic
validator is `scripts/report_creation_rules.py`. It checks page dimensions,
visual margins and tab-order metadata and records deviations as blocking or
warning findings.

Formatting values include the approved palette, typography, table padding,
currency/percentage/large-number formats, accessibility and data-documentation
requirements. Theme, visual formatting and page layout changes remain subject
to explicit evidence and are not silently applied to business logic.
