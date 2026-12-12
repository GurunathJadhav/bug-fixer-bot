---
name: af-status
description: Inspect operational status
---
# /af-status
- **Phase:** any | **Preconditions:** `STATE.md` exists and readable
- **Skills:** `using-agentflow` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Outputs current phase, edit lock state, tier, active ticket/manifest, ticket counts, next action | **Next:** Continue to `next_action`
