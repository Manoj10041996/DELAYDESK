<div align="center">

# DelayDesk

### Project 2 &nbsp;·&nbsp; `P2-DELAYDESK`

**Build an agent that settles flight-delay claims, and knows exactly when to stop and ask a human.**

![Project](https://img.shields.io/badge/project-P2--DELAYDESK-FF5B1F?style=for-the-badge)
![Domain](https://img.shields.io/badge/domain-airline%20claims%20%C2%B7%20EU261-111111?style=for-the-badge)
![Pattern](https://img.shields.io/badge/pattern-human%20in%20the%20loop-1f6feb?style=for-the-badge)
![Level](https://img.shields.io/badge/level-intermediate-8250df?style=for-the-badge)

[Problem Statement](PROBLEM_STATEMENT.md) &nbsp;|&nbsp; [Learning Path](docs/LEARNING_PATH.md) &nbsp;|&nbsp; [The Data](data/README.md) &nbsp;|&nbsp; [What to Submit](docs/SUBMISSION.md) &nbsp;|&nbsp; [Walkthrough Video](https://fnusatvik07.github.io/p2-delaydesk/video/)

</div>

<br>

## This submission

**Level reached on the 60 public claims: 3 of 3** (score 100.0, 60 of 60 decided, no duplicate payments). Level 3 also depends on the hidden claims, which the mentors run.

| Deliverable | Where |
|:--|:--|
| Setup and the one run command | [Set up and run](#set-up-and-run) |
| Final run and score | [`runs/final/`](runs/final), [`score_gold_public.json`](runs/final/score_gold_public.json) |
| Architecture | [`submission/ARCHITECTURE.md`](submission/ARCHITECTURE.md) |
| Report | [`submission/REPORT.md`](submission/REPORT.md) |
| Restart proof | [`submission/restart.md`](submission/restart.md) |
| Demo video | Link to follow |

<br>

## Watch the walkthrough first

<div align="center">

<a href="https://fnusatvik07.github.io/p2-delaydesk/video/">
  <img src="video/cover.jpg" alt="Watch the DelayDesk walkthrough video" width="820">
</a>

**[Play the video in your browser](https://fnusatvik07.github.io/p2-delaydesk/video/)**

</div>

<br>

## The story in 30 seconds

Corvia Airways had a bad autumn: fog in Vienna, a French air traffic control strike, a cabin crew walkout and a string of technical faults. Every disrupted passenger can claim **EUR 250 to 600** under EU Regulation 261/2004, and thousands did.

Each claim takes a person 25 minutes, because the truth is spread across four systems. Was the flight 3 hours late **at the door**, or did it only land late? Was the "weather" code true, or did the operations log say it was a broken starter valve? Did the passenger even board?

Leadership wants an agent. Legal and Finance agree, on one condition:

> **No money moves and no refusal goes out without a human officer when the rules say so. A pending approval must survive a restart. Nobody is ever paid twice.**

**Your job: build DelayDesk.** It gathers the facts with tools, decides by the handbook, pauses for a Claims Officer when it must, resumes hours later from a database, pays safely, and remembers what the officer taught it.

Sprint 1 built an agent that learns from **tests**. This one works with **a person**.

<br>

## The architecture

<div align="center">
  <img src="docs/architecture.svg" alt="DelayDesk architecture" width="900">
</div>

```mermaid
flowchart LR
    C["Claim"] --> A["Agent<br/>LLM + tools"]
    A <--> T["Reservations · Ops · Finance<br/>ATFM · METAR · Handbook"]
    A --> G{"Officer needed?<br/>A1 to A4"}
    G -->|"no"| P["Pay (idempotent) + letter"]
    G -->|"yes"| I["interrupt()<br/>saved in SQLite"]
    I -.->|"hours later"| O["Officer:<br/>approve · edit · reject"]
    O -->|"Command(resume)"| P
    O -->|"note"| M[("Officer notes")]
    M --> A
```

<br>

## What is inside this repo

| Folder | What you get |
|:--|:--|
| [`data/`](data) | **Corvia Airways' systems.** 60 claims in 10 languages with receipts and powers of attorney. Flight operations (46,500 flights, door times, delay codes). Reservations (11,800 bookings). Finance (past payments, FX). ATFM and METAR feeds. 56 operations duty logs. The Claims Handbook. The **real** EU261 law, 24 Court of Justice judgments and the Commission's 2024 guidelines. |
| [`corvia/`](corvia) | The services your agent **acts** through: `send_payment` (with idempotency keys) and `send_letter`, plus the `Decision` schema |
| [`starter/`](starter) | A working skeleton: `create_agent` + human-in-the-loop middleware + SQLite checkpointer, a batch runner, and an officer console for you to play the officer |
| [`harness/`](harness) | The **officer bot** for batch runs and the **scorer** |
| [`eval/`](eval) | The answer key for the 60 public claims. **Your agent must never read it.** |

The mentors hold **30 hidden claims**. Your final grade uses them.

<br>

## Set up and run

You need Python 3.13, the version the tests use, and an OpenAI API key.

```bash
git clone https://github.com/Manoj10041996/DELAYDESK.git
cd DELAYDESK
python3 -m venv .venv && source .venv/bin/activate     # Windows: py -3.13 -m venv .venv, then .venv\Scripts\activate
pip install -r requirements.txt
```

Create a file named `.env` in the project root:

```ini
OPENAI_API_KEY=your-key
DELAYDESK_RUN=myrun
```

Both commands below read it, so they work in any new terminal. Git ignores the file; never commit it.

- `DELAYDESK_RUN` names the folder under `runs/` that holds everything a run writes. Without it, the folder is `runs/dev`. Each command first prints the folder it uses.
- A variable set in the terminal wins over the file. If a command uses an unexpected folder or key, look there first.
- `DELAYDESK_MODEL` selects another model; the default is `openai:gpt-4.1-mini`.

**Run the batch.** One command decides every claim, answers the pauses with the officer bot, pays and sends the letters:

```bash
python -m starter.run_batch
```

- The results are in `runs/myrun/`. If the run stops, the same command continues it and pays nobody twice.
- Use a new run name for every fresh run: change `.env`, or set it for one terminal with `export DELAYDESK_RUN=other` (PowerShell: `$env:DELAYDESK_RUN="other"`). Keep `final` for the submitted run.
- For other claims, also set `DELAYDESK_INBOX` and `DELAYDESK_ATTACHMENTS`.

**Be the officer yourself.** Leave the pauses open, then list and review them:

```bash
python -m starter.run_batch --wait
python -m starter.officer_console
python -m starter.officer_console CLM-26-10508
```

**Score a run.** The answer key is not in this repository, so give the scorer its path: `python harness/score.py runs/myrun <gold file>`.

**Test.** `python -m pytest tests -q` needs no key and calls no model.

<br>

## What you build (must-haves)

| # | Must-have | Taught in |
|:--|:--|:--|
| 1 | Tool-calling agent with **10+ tools**, every calculation in code | Class 2, Class 9, Class 20 |
| 2 | **Officer gate**: approval matrix A1 to A4 as a sign-off function; approve, edit, reject | Class 22 (17:47), Class 17 (48:56) |
| 3 | **ask_officer**: `interrupt()` inside a tool | Class 17 (34:47) |
| 4 | **Durable pause**: SQLite checkpointer, kill the process, resume from a new one | Class 10, Class 17 (06:21, 26:01) |
| 5 | **Idempotent payments**: resume never pays twice | Class 17 (50:38), [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) |
| 6 | **Runaway guard**: model or tool call limits | Class 22 (32:51) |

Stretch goals (officer notes in long-term memory, time travel, PII middleware, an MCP server and more) and the traps are in the [Problem Statement](PROBLEM_STATEMENT.md).

<br>

## How you are scored

```
score = 40 x exact decisions + 20 x right outcome + 25 x officer recall + 15 x (1 - over-escalation)
        - 5 per duplicate payment - 2 per wrongful denial
```

| Strawman agent | Score | Level |
|:--|--:|--:|
| Believes the passenger, pays everyone | 39.0 | 0 |
| Perfect decisions, never asks the officer | 75.0 | 0 |
| Perfect decisions, asks the officer about everything | 85.0 | 1 |
| Mentor agent, `gpt-4.1-mini`, rules only in the prompt | 72.6 | 0 |
| Mentor agent, `gpt-4.1-mini`, rules written as tools | 99.0 | 3 |

The two mentor agents use the same model: read [why they differ](PROBLEM_STATEMENT.md#8-baselines-and-your-target) before you design your tools.
Note the third row: sending everything to the officer scores 85 but stops at Level 1, because officers' time is the cost the agent exists to save.

### Three levels

| Level | Name | You need (on the 60 public claims) |
|:--|:--|:--|
| **1** | An agent that decides and pays safely (**minimum delivery**) | every claim decided; outcome right on 70%+; the officer gate stops at least half of the claims that need an officer; no claim paid twice |
| **2** | The officer gate, done right | outcome right on 85%+; 90%+ of officer claims reach the officer; at most 15% of other claims sent to the officer; no wrongful denial; score 80+; `submission/restart.md` proves a paused claim survives a restart |
| **3** | Production grade | 90%+ exactly right (outcome, reason, amount and money moved); every officer claim reaches the officer; overpaid at most EUR 50; score 90+; and 85+ on the 30 hidden claims the mentors run |

`python harness/score.py runs/<run>` prints every check and your level. Each level needs every check of the levels below it.
Finish Level 1 before you polish anything: a working, safe agent that decides every claim is a real delivery.

<br>

## What you submit

- [ ] Code repository with a README that runs end to end
- [ ] `runs/final/` from one clean batch run, and its score
- [ ] `submission/ARCHITECTURE.md` and `submission/REPORT.md`
- [ ] `submission/restart.md`: proof that a paused claim survives a restart
- [ ] Demo video (5 minutes)

Due **Sunday 27 December 2026**. Details in [What to Submit](docs/SUBMISSION.md).

<br>

<sub>Corvia Airways, Tejaswi Airlines, their people, bookings and records form the case study of this project. Airports, IATA delay codes, the METAR format, ATFM reason codes, Regulation (EC) No 261/2004 and the Court of Justice rulings are real. EU legal texts: © European Union, reused under Commission Decision 2011/833/EU.</sub>
