# DelayDesk

DelayDesk is an AI agent that settles flight-delay claims for Corvia Airways, a fictional airline, under EU Regulation 261/2004. It gathers the facts, decides by the airline's Claims Handbook, and stops for a human Claims Officer when the handbook requires one. Then it pays, once, and writes the letter.

This is my submission for Project 2, `P2-DELAYDESK`. The assignment is in [PROBLEM_STATEMENT.md](PROBLEM_STATEMENT.md).

## Result

| Evaluation | Status | Result |
|:--|:--|:--|
| 60 public claims | Done, 27 December 2026 | **Level 3 of 3**, score 100.0 |
| 30 hidden claims | **Pending**, run by the mentors | Not known yet. Level 3 also needs 85 or more here |

In the public run, all 60 claims were decided exactly right: outcome, reason, amount and money moved. All 19 claims that needed an officer reached one, and nobody was paid twice. The run used `gpt-4.1-mini`, took about 12 minutes and cost USD 0.32.

An earlier full run left one claim undecided and reached Level 0. The [report](submission/REPORT.md) explains the fix and what is still weak.

## Submission

| Deliverable | Where |
|:--|:--|
| Setup and the one run command | [Set up](#set-up) and [Run](#run) |
| Final run | [`runs/final/`](runs/final) |
| Score | [`score_gold_public.json`](runs/final/score_gold_public.json) |
| Architecture | [`submission/ARCHITECTURE.md`](submission/ARCHITECTURE.md) |
| Report | [`submission/REPORT.md`](submission/REPORT.md) |
| Restart proof | [`submission/restart.md`](submission/restart.md) |
| Demo video | Link to follow |

## How it works

The model reads and runs the process, code decides, and an officer signs.

```mermaid
flowchart LR
    C["Claim and<br/>attachments"] --> A["Agent<br/>gpt-4.1-mini"]
    A <--> T["20 tools<br/>facts and rule checks"]
    A -->|"submit_decision"| V["Code recalculates<br/>the decision"]
    V --> G{"Officer needed?<br/>A1 to A4"}
    G -->|"no"| P["Pay once,<br/>send the letter"]
    G -->|"yes"| O["Claims Officer<br/>approve, edit, reject"]
    O --> P
```

1. **Facts.** The agent reads the claim and its attachments, in any language. 16 tools look up bookings, flights, weather, air traffic restrictions, duty logs and past payments.
2. **Rules.** Four rule checks apply the handbook in code: authorization, cause, compensation and care.
3. **Decision.** The agent calls `submit_decision`. Code recalculates the outcome, reason and amounts, and never uses the model's own figures.
4. **Officer.** The claim pauses in these cases:

   | Rule | Pauses when |
   |:--|:--|
   | A1 | The total payout is EUR 600 or more |
   | A2 | Compensation is refused or reduced for extraordinary circumstances |
   | A3 | An intermediary sent the claim |
   | A4 | The claimant mentions legal action, a lawyer, a court, a regulator or the media |

   The agent can also ask the officer a question with `ask_officer` when the records leave something open.
5. **Action.** Code pays and writes the letter. The model has no payment tool.

**What keeps it safe**

- **Restarts:** a paused claim is saved in SQLite. A new process can resume it hours later.
- **No double payment:** every payment has a fixed key, and the ledger is checked before and after it.
- **Doubt means hold:** if something can't be proven, the claim is held for a person.
- **Runaway limit:** a claim gets at most 40 model calls, also across restarts.
- **Answer key:** code blocks the agent from opening `eval/`.

## Set up

You need Python 3.13 and an OpenAI API key.

```bash
git clone https://github.com/Manoj10041996/DELAYDESK.git
cd DELAYDESK
python3 -m venv .venv && source .venv/bin/activate     # Windows: py -3.13 -m venv .venv, then .venv\Scripts\activate
pip install -r requirements.txt
```

Create a file named `.env` in the project root. Git ignores it; never commit it.

```ini
OPENAI_API_KEY=your-key
DELAYDESK_RUN=myrun
```

A variable set in the terminal wins over the file.

| Variable | Meaning | Default |
|:--|:--|:--|
| `OPENAI_API_KEY` | Your key | Required |
| `DELAYDESK_RUN` | The folder under `runs/` for everything a run writes | `dev` |
| `DELAYDESK_MODEL` | The model | `openai:gpt-4.1-mini` |
| `DELAYDESK_INBOX` | The folder with the claims | `data/claims/inbox` |
| `DELAYDESK_ATTACHMENTS` | The folder with their attachments | `data/claims/attachments` |

## Run

**All claims.** This decides every claim, lets the scripted officer answer the pauses, pays and sends the letters. It calls the paid model.

```bash
python -m starter.run_batch
```

The command first prints the run folder it uses. If it stops, the same command continues the run. Use a new run name for every fresh run, and keep `final` for the submitted one.

**Be the officer yourself.** Leave the pauses open, list them, then review one:

```bash
python -m starter.run_batch --wait
python -m starter.officer_console
python -m starter.officer_console CLM-26-10508
```

**Hidden claims, for the mentors:**

```bash
DELAYDESK_RUN=hidden DELAYDESK_INBOX=<hidden inbox> DELAYDESK_ATTACHMENTS=<hidden attachments> python -m starter.run_batch
python harness/score.py runs/hidden <hidden gold>
```

**Tests.** They need no key and call no model:

```bash
python -m pytest tests -q
```

## Known limits

- On Windows, don't run two commands on the same run folder at once. One can stop with a `PermissionError`.
- Four public claims have no contact address, so they got a decision but no letter.
- No German speaker has checked the German letters.
- Three situations are not settled by the handbook. The agent asks the officer, and holds the claim if no existing rule covers the answer.

## Project structure

| Folder | Contents |
|:--|:--|
| `starter/` | The agent, tools, rules, officer gate, payments and letters |
| `tests/` | The tests |
| `submission/` | Architecture, report and restart proof |
| `runs/final/` | The submitted run |
| `architecture/` | Detailed diagrams. Download the repository and open `index.html` |
| `BACKLOG.md` | The approved stories, assumptions and evidence |
| `data/` | The airline's records, handbook and regulation, [described here](data/README.md) |
| `corvia/`, `harness/` | From the mentors: payment and letter services, officer bot and scorer |

The project was built with Claude Code, an AI assistant.

<sub>Corvia Airways, Tejaswi Airlines, their people, bookings and records are fictional. Airports, IATA delay codes, the METAR format, ATFM reason codes, Regulation (EC) No 261/2004 and the Court of Justice rulings are real. EU legal texts: © European Union, reused under Commission Decision 2011/833/EU.</sub>
