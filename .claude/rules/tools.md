---
paths:
  - "starter/**/*.py"
---

# Facts tools

- Follow the "Rules of thumb" at the top of the upstream `starter/tools.py`.
- Read claims and attachments through `INBOX` and `ATTACH`. Hidden runs override both.
- Return "no coverage" separately from "nothing found". The METAR archive covers only some airports.
- Don't use `get_flight`'s arrival delay for rebooked passengers. It compares the replacement flight with its own schedule.
- Cancelled flights have no `off_block_utc`. Never treat a missing time as zero delay.
- In payment history, only `EU261_COMP` is compensation. The payment service calls it `COMPENSATION`.
