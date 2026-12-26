# DelayDesk: Approved Backlog

**Status:** approved 25 December 2026. Planning review closed.
**Scope:** 42 stories in six epics. The dashboard generates IDs for stories that don't have one.
**Target:** Level 1 is primary; Level 2 is secondary.
**Deadline:** Sunday 27 December 2026.

## Project-wide rules

- The agent has at least 10 registered, tested tools.
- Each completed claim produces exactly one structured final decision.
- The agent can't access `eval/`, and a test proves it. Only the separate scorer reads the answer key.

## Epic 1: Plan and architecture

*Remaining planning is time-boxed to 60–90 minutes.*

| Story | Done when |
|:--|:--|
| Set up the project from `C:\p2-delaydesk` | `starter` name kept, `.gitignore` checked, model access and budget confirmed, first commit made |
| MK-1: Plain delay by hand (`CLM-26-10484`) | Evidence, calculations, handbook references, outcome, reason code and gate result recorded |
| MK-2: Weather delay by hand (`CLM-26-10622`) | Same as MK-1 |
| Cancellation by hand (`CLM-26-10490`) | Same as MK-1 |
| MK-3: Validate and finalize the existing tool inventory | `architecture/ToolInventory.drawio.html` checked against the three claims and changed only where needed |
| Finalize the architecture and officer gate | M1 corrections agreed; historical documents kept |

Known MK-3 updates: `commit_decision` becomes `submit_decision`, and overlapping tools take the starter's names.

## Epic 2: Facts tools

*Every story needs tests, explicit missing-data handling and no `eval/` access.*

| Story | Done when |
|:--|:--|
| MK-5: `get_flight` and journey delay | A separate function measures rebooked passengers against their original arrival |
| MK-6: `great_circle_km` | Uses first origin to final destination |
| MK-7: `check_atfm` and `get_metar` | Uses `route_airspace.md`; "no data" never means good weather |
| MK-8: `search_policy` | Searches only Handbook v5 and relevant regulation documents |
| Claim and attachment retrieval | Inbox and attachment paths are configurable |
| Reservation retrieval | Returns ticket type, boarding, rebookings and cancellation notices |
| Inbound aircraft | Follows the same aircraft back up to three sectors |
| OCC logs | Returns entries or an explicit "none" |
| Payment history | Separates `SETTLED` from `RETURNED`; escalates uncertain status |
| Payout validation | Checks IBAN checksum and SWIFT details |
| Compensation, care and FX calculations | Code applies bands, reductions, caps and rates, and excludes alcohol |

## Epic 3: The decision agent

**Status:** complete, approved and merged on 26 December 2026 in [PR #4](https://github.com/Manoj10041996/DELAYDESK/pull/4), merge commit `5ff4250`. [CI on `main`](https://github.com/Manoj10041996/DELAYDESK/actions/runs/51997610881) passed: 456 tests, none skipped. The decisions haven't been scored yet; that is Epic 6.

| Story | Done when | Completed: evidence |
|:--|:--|:--|
| Validated claim state and decision | Code fills the numbers; there is one structured decision per completed claim | `test_decision.py` |
| Claimant and authorization rules | Name matching and power of attorney follow the handbook | `test_authorization.py` |
| Disruption cause rules | OCC authority and evidence requirements apply | `test_cause.py` |
| Compensation eligibility rules | Handbook section 2 order is followed | `test_compensation_rules.py` |
| Care eligibility rules | Care is decided separately from compensation | `test_care_rules.py` |
| Agent harness, prompt and limits | Uses `gpt-4.1-mini` with 10+ registered tools; `eval/` is blocked, failures are isolated per claim, and limits are tested across pauses | `test_agent.py`, `test_run_batch.py`, `test_isolation.py`, `test_crash_safety.py` |
| Decision agent smoke test | Runs sample claims without scoring | Six claims, unscored, USD 0.034; see `docs/setup-notes.md` |

## Epic 4: Officer in the loop

| Story | Done when |
|:--|:--|
| A1–A4 approval matrix | Reads validated state; multilingual A4 tests pass; uncertain A4 pauses only once |
| Officer clarification (`ask_officer`) | Uses the answer without repeated questions |
| Officer authorization | Approve, edit and reject tested; one revision, always re-reviewed, then held |
| Decision and officer-log recording | Batch and console share one recorder; only the officer workflow sets review fields; holds stay operational |
| Durable checkpointing and recovery | A paused claim survives a killed process, using a pause-and-wait mode |

**Mandatory for Epic 4: officer approval persistence.** Epic 4 can't close until this passes. It belongs to "Decision and officer-log recording".

- Today, a crash after the officer approves and before `decisions.jsonl` is written keeps the decision but loses the approval. The flag then reads "not reviewed", never "approved" (`tests/test_crash_safety.py`).
- The officer's action must be saved together with the decision, so a crash at any point keeps both or neither. Tests kill the process at each point.
- A record that needs an officer but has no saved approval must be recognizable as such, and must never count as authorized or ready to pay. Epic 5 payments must check this.

## Epic 5: Safe actions

| Story | Done when |
|:--|:--|
| Idempotent payments | Key uses claim, booking passenger and type; shared care is paid once; amount mismatches are held |
| Decision letters | Code-filled templates pass content tests; no invented recipients or duplicate letters |
| Durable completion | Authorize, persist, pay, confirm, communicate, complete; rerun, resume, partial payment, crash and concurrency tests pass |

## Epic 6: Report, score and demo

*Listed in execution order.*

| Story | Done when |
|:--|:--|
| First scored batch | All 60 public claims processed in a fresh folder; real scorer output saved; experiment log started |
| Time-boxed fixes | Each fix cites a general rule and has a regression test |
| Restart proof | `submission/restart.md` shows pause, kill and resume |
| Fresh-clone rehearsal | The mentor's exact command works with another inbox |
| Final clean run and score | All 60 claims processed into `runs/final/`; `score_gold_public.json` and level saved |
| `ARCHITECTURE.md` | Authoritative version complete; historical documents kept |
| `REPORT.md` | All seven sections complete |
| Demo video | Isolated run shows an edited payment and a restart, within five minutes |
| README | Setup, one run command and video link |
| Submission check | No secrets; `runs/final/` committed and pushed |

## Provisional assumptions

The handbook doesn't settle these points. They are our working assumptions, not confirmed rules, and they don't block any story. Assumptions 5 to 7 were approved on 26 December 2026 as provisional interpretations, not as Handbook v5 requirements.

| # | Open point | Assumption |
|:--|:--|:--|
| 1 | Which reason wins for `CLM-26-10526`: `SEPARATE_BOOKINGS` or `DELAY_UNDER_3H`? | Check the Corvia booking first. If it earns nothing, use `SEPARATE_BOOKINGS`, as Handbook section 4.2 describes. Neither reason pays compensation. |
| 2 | Does A4 apply to `NEED_INFO`? | A4 alone doesn't pause a `NEED_INFO`, but the flag stays for later decisions. A3 always pauses. |
| 3 | Who receives a letter when no address exists? | Record the decision and the missing recipient, and send no letter. Don't use the passenger's booking email for an agency. |
| 4 | When does the evidence window end for a cancelled flight? | Check evidence around the cancellation time. If it's unclear, ask the officer once. If still unproven, the defence fails, because Handbook section 6 puts the burden of proof on Corvia. |
| 5 | What if the delay is exactly 180 minutes and the officer adds nothing? | Section 4.1 says to ask an officer first. If the answer settles nothing, pay, because the same section makes compensation due at 180 minutes or more. |
| 6 | What if only some claimants match the booking? | `NEED_INFO` with `BOOKING_NOT_FOUND` for the whole claim, following section 2 step 3. |
| 7 | Which reason wins when a weather defence fails and a 50% reduction also applies? | The failed-defence reason, because step 9 comes before step 10. The amount is still reduced. |

## Known risk

A claim still on hold in an unattended run counts as undecided. On the public set, even one fails Level 1.

**Open, for mentor clarification.** Three situations have no handbook rule and no approved fallback, so Epic 3 holds them for an officer. No rule may be invented for them. None occurs in the public claims, but the hidden ones may contain them:

- A passenger checked in but didn't board, and the record gives no reason.
- The passenger chose to change flights, so there is no original schedule to measure against.
- Care after a missed connection, when the two departure delays lead to different amounts.

## Deferred

Officer notes, time travel, PII middleware, MCP server, officer web page, streaming and tracing.
