---
paths:
  - "starter/**/*.py"
---

# Decisions, officer pauses and actions

- If an installed LangChain or LangGraph API differs from the starter or the documentation, report it. Don't guess.
- Payments and letters are internal code, not agent tools, despite the suggestions in `starter/tools.py`.
- The officer gate and console read the validated decision, not the model's tool arguments.
- `submit_decision` pauses through `HumanInTheLoopMiddleware`; `ask_officer` pauses through `interrupt()`.
- In a resumable node, put no non-idempotent side effects before an `interrupt()`. The node runs again from its first line on resume.
- If the officer's answer doesn't settle a question, use only a handbook-supported fallback or one approved in `BACKLOG.md`. If neither exists, hold or escalate the claim. The officer bot never supplies new facts.
- `send_payment` returns the earlier payment for a reused key, even if the amount differs. Compare amounts.
- `send_letter` has no duplicate protection. Check the outbox first.
