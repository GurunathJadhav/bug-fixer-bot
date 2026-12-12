---
name: af-next
description: Determine next action
---
# /af-next
- **Phase:** any | **Preconditions:** `.agentflow/STATE.md` exists and readable
- **Skills:** `using-agentflow` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Reads `STATE.md`; looks up workflow map; outputs exact command + reason; updates `next_action` | **Next:** Recommended command
