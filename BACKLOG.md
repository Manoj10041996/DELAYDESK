# DelayDesk: Approved Backlog

**Status:** approved 25 December 2026. Planning review closed.
**Scope:** 35 stories in six epics. Epic 6 went from ten stories to three on 27 December 2026, to match the Jira board; no required deliverable was dropped. The dashboard generates IDs for stories that don't have one.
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

**Status:** complete, approved and merged on 27 December 2026 in [PR #6](https://github.com/Manoj10041996/DELAYDESK/pull/6), merge commit `14081c3`. [CI on `main`](https://github.com/Manoj10041996/DELAYDESK/actions/runs/52099938830) passed: 770 tests, none skipped. The smoke test decided ten claims, unscored, for USD 0.056; see `docs/setup-notes.md`. The decisions haven't been scored yet; that is Epic 6. The three handbook gaps under "Known risk" stay open.

| Story | Done when | Completed: evidence |
|:--|:--|:--|
| A1–A4 approval matrix | Reads validated state; multilingual A4 tests pass; uncertain A4 pauses only once | `test_approval.py` |
| Officer clarification (`ask_officer`) | Uses the answer without repeated questions | `test_clarification.py` |
| Officer authorization | Approve, edit and reject tested; one revision, always re-reviewed, then held | `test_officer.py` |
| Decision and officer-log recording | Batch and console share one recorder; only the officer workflow sets review fields; holds stay operational | `test_recorder.py`, `test_run_batch.py`, `test_crash_safety.py` |
| Durable checkpointing and recovery | A paused claim survives a killed process, using a pause-and-wait mode | `test_recovery.py` |

**Mandatory for Epic 4: officer approval persistence.** Resolved on 27 December 2026, under "Decision and officer-log recording".

- **The defect:** in Epic 3, a crash after the officer approved kept the decision but lost the approval.
- **The fix:** `starter/recorder.py` saves the decision and its authorization as one file, in one step. `decisions.jsonl` is rebuilt from those files. `tests/test_crash_safety.py` kills the process at five points around the approval. The approval survives each one, with exactly one decision row. If the crash comes before the answer itself is saved, the officer is asked again.
- **For Epic 5:** payments and letters must call `is_authorized()` in `starter/decision.py` first. It says no when a record is missing, damaged, unsigned or outdated.

## Epic 5: Safe actions

**Status:** complete, approved and merged on 27 December 2026 in [PR #8](https://github.com/Manoj10041996/DELAYDESK/pull/8), merge commit `140aa2b`. [CI on `main`](https://github.com/Manoj10041996/DELAYDESK/actions/runs/52127369305) passed: 947 tests, none skipped, including the four symbolic-link tests that Windows skips. The smoke test carried out 9 of 10 recorded decisions, with no model calls and unscored: 11 payments, EUR 3,800, 7 letters, and nothing more on a second run. `CLM-26-10622` stays on hold, correctly; see `docs/setup-notes.md`.

| Story | Done when | Completed: evidence |
|:--|:--|:--|
| Idempotent payments | Key uses claim, booking passenger and type; shared care is paid once; amount mismatches are held | `test_payments.py` |
| Decision letters | Code-filled templates pass content tests; no invented recipients or duplicate letters | `test_letters.py` |
| Durable completion | Authorize, persist, pay, confirm, communicate, complete; rerun, resume, partial payment, crash and concurrency tests pass | `test_completion.py` |

**Limits that stay after Epic 5**

- **Idempotency counts inside one run folder only.** The same claim processed in two folders is paid in both. Never restart a partially executed live claim in a fresh folder without first reconciling its previous payments and letters. Continue it in its own folder instead.
- **Some holds need a person outside the system:** an officer's edit that doesn't say who gets what, and a letter that may have gone out just as the process stopped.
- **The German letters are not reviewed.** A German speaker should check the wording before a real claimant receives it.

## Epic 6: Report, score and demo

*Listed in execution order. Level 1 comes first. The deliverables are the seven in `docs/SUBMISSION.md`.*

| Story | Done when |
|:--|:--|
|Final batch run | `submission/restart.md` shows real terminal output: a claim pauses, the process is killed, a new process lists it and resumes it. All 60 public claims are processed into `runs/final/` with the mentor's command and an inbox outside the repository. `score_gold_public.json` shows Level 1 or higher |
|Write the report | `submission/REPORT.md` has its seven sections. `submission/ARCHITECTURE.md` has a diagram, the tool list, the officer gate rules and where state lives. The README has setup and one run command |
|Record the demo | The video, about five minutes, shows the four points in `docs/SUBMISSION.md`, including an edited payment and a restart. The README links it and states the level. No secrets or answer key are tracked; everything is pushed and the mentors can open it |

**Run rule.** The first full batch goes straight into `runs/final/`. If it reaches Level 1, it is the final run and there is no second one. If it stops early, the same command continues it. Only a result below Level 1 allows a fix. The fix must cite a general handbook rule and have a regression test. Then keep the failed run under another name and run one new batch.

## Provisional assumptions

The handbook doesn't settle these points. They are our working assumptions, not confirmed rules, and they don't block any story. Assumptions 5 to 11 were approved on 26 December 2026 as provisional interpretations, not as Handbook v5 requirements. Assumption 12 was added during Epic 4 and approved on 27 December 2026 as a provisional fail-safe.

| # | Open point | Assumption |
|:--|:--|:--|
| 1 | Which reason wins for `CLM-26-10526`: `SEPARATE_BOOKINGS` or `DELAY_UNDER_3H`? | Check the Corvia booking first. If it earns nothing, use `SEPARATE_BOOKINGS`, as Handbook section 4.2 describes. Neither reason pays compensation. |
| 2 | Does A4 apply to `NEED_INFO`? | A4 alone doesn't pause a `NEED_INFO`, but the flag stays for later decisions. A3 always pauses. |
| 3 | Who receives a letter when no address exists? | Record the decision and the missing recipient, and send no letter. Don't use the passenger's booking email for an agency. |
| 4 | When does the evidence window end for a cancelled flight? | Check evidence around the cancellation time. If it's unclear, ask the officer once. If still unproven, the defence fails, because Handbook section 6 puts the burden of proof on Corvia. |
| 5 | What if the delay is exactly 180 minutes and the officer adds nothing? | Section 4.1 says to ask an officer first. If the answer settles nothing, pay, because the same section makes compensation due at 180 minutes or more. |
| 6 | What if only some claimants match the booking? | `NEED_INFO` with `BOOKING_NOT_FOUND` for the whole claim, following section 2 step 3. |
| 7 | Which reason wins when a weather defence fails and a 50% reduction also applies? | The failed-defence reason, because step 9 comes before step 10. The amount is still reduced. |
| 8 | Does A2 apply to `NEED_INFO`? | Like A4, A2 alone doesn't pause a `NEED_INFO`, but the flag stays for later decisions. A3 always pauses. |
| 9 | Do social media, an ombudsman or a consumer body count for A4? | They count as uncertain A4: one officer review. |
| 10 | Who notices a conflict between the law and the handbook? | The agent may report one, with word-for-word quotes from both that code verifies. An officer decides once, as Handbook section 1 says. The agent never overrides a rule. |
| 11 | What if the officer's answer isn't a plain yes or no, or no rule covers it? | Save it word for word. Use an approved fallback if there is one; otherwise hold the claim. A "no" at exactly 180 minutes, for a mixed booking or for the account holder is held too, because no reason code fits. |
| 12 | What if a claim is in a language without an A4 word list? | Treat it as uncertain A4, so an officer reads it. There are lists for 20 languages. Only the six in the public claims were tried on real messages, and no native speaker has checked the lists. |

## Known risk

A claim still on hold in an unattended run counts as undecided. On the public set, even one fails Level 1.

**Open, for mentor clarification.** Three situations have no handbook rule and no approved fallback. No rule may be invented for them. The claim pauses and asks the officer once. It goes on only if the answer rests on a rule that exists; the usual A1 to A4 sign-off still applies. Any other answer keeps it on hold until a mentor clarifies the rule. None occurs in the public claims, but the hidden ones may contain them.

| Situation | What the officer can settle | What stays on hold |
|:--|:--|:--|
| A passenger checked in but didn't board, and the record gives no reason | Which row of Handbook section 4.4 applies | Any other reason |
| The passenger chose to change flights, so there is no original schedule to measure against | That they flew the original flight after all, if the boarding record says so. Section 4.1 then applies. | They flew the new flight |
| Care after a missed connection, when the two departure delays lead to different amounts | Nothing yet: no approved text says which delay counts, so no quotation can settle it. The officer's choice and reasons are saved word for word for the mentor. | Every answer, until a mentor's rule is built in |

The officer bot never settles these, so an unattended run holds them. A claim on hold isn't asked again in the same run folder. Once a mentor's rule is built in, process the claim in a new one, after checking that the old folder's `ledger.jsonl` and `outbox.jsonl` don't show it (see the limits under Epic 5).

## Deferred

Officer notes, time travel, PII middleware, MCP server, officer web page, streaming and tracing.
