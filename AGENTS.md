# ArmadaOS Freedom

Read [CONTRIBUTING.md](CONTRIBUTING.md) or [CONTRIBUTING.zh-CN.md](CONTRIBUTING.zh-CN.md) before editing, reviewing or drafting public content. Apply the rules below even when working on an existing branch or continuing another tool's work.

## Before editing

Identify the requested behavior, affected devices and existing implementation. Check the working tree so you can distinguish your changes from other work. For a review-only request, report findings without editing.

Before adding or tightening any security restriction, stop. Explain the concrete risk and evidence, proposed restriction, affected users and workflows, and compatibility impact. Wait for explicit maintainer approval and implement only the approved scope.

## Required self-review

Review your own work before handing it to a human, committing, pushing or opening or updating a PR. Check public posts and replies before sending. Repeat the relevant checks after every revision. Inspect the actual output, including the full branch diff against the target, staged and unstaged edits, new files, commit messages and attachments as applicable.

1. **Repository hygiene.** Check every changed path belongs to the task. Keep local settings, backups, temporary logs, unused patches and debug snapshots out of the change. Verify new files have a consumer or documented purpose. Preserve unrelated work.
2. **Documentation hygiene.** Update the relevant existing guide. Remove duplicated or stale instructions, chat transcripts, work plans, progress reports and acceptance logs. Put change-specific evidence in the PR. Confirm limitations with maintainers before listing them as known issues.
3. **Defensive programming.** Identify the real failure each new check handles and what happens on failure. Avoid duplicate validation, speculative gates and silent fallbacks that hide errors. Preserve necessary safeguards, recovery paths and diagnostics. Apply the approval rule above before changing access or restricting behavior.
4. **Overengineering.** Choose the smallest change that covers the actual use case. Reuse existing code. Remove speculative abstractions, dependencies, options and compatibility layers introduced for hypothetical needs. Separate unrelated refactoring.
5. **Commit hygiene.** Keep one logical change per commit with its tests. Name the component and behavior. Preserve real authors, human co-authors, upstream sources, sign-offs and licenses. AI is a tool even when models change. Omit tool branding, generation notices and AI credits, including tool trailers, from newly authored content. Preserve existing trailers in imported or backported upstream patches. Never invent sign-offs, reviews or tests.
6. **Comment quality.** Explain non-obvious hardware constraints, intent and trade-offs. Remove boilerplate, stale comments and narration of obvious steps. Keep necessary technical detail regardless of length.
7. **Redaction.** Check code, patch headers, paths, titles, messages, screenshots, logs and attachments for credentials, unique device IDs, private addresses and personal details. Redact private data while retaining author credit, relevant runtime paths and reproducible evidence. Recheck that edited patches still apply.
8. **Directory layout.** Before adding or moving files, locate similar files and follow the same directory and naming conventions. Keep root files limited to project entry points, licenses and repository-wide configuration.
   - Keep general device support in `devices/<model>/`. Put shared board device tree sources (`.dts` and `.dtsi`) in `packages/kernel/dts/` so the kernel build can find them. Keep overlay-specific device tree sources (`.dts`, `.dtsi` or `.dtso`) in `packages/kernel/overlays/<overlay>/dts/`; the build copies them when that overlay is selected. Put shared kernel patches in `packages/kernel/patches/`, image build steps in `build_files/` and files installed into the image in `system_files/`.
   - Create subdirectories within the agreed scope only for distinct purposes. Avoid parallel trees, redundant nesting and personal or AI workspaces. Before creating a top-level directory, including a hidden one, explain its purpose and why existing paths do not fit. Wait for explicit maintainer approval.
   - After moving or renaming files or directories, search for the old paths. Update and verify affected patch order, build scripts, image contents and documentation. Report layout changes in the PR.

## Before handoff or publication

- Fix issues you introduced within the requested scope. Re-read the revised diff and rerun affected [checks](docs/testing.md), including `git diff --check` for the proposed changes. Flag unresolved issues or unverifiable claims before proceeding. Do not publish sensitive material.
- Report actual results, failures, skips and gaps. Separate static checks, builds, device tests and user acceptance. Never infer device behavior from a build. Keep self-review notes private and give reviewers only relevant findings and evidence.
- Search for duplicates and use the matching template. Route questions and early ideas to Discussions, actionable problems to Issues and changes to linked PRs. Check automated summaries against the diff. Answer explicit AI usage fields truthfully, separately from author credit.
- Self-review does not replace human review or grant permission to commit, publish or merge.
