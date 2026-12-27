# DelayDesk architecture

**One idea:** the model reads and runs the process, code decides, and a Claims Officer signs when Handbook section 8 says so.

```mermaid
flowchart LR
    C["Claim and attachments"] --> A["Agent<br/>gpt-4.1-mini, 22 tools"]
    A <--> F["16 facts tools<br/>reservations, flights, finance,<br/>ATFM, METAR, OCC log, handbook"]
    A <--> R["4 rule checks<br/>handbook sections 2 to 7"]
    A -->|"submit_decision"| V["Code recalculates<br/>outcome, reason, amounts"]
    V --> G{"A1 to A4?"}
    G -->|"no"| D["Decision recorded"]
    G -->|"yes: pause"| O["Claims Officer<br/>approve, edit, reject"]
    O --> D
    D --> P["Authorize, pay, confirm,<br/>write, complete"]
    P --> L["ledger.jsonl<br/>outbox.jsonl"]
```

The detailed diagrams are in [`architecture/index.html`](../architecture/index.html). Download the repository and open the file in a browser; GitHub doesn't display it.

## Who does what

| Part | Job | File |
|:--|:--|:--|
| Agent | Reads messages in any language, looks up facts, runs the rule checks, submits | `starter/agent.py` |
| Rules | Eligibility, cause, amounts and care, in the handbook's order | `starter/rules.py`, `starter/cause.py`, `starter/finance.py` |
| Validation | Recalculates the whole decision at submission. The model's own figures are never used | `starter/decision.py` |
| Officer gate | Evaluates A1 to A4 and pauses | `starter/approval.py` |
| Records | Saves a decision together with its authorization, in one step | `starter/recorder.py` |
| Actions | Pays and writes letters. Internal code: the model has no payment tool | `starter/actions.py`, `starter/letters.py` |

## Tools

**Facts**

| Tool | What it does |
|:--|:--|
| `get_claim` | Loads the form, the message and the attachment names |
| `read_attachment` | Reads one receipt, power of attorney or boarding pass |
| `find_booking` | Returns the booking, passengers, boarding, rebookings and notices |
| `get_flight` | Returns times, delay codes and status of one flight |
| `get_inbound_flight` | Follows the same aircraft back, at most three sectors |
| `calculate_delay_minutes` | Measures the arrival delay, door open against the original schedule |
| `great_circle_km` | Measures the distance for the compensation band |
| `check_atfm` | Finds air traffic regulations in the evidence window |
| `get_metar` | Finds weather reports in the evidence window |
| `search_occ_log` | Finds what operations control wrote about the flight |
| `check_payment_history` | Finds earlier payments on the booking |
| `fx_rate` | Converts to EUR at the rate for the month of the flight |
| `calculate_compensation_band` | Gives the amount per passenger, if compensation is owed |
| `calculate_care_cap` | Applies the caps to meals, hotel and transport |
| `validate_payout_details` | Checks the IBAN, or the BIC and account number |
| `search_policy` | Searches the handbook, the regulation and the court cases |

**Rule checks**

| Tool | What it does |
|:--|:--|
| `validate_claimant_authorization` | Checks the power of attorney and matches the names |
| `evaluate_disruption_cause` | Finds the cause and says whether it excuses Corvia |
| `evaluate_compensation_eligibility` | Decides whether compensation is owed, and how much |
| `evaluate_care_eligibility` | Decides which expenses are reimbursed |

**Officer and decision**

| Tool | What it does |
|:--|:--|
| `ask_officer` | Pauses with the one question the rules left open |
| `submit_decision` | Proposes the decision. The gate stands in front of it |

## The officer gate

| Rule | Pauses when |
|:--|:--|
| A1 | The total payout is EUR 600 or more |
| A2 | Compensation is refused or reduced for extraordinary circumstances |
| A3 | An intermediary sent the claim |
| A4 | The claimant mentions legal action, a lawyer, a court, a regulator or the media |

- Code evaluates the matrix. The model can add a reason to pause by quoting the claimant word for word, but it can't remove one. If the matrix can't be evaluated, an officer decides.
- An approval counts for exactly one version of the decision. If the records or rules change, it no longer authorizes a payment.
- An edit must pass the same checks as a decision. A rejection allows one revision, which the officer always sees. After a second rejection the claim is held.
- A2 and A4 alone don't pause a `NEED_INFO`. That is our assumption (2 and 8 in `BACKLOG.md`), not a handbook rule.

## Where state lives

Everything for one run is in `runs/<DELAYDESK_RUN>/`:

| File | Holds |
|:--|:--|
| `checkpoints.sqlite` | Every claim's conversation and pauses, one thread per claim. This is what survives a restart |
| `decided/<claim>.json` | The decision and its authorization |
| `actions/<claim>.json` | What must be paid and sent, and how far it got |
| `held/<claim>.json` | Why a person has to take over |
| `ledger.jsonl`, `outbox.jsonl` | What really was paid and sent, written by the services |
| `decisions.jsonl`, `officer_log.jsonl` | What the scorer reads |

**Paid once.** Each payment has a key built from claim, booking passenger and type, and the ledger is read before and after it. A letter has no key, so one that may have gone out is never sent again; the claim is held. One lock covers all processes that share the folder. Run folders don't know about each other: see [the setup notes](../docs/setup-notes.md).

**Limits.** A claim gets at most 40 model calls, counted across pauses and restarts. If the model stops without a decision, code reminds it at most twice; after that the claim is held as unresolved. Any access to `eval/` is blocked in code.
