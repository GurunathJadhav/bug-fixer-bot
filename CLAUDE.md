<!-- agentflow:begin v1.0.0 -->
@AGENTS.md

## Claude Code — Agentflow Wiring
- Command routing lives in `.agentflow/workflow-map.md` (single source of truth); the 8 core `/af-*` slash commands are generated in `.agents/skills/af-*`.
- Outputs live in `agentflow_output/` (`ACTIVE.md`, `ARCHIVE.md`, `NOTES.md`) and the dashboard is `report.html` at project root.
- Skills live in `.agentflow/skills/<name>/SKILL.md`; load on demand as the router (`using-agentflow`) directs.
- Path-scoped rules are supported via `.claude/rules/*.md` (optional `paths:` front matter) if you want extra enforcement reminders.

## Recommended Permission Settings
- Auto-approve / bypass modes OFF (never `--dangerously-skip-permissions`).
- Require confirmation for shell commands outside the project allowlist.
- Reject writes or edits outside the actively approved Edit Manifest.
- Bypass modes undermine human approvals: Agentflow's approvals are only as strong as these settings.
<!-- agentflow:end -->
