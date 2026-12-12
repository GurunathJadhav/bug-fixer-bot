---
name: af-help
description: Query help or command syntax
---
# /af-help
- **Phase:** any | **Preconditions:** `workflow-map.md` accessible
- **Skills:** `using-agentflow` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Outputs command syntax, preconditions, postconditions, and usage guidance; no state change | **Next:** Return to `next_action`
