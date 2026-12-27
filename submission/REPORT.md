# DelayDesk report

Final run: `runs/final/`, 27 December 2026, `gpt-4.1-mini`, one clean batch over the 60 public claims with the mentor's officer bot. It took about 12 minutes and cost USD 0.32, calculated from reported usage and list prices.

**Level reached on the public claims: 3 of 3.** Level 3 also needs 85 or more on the 30 hidden claims, which only the mentors can run.

The project was built with Claude Code, an AI assistant.

## 1. Our tools

All 22 tools are plain code. None of them calls a model, pays or sends a letter.

| Group | Tools | Why it is code |
|:--|:--|:--|
| Facts (16) | Claim, booking, flight, weather, duty log, payments, distance, delay, exchange rate, caps, bank check, policy search | A record or a formula has one right answer |
| Rule checks (4) | Authorization, cause, compensation, care | The handbook's order decides the reason code, so the order must never vary |
| Officer and decision (2) | `ask_officer`, `submit_decision` | A pause and a recorded decision must be exact |

The model reads what code can't: messages in several languages, receipts and powers of attorney. It spots a lawyer or a threat of court action, and a brand of beer on a receipt. It quotes the words, and code checks that the quote is really there. It also runs the process: which tool comes next, and when to submit.

When it submits, code recalculates the outcome, reason and amounts. The model's own figures are never used. The full list is in [ARCHITECTURE.md](ARCHITECTURE.md).

## 2. Results

| Measure | First full run | Final run |
|:--|--:|--:|
| Score | 99.0 | **100.0** |
| Level | 0 | **3** |
| Claims decided | 59 of 60 | 60 of 60 |
| Outcome accuracy | 98% | 100% |
| Exactly right: outcome, reason, amount, money moved | 59 | 60 |
| Officer recall | 100% | 100% |
| Over-escalation | 0% | 0% |
| Wrong payments | 0 | 0 |
| Duplicate payments | 0 | 0 |
| Wrongful denials | 0 | 0 |

The final run made 43 payments for 36 claims, EUR 13,415.70 in total, and sent 56 letters. Four claims got no letter, because we have no address for them (section 4).

The first run left one claim undecided. We made one general fix and ran everything again in a new folder. Nothing else in the agent changed between the runs, and the other 59 decisions came out the same. The public claims were scored twice, so 100 is not a forecast for the hidden ones.

**Changed after the scored run.** The final run used the code of commit `d91e64a`. Afterwards we made one setup improvement: the two commands now read the API key and the run name from a `.env` file. It doesn't touch the prompt, tools, rules, officer gate or payments. We didn't run the batch or the scorer again, so `runs/final/` and its score are unchanged.

## 3. Three claims that are easy to get wrong

**`CLM-26-10622`: the "weather" was a broken valve.** The station recorded code 71, weather, and Vienna did have fog that morning. But the fog regulation ended at 06:50Z, long before the 13:10Z departure, and every Vienna weather report around the departure says `CAVOK`, good weather. The duty log names a starter valve. Handbook section 6 makes operations control the authority, so the passenger gets EUR 250, with reason `NOT_EXTRAORDINARY_TECHNICAL`.

**`CLM-26-10568`: the cause was on the flight before.** Budapest to Vienna arrived 238 minutes late with code 93, late inbound aircraft. On its own, that excuses nothing. The agent followed the aircraft back one sector and found a bird strike on the approach to Budapest, confirmed by the duty log. That is extraordinary, so compensation is refused as `EXTRAORDINARY_KNOCK_ON`, and an officer signed it under A2.

**`CLM-26-10607`: refuse the EUR 600, but pay for the meal.** The message mixes Hindi and English and asks for EUR 600 after nine hours in Delhi. Weather reports and a flow regulation prove the fog, so no compensation is due. Care is a separate question: the departure was 538 minutes late and care starts at 240. The agent paid the EUR 19 receipt once, although two passengers share it.

## 4. Three claims it still gets wrong

In the final run the scorer found no wrong claim. These are the real failure we had and two weak spots that remain.

1. **`CLM-26-10454`, undecided in the first run.** The booking doesn't exist. The model found that out, wrote the passenger a reply and stopped, without submitting the decision. The prompt told it to submit, but nothing enforced it. Now code reminds it, at most twice. In the final run that happened for this claim and `CLM-26-10442`, and both were then decided. A model that ignores both reminders would still leave a claim unresolved, on hold for a person.
2. **`CLM-26-10442` and `CLM-26-10454`: right decision, no letter.** Without a booking we have no address, so nobody tells the passenger what is missing. The same goes for the two claims sent by agencies, `CLM-26-10544` and `CLM-26-10571`. The outbox shows the gap; the score doesn't.
3. **Three situations the handbook doesn't settle.** One example is care after a missed connection when two departure delays lead to different amounts. None occurs in the public claims. The agent asks the officer once. If no existing rule covers the answer, it holds the claim, which counts as undecided.

Two more things are unproven: no German speaker has checked the German letters, and no native speakers have checked the word lists that find legal threats in 20 languages.

## 5. Our officer gate

**What we gated.** `submit_decision`, with rules A1 to A4 from Handbook section 8. In the final run 19 claims reached the officer: 9 for A2, 7 for A1, 1 for A3, 1 for A4, and 1 for both A1 and A3. Rule checks can also ask the officer a question when the records leave something open.

**What we did not gate.** Lookups, calculations and the other 41 decisions. An officer's time is the cost the agent is meant to save. Payments and letters have no second gate: the model can't start them, and code checks the authorization again before each one. If the records changed after the approval, nothing is paid.

**Where we changed our mind.** Care after a missed connection, with two departure delays. First we let the officer settle it by quoting a rule. Then we saw that no approved text says which delay counts, so any quotation would only look like a rule. Now the officer's answer is saved word for word, but the claim stays on hold until a mentor gives the rule.

The restart is shown in [restart.md](restart.md).

## 6. What we tried that did not help

- **Trusting the prompt for the last step.** "Then submit the decision" worked for 59 of 60 claims in the first run. One miss was enough to fail Level 1.
- **Using LangGraph's step limit to stop a runaway.** In our test it raised an error after 16 model calls, before the model-call limit could end the claim cleanly. We raised it, and now the model-call limit always comes first.
- **Saving the decision and the officer's approval separately.** A crash between the two kept the decision and lost the approval. They are now saved together, in one step.
- **Testing the `eval/` block against the real folder.** Before the block existed, that test listed the folder it should have protected. No file was read. The tests now switch the block on first. The incident is recorded in `docs/setup-notes.md`.

## 7. Stretch goals

None. We put the time into the must-haves.
