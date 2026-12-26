---
paths:
  - "**/test_*.py"
---

# Tests

- Make no live model or network calls.
- Take expected values from the handbook or the hand-decided claims, never from scorer output.
- Use a temporary run folder, never an existing one under `runs/`.
- Test edit and reject directly. The officer bot only approves.
