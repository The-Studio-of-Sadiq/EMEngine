# Changes and Review Reports — Index

> **Status:** Active
> **Last updated:** 2026-12-13

This directory stores review evidence and change history. It is append-only: do not rewrite past reports.

## Layout

```text
changes/
├── reviews/YYYY-MM-DD/
│   ├── zoom_out_report.md
│   ├── comprehension_report.md
│   ├── critic_report.md
│   ├── intermediate_zoom_out_report.md
│   ├── implementation_readiness_report.md
│   └── consolidated_review_report.md
├── YYYY-MM-DD_DRIFT_REPORT.md
└── superseded/
```

## Report Rules

- Every report names the target file, the reviewer persona, the document standard, and the context files supplied.
- Findings use severity `🔴 Blocker`, `🟡 Major`, `🟢 Nit`.
- Every Blocker/Major cites the target path plus a heading or a short quote; otherwise it is marked `unverified`.
- Each finding gets a disposition: `PROPOSE FIX`, `CONTEST`, `ESCALATE`, or `DECLINE`.
- The consolidated report contains a traceability matrix from raw finding to action item.
- Goldfish reviewers are fresh-context subagents; record any reviewer that failed and why.

## Change Log

| Date | Change | Files | Review |
| --- | --- | --- | --- |
| 2026-12-13 | Created plan scaffold, eight context/spec docs, repo skeleton, execution plan | `plan/*`, scaffold READMEs | EGM Stages 5–9 |
| 2026-12-13 | Split fixtures into `contract/` and `reference/`; retired `fixtures/golden/` | `fixtures/**`, architecture, ui-context, vscode, cli, cad, specs | Stage 9 fixes |
| 2026-12-13 | Adopted `1.0.1` contract corrections; added wire/run-contract schemas | `plan/design/contract-decisions.md`, scaffold contracts | Stage 9 fixes |
| 2026-12-13 | Added per-task files, owners, dependencies, and measurable gates | `plan/design/execution-plan.md` | Stage 9 fixes |

## Review Reports

- `reviews/2026-12-13/zoom_out_report.md`
- `reviews/2026-12-13/comprehension_report.md`
- `reviews/2026-12-13/critic_report.md`
- `reviews/2026-12-13/intermediate_zoom_out_report.md`
- `reviews/2026-12-13/implementation_readiness_report.md`
- `reviews/2026-12-13/codebase_details_report.md`
- `reviews/2026-12-13/style_report.md`
- `reviews/2026-12-13/consolidated_review_report.md`
- `reviews/2026-12-13/1r_reopen_report.md` (created in Stage 1R)
- `reviews/2026-12-13/release_report.md` (created in Stage 4)

## Source Extracts

`source-extracts/` holds plain-text copies of the cited Google Docs for reviewer use. The `.docx` originals remain in `docs/`; extracts are evidence, not a second source of truth.

## Drift Reports

A drift report compares checked-in documents with the current scaffold/code. Name it `YYYY-MM-DD_DRIFT_REPORT.md`. Each item is a decision: update the document or update the code. Do not silently edit one side.

## Superseded Documents

Move replaced documents to `superseded/` and add a row here with the replacement path. Never delete review history.
