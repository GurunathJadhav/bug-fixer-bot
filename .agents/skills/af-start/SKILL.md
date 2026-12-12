---
name: af-start
description: No `.agentflow/` exists
---
# /af-start
- **Phase:** none | **Preconditions:** No active `project.md`; workspace writable
- **Skills:** `using-agentflow`, `project-scaffolding` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Declares tier (0/1/2); copies init files; creates `project.md` with owner defaults; logs init event | **Next:** `/af-ask`
