---
name: af-ask
description: Missing information or ambiguity
---
# /af-ask
- **Phase:** discovery, any | **Preconditions:** Question identified; max 5 questions batched; blocking first
- **Skills:** `requirements-elicitation`, `ambiguity-check` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Creates `agentflow_output/NOTES.md (§ Questions)` with category, blocking flag, recommended default; logs event | **Next:** `/af-ask` or `/af-confirm-understanding`
