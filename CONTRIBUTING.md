# Contributing to ArmadaOS Freedom

[简体中文](CONTRIBUTING.zh-CN.md)

## Where to start

Search [Issues](https://github.com/ArmadaOS-Freedom/armadaos-freedom/issues) and [Discussions](https://github.com/ArmadaOS-Freedom/armadaos-freedom/discussions) first. Add new evidence to an existing thread. Keep posts, replies and reviews focused on technical facts. Distinguish observations from hypotheses and suggestions.

### Discussions

| Category | What to include |
| --- | --- |
| Q&A | Your goal, device, versions, attempts and where you got stuck. Mark the answer that worked. |
| Ideas | A use case, current limitations and trade-offs for an idea still taking shape. |
| General | Context and a specific question for a broader project or community topic. |
| Show and tell | A port or guide, its sources, supported versions, reproduction steps and limitations. |
| Announcements | Project changes, who is affected, when they take effect and any action needed. |
| Polls | The decision, what each option means and how the result will be used. |

When a discussion identifies a reproducible problem or a concrete change, link the issue and discussion to each other. Polls inform decisions. Code review and maintainer approval still apply.

### Issues

Use the [matching form](https://github.com/ArmadaOS-Freedom/armadaos-freedom/issues/new/choose) for one problem at a time. Name the device or component and the behavior in the title.

- **Bug report** — Include device, OS and kernel versions, steps, expected and actual results, and a short relevant log excerpt. For regressions, give the last working version if known.
- **Feature request** — Describe who needs the change, the use case, desired behavior and how to verify it.
- **Device support** — Give the exact model, SoC, OS and bootloader status, public resources and tests you can run. Describe available backups without posting raw partition dumps.

### Pull requests

Find or open an issue before targeting `main`. Link the issue the PR will resolve with `Fixes #123`, `Closes #123` or `Resolves #123` in the description. Alternatively, link it under Development and rerun the Linked issue check. A bare `#123` does not count. Cross-repository issues must belong to the same organization. The existing check exempts bot accounts.

Explain the previous behavior, rationale, change, scope and verification. Link prerequisite PRs and identify the changes to review. Update the original PR with fixes and test results. Check generated summaries against actual behavior. Point review comments at specific code or reproducible observations and distinguish required fixes from suggestions.

## Authors and tools

**Credit the people who authored the work. AI is a tool.** Switching or combining models does not change authorship. Submitters must understand the change, review the full diff, verify public claims and test results, and respond to review.

- Preserve the original Git author and the actual committer. Retain human co-authors and existing sign-offs when submitting on someone else's behalf, backporting or squashing. Never sign for others or invent review or test credits.
- Do not credit AI as author, co-author, signatory, reviewer or tester. Omit unrelated tool prefixes, generation notices and AI signatures, including tool `Assisted-by` trailers, from new branch names, titles, messages, comments and newly written file content. Preserve existing trailers in imported or backported upstream patches.
- When a form asks about AI use, identify the tools and known models there. Say when a model is unknown. Name tools when technically relevant. Model changes need no extra credits or separate commits.

## Self-review before submission

When using AI, have the tool follow [AGENTS.md](AGENTS.md) before human review. Repeat affected checks after every revision. Before committing, pushing, opening or updating a PR, inspect the full diff against the target branch, staged and unstaged edits, new files, commit messages and attachments. Check issues, discussions and replies before posting.

1. **Repository hygiene.** Check that each file belongs to the task and each new file has a purpose. Exclude local settings, backups, temporary logs, debug snapshots and unused patches. Preserve unrelated files and other people's work.
2. **Documentation hygiene.** Update existing guides first. Consolidate duplicate instructions and correct stale content. Keep transcripts, work plans, progress reports and acceptance logs out of the tree. Put change-specific evidence in the PR. Confirm known issues with maintainers before listing them.
3. **Defensive programming.** Identify the actual failure each new check handles and the resulting behavior. Avoid redundant validation, speculative restrictions and silent fallbacks that mask errors. Preserve safeguards, recovery paths and diagnostics. Before adding or tightening security restrictions, explain the risk and evidence, proposal, affected users and workflows, and compatibility impact to maintainers. Obtain explicit approval before implementing the agreed scope.
4. **Avoid overengineering.** Make the smallest change that covers current needs. Reuse existing code. Avoid abstractions, dependencies, options and compatibility layers for hypothetical requirements. Explain effects on other devices when changing shared code.
5. **Commit hygiene.** Keep one logical change per commit with its configuration and tests. Separate unrelated refactoring, dependency upgrades and bulk formatting. Name the component and behavior, for example `fix(input): correct touch coordinates after rotation`. Verify patch sources and follow the [authorship rules](#authors-and-tools).
6. **Comment quality.** Explain hardware timing, protocol constraints, compatibility and trade-offs. Remove obvious narration and stale explanations. Keep detailed comments where the protocol requires them.
7. **Redaction.** Check code, patch headers, commits, posts, replies, logs, screenshots and attachments. Redact credentials, unique device identifiers, unrelated personal data, workstation paths and internal addresses. Preserve author credit, models, versions, error codes and necessary runtime paths. Check that sanitized patches still apply and logs still explain the problem.
8. **Directory layout.** Before adding or moving a file, find a similar file and reuse its directory and naming pattern. Keep only project entry points, licenses and repository-wide configuration at the root.
   - Keep general device support in `devices/<model>/`. Put shared board device tree sources (`.dts` and `.dtsi`) in `packages/kernel/dts/` so the kernel build can find them. Keep overlay-specific device tree sources (`.dts`, `.dtsi` or `.dtso`) in `packages/kernel/overlays/<overlay>/dts/`; the build copies them when that overlay is selected. Put shared kernel patches in `packages/kernel/patches/`. Keep image build steps in `build_files/` and the installed filesystem tree in `system_files/`. Follow existing test, tool and guide locations in `tests/`, `tools/` and `docs/`.
   - Within the approved scope, add a subdirectory only for a distinct purpose. Avoid redundant nesting, parallel trees such as `scripts_v2/` and directories named after a contributor, AI tool or task. Keep temporary reports and local build output out of Git.
   - Before creating a top-level directory, including a hidden one, explain what it will contain and why no existing location fits. Wait for explicit maintainer approval. Describe the change in the PR.
   - After a move or rename, update and verify affected patch order, build scripts, image contents and documentation. Search for stale references to the old path.

Fix issues introduced within the task scope, inspect the final diff and rerun affected tests. In review-only work, report findings without editing. Identify unresolved issues and unverified claims for reviewers. Self-review does not replace human review or grant permission to commit, publish or merge. Keep the review log out of public content.

Cite upstream sources, versions or commits and identify local changes. Preserve authors, sign-offs, copyright and [licenses](LICENSING.md). Keep original patches intact when applying local style conventions.

## Verification

Choose [tests](docs/testing.md) relevant to the change. Where possible, demonstrate a failing case before the fix and a passing case afterward. Distinguish static checks, tests, builds, device results and user acceptance. Identify devices, conditions, failures, skips and untested cases. A successful image build alone cannot establish hardware behavior.
