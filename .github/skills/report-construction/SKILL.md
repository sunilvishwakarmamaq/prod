---
name: report-construction
description: Apply repository report construction rules when creating or editing PBIR reports.
---

Read `config/report_creation_rules.json` before creating or modifying report definitions.

## Design
- Use the approved contrast, border radius, background, padding and table alignment rules.
- Preserve minimum 15px visual margins.
- Keep table headers, values and short codes consistently aligned.

## Palette
- Negative, neutral and positive states use only the configured font, cell and bar colors.
- Use text plus icons or labels so meaning is never conveyed by color alone.

## Page and visual structure
- Use 1280 x 720 or larger pages.
- Preserve tab order.
- Keep filter panes, page slicers and reset filters functional and discoverable.
- Enable relevant cross-filter, drill, navigation and bookmark behavior only when it has a clear user purpose.
- Apply a 5px row padding convention to table/matrix rows.

## Data formatting
- Currency: `$#,0.00`
- Percentage: `0.0%`
- Large numbers: thousands separators with at most two decimal places unless a source requires otherwise.
- Separately distinguish subtotals and grand totals.

## Documentation and accessibility
- Include data notes, source names, refresh/query documentation and known limitations.
- Add alt text and a consistent reading/tab order.
- Do not invent unavailable data sources or documentation.

## Safeguards
- This skill may create formatting metadata only where the PBIR property is identifiable.
- Do not alter DAX, relationships, filters, data types or security definitions.
- Run `python scripts/report_creation_rules.py --report <ReportFolder> --output <json>` and revalidate after corrections.
