# Agent-General Development Plan

[Chinese original](./PLAN.md)

**Status — Design phase**

The first release will let a user complete one task on a Windows computer and verify the result. Later releases will add more tools. The technology choices and example workflow below are proposals that can change as we learn more about users’ needs.

## Roles and responsibilities

| Role | Responsibilities |
| --- | --- |
| Project owner | Choose the business use case and decide whether to enable external services or release changes. |
| ChatGPT / Codex | Break down tasks, define acceptance examples, and independently review the code and test results. |
| Claude Code | Design the implementation, write the application and tests, reproduce issues, and fix them. |

The Codex plugin for Claude Code supports code review during development. It does not automatically sync the two conversations. Use the plan, commit diffs, test results, and review notes in the repository to hand work from one contributor to another.

The application runs independently of the development tools. Routine tasks do not require both models to perform the same work.

## Milestone 1 — Local task assistant

### User story

A user selects a file and asks the assistant to “summarize this CSV, total the amounts by category, and flag invalid rows.” The assistant previews the input file, calculation rules, and output location. Once the user confirms, it generates a report in Chinese. The user can retrieve the result after closing and reopening the application.

This example uses synthetic data to test the workflow. Future use cases can cover other business needs.

### Scope of the first release

1. **Command-line interface.** We recommend Python 3.11 or later, the Python standard library, and SQLite. Provide a Chinese-language interface for previewing, confirming, and cancelling tasks, browsing task history, and retrieving results by task ID. The README must give exact steps for generating the sample report on a Windows computer with no prior setup.
2. **Task planning.** In offline mode, support only the documented summary commands. Convert each supported request into a structured sequence of steps. For an unknown request, explain what the assistant supports. Never guess the user’s intent or run arbitrary commands. Keep the planner separate from the executor so the planner can be replaced later.
3. **Execution.** Read only the CSV file the user selected. Check the header, missing values, and amount formats. Use fixed-point decimal arithmetic and a stable sort by category. Record the line number and reason for each invalid row. Never silently treat an invalid amount as zero. Treat file contents solely as data.
4. **Results.** Assign a unique task ID to each run. Include counts of valid and invalid rows, category subtotals, the grand total, and a list of invalid rows with reasons. Save the report in a separate output directory and leave the input file unchanged. Store the task status, timestamps, result location, and a brief error summary when needed. Exclude raw business records and full prompts from task history.
5. **Task states and safeguards.** Track five states — awaiting confirmation, running, completed, cancelled, and failed. Cancellation must produce no report. Repeated confirmation must never run the same task twice. If the file changes after the preview, require a new preview. When a task fails, explain in Chinese what the user can do next.
6. **Deliverables.** Provide the application, automated tests, a synthetic CSV, the expected report, Chinese usage instructions, and Git ignore rules. The first release must work offline by default without paid API access, model credentials, or access to live business systems.

### Acceptance example

Line 1 contains the header `category,amount`. The table shows lines 2–6 of the input file. Leave the category field on line 6 empty so the CSV line reads `,1.00`.

| CSV line | category | amount | Expected outcome |
| --- | --- | --- | --- |
| 2 | A | 10.10 | Valid |
| 3 | B | 5.00 | Valid |
| 4 | A | 0.20 | Valid |
| 5 | B | abc | Invalid amount |
| 6 | | 1.00 | Missing category |

**Expected report**

| Measure | Expected value |
| --- | ---: |
| Category A subtotal | 10.30 |
| Category B subtotal | 5.00 |
| Grand total | 15.30 |
| Valid rows | 3 |
| Invalid rows | 2 |

The report must identify lines 5 and 6 and explain why each was excluded.

Automated tests must verify the sample results and cover missing columns, an empty file, cancellation, repeated confirmation, input changes after preview, and result retrieval after restarting the application. Verify that the input file remains unchanged. Run tests in temporary directories without real accounts.

## Later milestones

- **Milestone 2 — Optional natural-language planner.** Use mock responses to test response structure, permission checks, timeouts, and exhausted usage allowances. Before connecting a live service, verify which sign-in and billing methods the platform supports. Let users preview outgoing content. Obtain consent before uploading files or switching to a paid API.
- **Milestone 3 — First real business workflow.** Add tools and a local interface for the workflow the user selects. Start with read-only operations. Introduce write operations one at a time and require confirmation for each. Compare results with manual calculations or checks using de-identified samples.
- **Milestone 4 — Scheduled operations.** Once operational needs are clear, add scheduling, retries, budgets, and monitoring. Require separate authorization for sending content externally, publishing, and deleting.

## Commits and review

1. **Prepare the branch.** Inspect the working tree and preserve existing user changes. Create a dedicated feature branch from the latest `main`. Stage only the files for this delivery. Keep credentials, real business data, personal file paths, machine-specific launchers, runtime databases, and generated reports out of the public repository.
2. **Test and review.** Claude Code runs the tests first and shows the actual results. If the official plugin is loaded, run `/codex:review` once before committing or `/codex:review --base main` after committing to review the branch diff. Leave automatic review loops disabled. If the plugin is unavailable, document reproducible steps and mark the review as pending.
3. **Hand off the work.** List the changed files, launch commands, test results, review findings, fixes, and outstanding issues. The project owner decides whether to push or merge. Report a test or review as passed only when the actual output supports that conclusion.
