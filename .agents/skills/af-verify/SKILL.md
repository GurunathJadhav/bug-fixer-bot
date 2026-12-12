---
name: af-verify
description: Slice or step edit made
---
# /af-verify
- **Phase:** implementation | **Preconditions:** Edit made within manifest budget; unverified step/slice active
- **Skills:** `anti-hallucination-verification`, `tdd-implementation`, `frontend-and-ui-craft` (load from `.agentflow/skills/`)
- **Outputs:** Update `agentflow_output/ACTIVE.md`, `ARCHIVE.md`, or `NOTES.md` (inline, no YAML boilerplate) + `.agentflow/STATE.md`
- **Postconditions:** Runs tests, build/lint, + live runtime/UI smoke check; saves raw output in `evidence/`; writes `agentflow_output/ACTIVE.md (inline verification)`; clears step | **Next:** Next slice or `/af-diff-check`
