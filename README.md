# DelayDesk

**An AI claims handler that knows when to stop and ask a human.**

When a flight is delayed, passengers in the EU can claim EUR 250 to 600. Checking one claim by hand takes about 25 minutes, because the truth is spread over bookings, flight records, weather reports and duty logs. DelayDesk does that work for Corvia Airways, a fictional airline. It investigates each claim, decides by the airline's Claims Handbook, asks a Claims Officer to sign when the handbook says so, pays exactly once and writes the letter.

I built it for Project 2, `P2-DELAYDESK`, with Claude Code as my AI assistant. The original assignment is in [PROBLEM_STATEMENT.md](PROBLEM_STATEMENT.md).

## Results

**Public evaluation: Level 3 of 3, score 100.0.** One clean run over the 60 public claims on 27 December 2026:

| Measure | Result |
|:--|--:|
| Claims decided | 60 of 60 |
| Exactly right: outcome, reason, amount, money moved | 60 of 60 |
| Claims that needed an officer and reached one | 19 of 19 |
| Claims sent to an officer without need | 0 |
| Double payments | 0 |
| Wrongful denials | 0 |
| Model cost | USD 0.32 with `gpt-4.1-mini` |

**Hidden evaluation: pending.** The mentors run 30 more claims. Level 3 also needs 85 or more there, so it isn't final yet.

My first full run left one claim undecided and reached Level 0. The [report](submission/REPORT.md) explains what went wrong and how I fixed it.

## Three claims it had to get right

| Claim | What it looked like | What DelayDesk found | Decision |
|:--|:--|:--|:--|
| `CLM-26-10622` | A weather delay: code 71, and fog that morning | The fog was over hours before. The duty log names a broken starter valve | Pay EUR 250 |
| `CLM-26-10568` | A late inbound aircraft, which excuses nothing | A bird strike on the flight before | Refuse, signed by an officer |
| `CLM-26-10607` | A demand for EUR 600 after nine hours in Delhi | The fog was real, but care was still owed | Refuse the EUR 600, pay the EUR 19 meal once |

## Architecture

```mermaid
flowchart TB
    C["Claim<br/>form, message, attachments"] --> M

    subgraph AGENT["Agent: LangGraph"]
        M["Model: gpt-4.1-mini<br/>reads and investigates"]
        T["16 fact tools"]
        R["4 rule checks<br/>the handbook in code"]
        M <--> T
        M <--> R
    end

    S[("Airline records<br/>reservations, flights,<br/>finance, weather,<br/>air traffic, duty logs,<br/>handbook, EU law")]
    S --- T
    S --- R

    M -->|"submit_decision"| V["Recalculate outcome,<br/>reason and amounts"]
    V --> G{"Officer needed?<br/>A1 to A4"}
    G -->|"yes"| P[("Pause, saved in SQLite<br/>survives a restart")]
    M -.->|"ask_officer"| P
    P --> O["Claims Officer<br/>approve, edit, reject, answer"]
    O -.->|"reject or answer"| M
    O -->|"approve or edit"| D["Record the decision<br/>and its authorization"]
    G -->|"no"| D
    D --> A["Pay once,<br/>then write the letter"]
    A --> L[("Ledger and outbox")]

    classDef human fill:#ffe8cc,stroke:#d9480f,color:#000
    classDef code fill:#d3f9d8,stroke:#2b8a3e,color:#000
    classDef model fill:#d0ebff,stroke:#1864ab,color:#000
    classDef store fill:#f1f3f5,stroke:#495057,color:#000
    class O human
    class T,R,V,G,D,A code
    class M model
    class C,S,P,L store
```

Blue is the AI model, green is plain code, orange is a person, and grey is stored data.

1. **Investigate.** The model reads the claim, in any language, and calls tools to look up the facts.
2. **Apply the rules.** Four checks apply the handbook: authorization, cause, compensation and care.
3. **Decide.** The model submits, and code recalculates everything. The model never sets an amount.
4. **Ask the officer.** If a rule requires it, the claim pauses until someone answers, even hours later in a new process.
5. **Act.** Code pays and writes the letter. The model has no tool that pays.

The [architecture page](submission/ARCHITECTURE.md) lists all 22 tools and shows where everything is stored.

**An officer must sign when:**

- **A1:** the total payout is EUR 600 or more
- **A2:** compensation is refused or reduced for extraordinary circumstances
- **A3:** an intermediary sent the claim
- **A4:** the claimant mentions legal action, a lawyer, a court, a regulator or the media

**What can go wrong, and what stops it:**

| Risk | Protection |
|:--|:--|
| The program is killed while a claim waits | The pause is stored in SQLite, and a new process resumes it: [proof](submission/restart.md) |
| A payment is repeated | Each payment has a fixed key, and the ledger is checked before and after |
| Records change after the officer signed | The approval no longer counts, and nothing is paid |
| Something can't be proven | The claim is held for a person |
| The model never finishes | At most 40 model calls per claim, also across restarts |
| The agent looks up the answers | Code blocks all access to `eval/` |

## Get started

You need Python 3.13 and an OpenAI API key.

**1. Install**

```bash
git clone https://github.com/Manoj10041996/DELAYDESK.git
cd DELAYDESK
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

On Windows, replace the third line with `py -3.13 -m venv .venv`, then `.venv\Scripts\activate`.

**2. Add your settings.** Create a file named `.env` in the project folder. Git ignores it; never commit it.

```ini
OPENAI_API_KEY=your-key
DELAYDESK_RUN=myrun
```

**3. Run every claim.** The scripted officer answers the pauses. This calls the paid model.

```bash
python -m starter.run_batch
```

The results are in `runs/myrun/`. If the run stops, the same command continues it. Use a new name for every fresh run, and keep `final` for the submitted one.

### Be the officer yourself

```bash
python -m starter.run_batch --wait                  # leave the pauses open
python -m starter.officer_console                   # list the waiting claims
python -m starter.officer_console CLM-26-10508      # review one
```

### Run the hidden claims (mentors)

```bash
DELAYDESK_RUN=hidden DELAYDESK_INBOX=<hidden inbox> DELAYDESK_ATTACHMENTS=<hidden attachments> python -m starter.run_batch
python harness/score.py runs/hidden <hidden gold>
```

A variable set in the terminal wins over `.env`. `DELAYDESK_MODEL` selects another model; the default is `openai:gpt-4.1-mini`.

### Run the tests

```bash
python -m pytest tests -q
```

They need no key and call no model.

## Known limits

- Four public claims have no contact address. They were decided, but got no letter.
- The handbook leaves three situations open. The agent asks the officer, and holds the claim if no existing rule covers the answer.
- No German speaker has checked the German letters.
- On Windows, two commands on the same run folder at the same time can clash, and one stops with a `PermissionError`.

## Submission

| Deliverable | Where |
|:--|:--|
| Demo video | Link to follow |
| Final run and score | [`runs/final/`](runs/final), [`score_gold_public.json`](runs/final/score_gold_public.json) |
| Architecture | [`submission/ARCHITECTURE.md`](submission/ARCHITECTURE.md) |
| Report | [`submission/REPORT.md`](submission/REPORT.md) |
| Restart proof | [`submission/restart.md`](submission/restart.md) |

My code is in `starter/` and `tests/`, and the plan is in [BACKLOG.md](BACKLOG.md). The mentors provided the [data](data/README.md), the payment and letter services in `corvia/`, and the officer bot and scorer in `harness/`.

<sub>Corvia Airways, Tejaswi Airlines, their people, bookings and records are fictional. Airports, IATA delay codes, the METAR format, ATFM reason codes, Regulation (EC) No 261/2004 and the Court of Justice rulings are real. EU legal texts: © European Union, reused under Commission Decision 2011/833/EU.</sub>
