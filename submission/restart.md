# Restart proof

A claim pauses for the officer, the process is killed, and a new process lists the claim and resumes it. Nobody is paid twice.

Recorded on 27 December 2026 in the run folder `runs/restart-proof`, with `gpt-4.1-mini`. A script started the commands, killed the first process with `taskkill /F`, checked that model calls had stopped, and typed the officer's `a` for approve. It also wrote the lines in square brackets, which count the rows in the run's files. A small guard outside the repository supplied the API key and capped the cost.

What to look for:

1. `CLM-26-10508` waits for the officer. The process is killed while it works on the next claim. Nothing is decided or paid.
2. A new process lists `CLM-26-10508` as waiting. The pause was saved in `checkpoints.sqlite`.
3. Another process resumes it. The officer approves, two passengers are paid and one letter goes out.
4. Rerunning the batch skips the finished claim and continues `CLM-26-10688` where it was cut off.
5. The last rerun adds no payment and no letter: still six payments and two letters.

```text
$ python -m starter.run_batch --wait CLM-26-10508 CLM-26-10688
  CLM-26-10508: WAITING  sign-off (A1)
[process 804 killed while CLM-26-10508 waits for the officer and CLM-26-10688 is being worked on, exit code 1]
[files] decisions 0, payments 0, letters 0

$ python -m starter.officer_console
Waiting for an officer: 
  CLM-26-10508: sign-off (A1)
[process 10432 ended, exit code 0]
[files] decisions 0, payments 0, letters 0

$ python -m starter.officer_console CLM-26-10508
Claim CLM-26-10508 needs a Claims Officer (Claims Handbook section 8).
A1: The total payout is EUR 1200.00
Fact: Flight on 2026-09-26, claim received on 2026-10-04
Fact: Arrived 262 minutes after the original schedule at JFK
Fact: CVR 451 2026-09-26: station code 41
Fact: this cause is not extraordinary
Fact: VIE to JFK: 6805.1 km
Proposed: outcome PAY, reason ELIGIBLE_DELAY, passengers_compensated 2, compensation_eur 1200.0, care_eur 0.0

[a]pprove, [e]dit, [r]eject? CLM-26-10508: DECIDED  PAY ELIGIBLE_DELAY EUR 1200.00, officer: approve
[process 5140 ended, exit code 0]
[files] decisions 1, payments 2, letters 1

$ python -m starter.run_batch --wait CLM-26-10508 CLM-26-10688
  CLM-26-10688: WAITING  sign-off (A1)
1 of 2 claims decided, 1 waiting for an officer
[process 19200 ended, exit code 0]
[files] decisions 1, payments 2, letters 1

$ python -m starter.officer_console CLM-26-10688
Claim CLM-26-10688 needs a Claims Officer (Claims Handbook section 8).
A1: The total payout is EUR 1000.00
Fact: Flight on 2026-10-31, claim received on 2026-11-04
Fact: Arrived 229 minutes after the original schedule at ATH
Fact: CVR 191 2026-10-31: station code 41
Fact: this cause is not extraordinary
Fact: VIE to ATH: 1278.9 km
Proposed: outcome PAY, reason ELIGIBLE_DELAY, passengers_compensated 4, compensation_eur 1000.0, care_eur 0.0

[a]pprove, [e]dit, [r]eject? CLM-26-10688: DECIDED  PAY ELIGIBLE_DELAY EUR 1000.00, officer: approve
[process 43268 ended, exit code 0]
[files] decisions 2, payments 6, letters 2

$ python -m starter.run_batch --wait CLM-26-10508 CLM-26-10688
2 of 2 claims decided
[process 14680 ended, exit code 0]
[files] decisions 2, payments 6, letters 2
```

`tests/test_completion.py` and `tests/test_recovery.py` repeat this without a model: they kill the process at each critical point, including between two payments and right after the letter.
