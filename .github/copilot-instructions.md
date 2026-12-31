Follow [AGENTS.md](../AGENTS.md) and the [contribution guide](../CONTRIBUTING.md) for edits, reviews, issues, PRs, discussions and replies.

Before adding or tightening a security restriction, explain the concrete risk, proposed restriction, affected workflows and compatibility impact. Wait for explicit maintainer approval.

Before human review, commit, push or publication, inspect the full proposed diff, new files, messages and attachments. Repeat after revisions.

1. Keep local settings, backups, unused patches and debug artifacts out of the change.
2. Update existing docs. Remove duplicates, work logs and unconfirmed claims.
3. Tie checks to real failure modes. Preserve safeguards and visible errors. Avoid redundant gates and silent failures.
4. Reuse existing code. Avoid speculative abstractions, dependencies, options and unrelated refactoring.
5. Keep commits focused and descriptive. Preserve human authors, upstream credit, sign-offs and licenses. Retain existing trailers in imported or backported upstream patches. Omit unrelated tool prefixes and new AI signatures. Answer explicit usage fields separately.
6. Keep comments that explain constraints and trade-offs. Remove narration of obvious code.
7. Redact secrets, device identifiers, private paths and addresses from patches, posts, logs and screenshots. Preserve useful evidence.
8. Follow nearby files’ placement and naming. Avoid duplicate trees and redundant nesting. Before adding a top-level directory, explain why existing paths do not fit and get explicit maintainer approval. After moves or renames, check old paths, build inputs, packaging and links.

Fix issues introduced by your changes and recheck the result. In review-only work, report findings without editing. State unresolved issues and test gaps. Keep builds, real device results and user acceptance distinct. Self-review does not authorize publication or replace human review.
