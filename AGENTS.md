# Project instructions

- Use English for code, comments, documentation, issues, commits, branches, and pull requests.
- Preserve official Cozystack ownership, existing applications, secrets, and data. Check live identity before changing infrastructure. Use one coordinator for shared cluster mutations; separate test namespaces and live resources by owner.
- Keep modules small and reuse existing charts and APIs. Avoid duplicate controllers, invented status, unrelated files and excessive comments.
- Develop in an isolated branch/worktree. Report changed files, actual test results, operational evidence, decisions, and remaining limitations to the coordinator. Do not write shared memory or publish unreviewed changes.
- Never commit credentials. External rental tests must stay within the approved provider-specific budget and verify termination of every resource created by the test.
