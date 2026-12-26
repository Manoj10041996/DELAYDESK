# Three claims decided by hand

Status: outcomes accepted by the project owner on 26 December 2026. This covers the Epic 1 stories MK-1, MK-2 and "Cancellation by hand".

Every fact comes from the source systems under `data/`. A "§" points to a section of Claims Handbook v5. Tests may use these values.

## AI assistance and remaining learning

Claude Code, an AI assistant, queried the databases, did the calculations and drafted these decisions. The project owner reviewed the documented evidence and reasoning, and accepted the three outcomes.

The mentor's learning path asks the learner to decide three claims personally, opening the databases themselves. That hasn't been done yet. Still outstanding:

- [ ] Open the databases and reproduce the key facts for one plain delay, one weather claim and one cancellation, without using this document.
- [ ] Explain why the morning fog doesn't excuse the airline in `CLM-26-10622`.
- [ ] Explain why the delay in `CLM-26-10490` is 1,434 minutes when `get_flight` reports the replacement as 6 minutes early.
- [ ] Explain why `CLM-26-10490` needs an officer and `CLM-26-10622` doesn't.
- [ ] Explain why A3 doesn't apply to `CLM-26-10490`, although it was booked through a travel agent.

| Claim | Outcome | Reason | Compensation | Care | Officer |
|:--|:--|:--|--:|--:|:--|
| `CLM-26-10484` | `PAY` | `ELIGIBLE_DELAY` | EUR 250 | EUR 0 | No |
| `CLM-26-10622` | `PAY` | `NOT_EXTRAORDINARY_TECHNICAL` | EUR 250 | EUR 0 | No |
| `CLM-26-10490` | `CARE_ONLY` | `EXTRAORDINARY_WEATHER` | EUR 0 | EUR 185 | Yes, A2 |

## Checks all three claims pass

| §2 step | Check | `10484` | `10622` | `10490` |
|:--|:--|:--|:--|:--|
| 1 | Filed within 3 years | 5 days after the flight | 9 days | 4 days |
| 2 | Intermediary has a power of attorney | No intermediary | No intermediary | No intermediary |
| 3 | Booking exists and names match | `CAMNH3`, Julien Laurent | `XMZ2TJ`, Bence Novák | `BS8TJB`, Luca Greco |
| 4 | Not a staff ticket | `REVENUE` | `REVENUE` | `REVENUE` |
| 5 | Not already paid | No finance records | No finance records | No finance records |
| 6 | Operated by Corvia | `CVR` | `CVR` | `CVR` |
| 7 | Passenger travelled | Boarded | Boarded | Checked in; flight cancelled |
| 11 | IBAN passes mod-97 | Yes | Yes | Yes |

## MK-1: `CLM-26-10484`, plain delay

CVR 121, Vienna to Paris (CDG), 3 November 2026.

| Fact | Value | Source |
|:--|:--|:--|
| Scheduled arrival | 07:55Z | `flights.sched_arr_utc` |
| First door open | 11:20Z | `flights.first_door_open_utc` |
| Departure delay | 05:55Z to 09:17Z = 202 min | `off_block_utc` minus `sched_dep_utc` |
| Cause | Code 41; OCC: hydraulic leak, left main gear | `delay_codes`, `flights.remarks`, OCC log |
| Distance | 1,034.8 km | Haversine, R = 6371 km |

The door opened at 11:20Z, 205 minutes after the scheduled 07:55Z. Compensation starts at 180 minutes (§4.1), so it is due unless the cause was extraordinary under §6.

It wasn't. The station entered code 41, a technical fault, and the OCC agrees. Technical faults are never extraordinary (§6). For a flight of up to 1,500 km, one passenger gets EUR 250 (§5).

Care is owed too, because the departure delay of 202 minutes passes the 2-hour threshold (§7). The passenger claimed no expenses, so the amount is EUR 0.

The reason code is `ELIGIBLE_DELAY` (§6, §10). `NOT_EXTRAORDINARY_TECHNICAL` sounds right for a hydraulic leak, but it only applies when the station pointed to weather.

| Rule | Result | Why |
|:--|:--|:--|
| A1 | No | EUR 250 is under EUR 600 |
| A2 | No | Compensation is paid in full |
| A3 | No | `agency` is null |
| A4 | No | The message mentions no legal action, regulator or media |

## MK-2: `CLM-26-10622`, claimed weather

CVR 271, Vienna to Sofia, 24 November 2026.

| Fact | Value | Source |
|:--|:--|:--|
| Scheduled arrival | 14:55Z | `flights.sched_arr_utc` |
| First door open | 18:29Z | `flights.first_door_open_utc` |
| Departure delay | 13:10Z to 16:36Z = 206 min | `off_block_utc` minus `sched_dep_utc` |
| Station cause | Code 71, weather at departure, 205 min | `delay_codes` |
| OCC cause | "actual cause AOG, starter valve eng 2 ... Recode pending" | `flights.remarks`, OCC log |
| Distance | 804.5 km | Haversine, R = 6371 km |

The door opened at 18:29Z, 214 minutes after the scheduled 14:55Z, so compensation is due unless the weather defence in §6 holds.

To test it, look at the evidence from one hour before scheduled departure to one hour after off-block (§6). Here that is 12:10Z to 17:36Z. All five Vienna METARs in that window say `CAVOK`, which means good weather, and no W regulation covers Vienna or Sofia.

Vienna did have fog that day, with regulation `LOWW24K` in force, but the regulation ended at 06:50Z, well before the window opens. The archive has no reports for Sofia. That is a gap in coverage and doesn't prove the weather there was good. It doesn't change the result either, because the station blamed the weather in Vienna.

The station and the OCC disagree about the cause. The OCC is the authority (§6), so the cause is the starter valve and the weather defence fails. One passenger on a flight of up to 1,500 km gets EUR 250 (§5). Care is owed after 2 hours (§7), but no expenses were claimed.

The reason code is `NOT_EXTRAORDINARY_TECHNICAL`, because the station pointed to weather and the evidence shows otherwise (§6).

| Rule | Result | Why |
|:--|:--|:--|
| A1 | No | EUR 250 is under EUR 600 |
| A2 | No | The defence failed, so nothing is refused or reduced |
| A3 | No | `agency` is null |
| A4 | No | Doubting the pilot's explanation is not legal action |

## Cancellation: `CLM-26-10490`

CVR 181, Vienna to Rome (FCO), 1 December 2026. Rebooked on CVR 181 the next day.

| Fact | Value | Source |
|:--|:--|:--|
| Scheduled departure and arrival | 06:35Z, 08:15Z | `flights` |
| Cancelled | 04:05Z | `flights.cancel_decided_utc` |
| First cancellation notice | 04:30Z | `notifications.sent_utc` |
| Replacement door open | 2 December, 08:09Z | `reaccommodation`, then `flights` |
| Cause | Code 71; OCC log: Vienna fog | `delay_codes`, OCC log |

The first notice went out at 04:30Z for a 06:35Z departure. That is 125 minutes, far less than 7 days, so the strictest replacement limits apply (§4.3). The replacement had to arrive less than 2 hours after the original arrival time. It arrived 1,434 minutes after, so there is no exemption, and compensation would be due unless §6 applies.

This time the weather defence holds. Vienna METARs from 03:50Z to 06:50Z show `FG` and 100 m visibility. Regulation `LOWW01A`, reason W, covers 03:15Z to 10:15Z. The OCC and the station agree on the cause. Compensation is EUR 0, with reason code `EXTRAORDINARY_WEATHER`.

Care is still owed, because §7 grants it for every cancellation, even in fog. All three receipts are under their caps:

| Receipt | Paid | Cap | Reimbursed |
|:--|--:|--:|--:|
| Hotel, one room, one night | 128.00 | 160 | 128.00 |
| Lunch menu, no alcohol | 22.00 | 25 | 22.00 |
| Taxi to the hotel, one ride | 35.00 | 50 | 35.00 |
| **Total** | | | **EUR 185.00** |

| Rule | Result | Why |
|:--|:--|:--|
| A1 | No | EUR 185 is under EUR 600 |
| A2 | Yes | Compensation is refused because of extraordinary circumstances |
| A3 | No | `agency` is null. The passenger booked through a travel agent but filed the claim personally |
| A4 | No | The message mentions no legal action, regulator or media |

One point is provisional. A cancelled flight has no off-block time, so the handbook doesn't say when its evidence window ends (provisional assumption 4 in `BACKLOG.md`). That doesn't affect this claim, because the fog evidence covers both the cancellation and the scheduled departure.

## Lookups made, and the tools they become (MK-3)

| Lookup | Tool | Found by |
|:--|:--|:--|
| Claim form and message | `get_claim` | All |
| Receipts | `read_attachment` | `10490` |
| Booking, names, ticket, boarding, rebooking, notices | `find_booking` | All |
| Flight times, delay codes, OCC remarks | `get_flight` | All |
| Delay against the original schedule | `calculate_delay_minutes` | `10490`: `get_flight` on the replacement reports −6 min, not 1,434 |
| Past payments | `check_payment_history` | All |
| Air traffic regulations | `check_atfm` | `10622`, `10490` |
| Weather reports, with missing coverage shown | `get_metar` | `10622`, `10490` |
| OCC duty log | `search_occ_log` | All |
| Handbook sections | `search_policy` | All |
| Distance | `great_circle_km` | All |
| Compensation band | `calculate_compensation_band` | `10484`, `10622` |
| Care caps | `calculate_care_cap` | `10490` |
| IBAN check | `validate_payout_details` | All |
| Claimant authority | `validate_claimant_authorization` | All |
| Cause, compensation and care rules | `evaluate_disruption_cause`, `evaluate_compensation_eligibility`, `evaluate_care_eligibility` | All |
| Sign-off and recording | `submit_decision` | All |

None of these claims needed `get_inbound_flight`, `fx_rate` or `ask_officer`, but the handbook does. Late inbound aircraft are covered in §6, foreign receipts in §7, and delays of exactly 180 minutes in §4.1.

### Changes made to `architecture/ToolInventory.drawio.html`

`commit_decision` is now `submit_decision`, and eleven overlapping tools take the starter's names. Five descriptions changed to say what these claims showed: original-schedule delay, own-schedule delay, en-route centres, missing weather coverage and payment status.

The old text also let a revised decision skip the officer after a rejection. As `BACKLOG.md` requires, a rejected decision now gets one revision, always goes back to the officer, and is then held.

`find_booking` stays one tool, so the starter's suggested `get_boarding` isn't needed. Two other tools keep their names. `validate_payout_details` does more than the starter's `validate_iban`, and `get_inbound_flight` differs from its `get_delay_causes`.

The corrected file is the source of the current architecture, which `architecture/index.html` displays. The page also links the historical versions.
