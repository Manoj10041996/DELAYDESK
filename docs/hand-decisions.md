# Three claims decided by hand

**Status:** proposed, awaiting review. Epic 1 stories MK-1, MK-2 and "Cancellation by hand".

Every fact comes from the source systems under `data/`. "§" means a section of Claims Handbook v5. Tests may use these values once the review is complete.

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

1. **Event (§4.1):** 11:20 − 07:55 = **205 min** at the door. That is at least 180, so compensation is due unless §6 applies.
2. **Cause (§6):** code 41 is technical, which is never extraordinary. The OCC agrees with the station.
3. **Amount (§5):** up to 1,500 km pays **EUR 250** for one passenger.
4. **Care (§7):** the 202-minute departure delay passes the 2-hour threshold, so care is owed. No expenses were claimed, so it is EUR 0.
5. **Reason (§6, §10):** `ELIGIBLE_DELAY`. `NOT_EXTRAORDINARY_TECHNICAL` applies only when the station pointed to weather.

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

1. **Event (§4.1):** 18:29 − 14:55 = **214 min** at the door. Compensation is due unless §6 applies.
2. **Evidence window (§6):** one hour before scheduled departure to one hour after off-block, so 12:10Z to 17:36Z.
3. **Weather evidence:**
   - All five Vienna METARs in the window say `CAVOK`, which means good weather.
   - No W regulation covers Vienna or Sofia in the window.
   - Vienna did have fog and regulation `LOWW24K` that day, but it ended at 06:50Z. It is outside the window.
   - The archive has no Sofia reports. That is missing coverage, not proof of good weather. It doesn't change the result, because the station blamed Vienna's weather.
4. **Records disagree (§6):** the OCC is the authority on cause, so the starter valve wins and the weather defence fails.
5. **Amount (§5):** up to 1,500 km pays **EUR 250** for one passenger.
6. **Care (§7):** owed after 2 hours, but no expenses were claimed.
7. **Reason (§6):** `NOT_EXTRAORDINARY_TECHNICAL`, because the station pointed to weather and the evidence shows otherwise.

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

1. **Notice (§4.3):** 04:30Z to 06:35Z = **125 min**, which is under 7 days.
2. **Replacement limits (§4.3):** it must arrive less than 2 hours after the original arrival. It arrived **1,434 min** after, so there is no exemption. Compensation would be due unless §6 applies.
3. **Weather evidence (§6):**
   - Vienna METARs from 03:50Z to 06:50Z show `FG` and 100 m visibility.
   - Regulation `LOWW01A`, reason W, covers 03:15Z to 10:15Z.
   - The OCC and the station agree. The weather defence holds.
4. **Compensation:** EUR 0, `EXTRAORDINARY_WEATHER`.
5. **Care (§7):** owed for every cancellation, even in fog.

| Receipt | Paid | Cap | Reimbursed |
|:--|--:|--:|--:|
| Hotel, one room, one night | 128.00 | 160 | 128.00 |
| Lunch menu, no alcohol | 22.00 | 25 | 22.00 |
| Taxi to the hotel, one ride | 35.00 | 50 | 35.00 |
| **Total** | | | **EUR 185.00** |

| Rule | Result | Why |
|:--|:--|:--|
| A1 | No | EUR 185 is under EUR 600 |
| **A2** | **Yes** | Compensation is refused because of extraordinary circumstances |
| A3 | No | `agency` is null. The passenger *booked* through a travel agent, but filed the claim personally |
| A4 | No | The message mentions no legal action, regulator or media |

**Provisional point:** a cancelled flight has no off-block time, so the handbook doesn't say when the evidence window ends (mentor question 4). This claim isn't affected, because the fog evidence covers both the cancellation and the scheduled departure.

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

These claims didn't need `get_inbound_flight`, `fx_rate` or `ask_officer`. The handbook requires them: §6 for late inbound aircraft, §7 for foreign receipts and §4.1 for a delay of exactly 180 minutes.

### Changes made to `architecture/ToolInventory.drawio.html`

- `commit_decision` is now `submit_decision`, and eleven overlapping tools take the starter's names.
- Five descriptions now state what the claims showed: original-schedule delay, own-schedule delay, en-route centres, missing weather coverage and payment status.
- A rejected decision gets one revision, is always reviewed again, and is then held, as `BACKLOG.md` requires. The old text allowed a revised decision to skip the officer.

`find_booking` stays one tool, so the starter's suggested `get_boarding` isn't needed. `validate_payout_details` and `get_inbound_flight` keep their names because they do more than the starter's `validate_iban` and differ from its `get_delay_causes`.

The unchanged original is `architecture/tools.html`. `index.html` and the Viewer are also unchanged, so `index.html` still uses the old names. `BACKLOG.md` overrides it.
