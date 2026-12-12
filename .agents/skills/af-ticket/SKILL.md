---
name: af-ticket
description: Feature, bug, or task definition
---
# /af-ticket
- **Phase:** tickets, any | **Preconditions:** Requirements baseline exists (or bug/change intake)
- **Skills:** `user-story-writing`, `ticket-breakdown` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Creates `agentflow_output/ACTIVE.md` with Given/When/Then criteria, verification methods, size, test plan | **Next:** `/af-coverage` or `/af-edit-plan`
