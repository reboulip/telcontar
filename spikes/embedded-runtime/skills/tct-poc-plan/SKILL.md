---
name: tct-poc-plan
description: Check the state of a telcontar base, then propose a plan and ask for its approval.
---

# Status, then plan

1. Call `kb_status`.
2. Call `plan_create`, then `plan_add_ops` with the proposed operations.
3. Call `plan_preview` and summarise the changes for the user.
4. Call `plan_apply`. The server asks the user for approval. Never retry a refused approval.
