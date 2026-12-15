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
  -> STOP: main is not automatically merged or deployed
```

Only the workflow creates the request branch. Existing named item folders are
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
- Allow GitHub Actions to create pull requests. The workflow requests contents,
  pull-request, and commit-status write permissions and uses hosted Ubuntu.
- Merge commits must be enabled. Protect branches and require the
  `fabric-promotion/validation` status where available. Without protection,
  direct pushes or manual merges can bypass the workflow.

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

No Fabric workspace Git connection, workspace synchronization, deployment, or
notifications are performed by this workflow.

## Local checks

No Python dependencies are required:

```powershell
python -B -m unittest discover -s tests -v
```
