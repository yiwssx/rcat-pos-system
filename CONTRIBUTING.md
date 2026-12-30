# Contributing

1. Read AGENTS.md and matching .agents/skills/*/SKILL.md.
2. Use the relevant existing GitHub Issue as the sole work tracker; the [Restricted Pilot master #13](https://github.com/yiwssx/rcat-pos-system/issues/13) indexes the accepted scope and deferred work. Do not recreate Markdown task trackers or open replacement Issues for completed work.
3. Branch from main with feat/, fix/, docs/ or chore/ prefix.
4. Use a pull request and fill .github/pull_request_template.md.
5. Run only relevant project tests plus global safety checks; document missing test coverage.
6. Never log/commit credentials or real personal/payment information.
7. Avoid adding packages or new services without explaining why built-ins are insufficient.
8. Changes affecting payments, tenant isolation or migrations require adverse-case test evidence.
9. Merge only after CI/review and explicit authorization where required. Record exact source, CI, deployment and acceptance separately in the Issue; link the PR without automatically closing a broader workstream.

