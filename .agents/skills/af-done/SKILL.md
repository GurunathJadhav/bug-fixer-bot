---
name: af-done
description: Review passed with no blocking findings
---
# /af-done
- **Phase:** implementation | **Preconditions:** All criteria verified; runtime smoke green; diff clean; review passed
- **Skills:** `change-control`, `using-agentflow` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Freezes ticket files in protected registry; ticket status `done`; edit lock `locked`; updates `STATE.md` | **Next:** `/af-next` or `/af-accept`
