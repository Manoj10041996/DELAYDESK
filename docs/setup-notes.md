# Setup notes

Findings from Epic 1, Story 1, to act on in later stories.

## Paid smoke test

Status: **passed**, 26 December 2026. One run on `CLM-26-10583` with the unmodified starter and `gpt-4.1-mini`. A temporary guard outside the project enforced the approved $0.50 cap.

| Measure | Result |
|:--|:--|
| Model calls | 5 |
| Input tokens | 7,229, of which 4,352 cached |
| Output tokens | 402 |
| Cost | $0.0022, calculated from reported usage and list prices |
| Duration | 9.8 seconds |
| Errors | None |
| Recorded decision | `PAY`, `ELIGIBLE_DELAY`, EUR 250, no officer review |

The decision is wrong. The mentor's walkthrough (`video/SCRIPT.md`) refuses this claim for proven fog and sends it to an officer under A2. The starter has no weather or handbook tools, so this tests setup and model access only.

The guard called the batch runner's `decide()` directly, so `python -m starter.run_batch` itself has not completed a paid run.

## Model availability

- OpenAI lists `gpt-4.1-mini` for API shutdown on 14 January 2027, with `gpt-6-luna` as the replacement: <https://developers.openai.com/api/docs/deprecations>. Provisional assumption: the hidden claims run before then, so we keep `gpt-4.1-mini`. If not, `DELAYDESK_MODEL` selects another model without a code change.

## For the agent harness (Epic 3)

Status: the first three points were fixed on 26 December 2026, with tests in `tests/test_agent.py` and `tests/test_run_batch.py`. The API key still has to be in the environment.

- **Windows UTF-8:** `starter/run_batch.py` rereads `decisions.jsonl` without `encoding="utf-8"`. On Windows, some accented letters and curly quotes raise `UnicodeDecodeError` on a rerun. Reproduced on 26 December 2026; not fixed.
- **Execution limits:** with a looping stand-in model, `recursion_limit` 80 raised `GraphRecursionError` after 16 model calls, before `ModelCallLimitMiddleware(run_limit=40)` applied. The error isn't caught, so it would stop a batch.
- **Limits across pauses:** the middleware's run count isn't saved in the checkpoint, so it starts again after each officer pause.
- **API key loading:** the starter reads `OPENAI_API_KEY` from the environment and does not load `.env`.

## Epic 3 smoke test

Status: **passed**, 26 December 2026. Six claims through `starter/run_batch.py` with `gpt-4.1-mini`, unscored. A temporary guard outside the project checked the approved $0.50 cap before every call.

| Measure | Result |
|:--|:--|
| Claims decided | 6 of 6; the three hand-decided claims match `docs/hand-decisions.md` |
| Model calls | 50 |
| Cost | $0.034, calculated from reported usage and list prices |
| Duration | 61 seconds |
| Payments and letters | None |

These decisions aren't final: only approval rule A1 is active until Epic 4. At this rate, 60 claims would cost about $0.34.

## Epic 4 smoke test

Status: **passed**, 27 December 2026. Ten claims through `starter/run_batch.py` with `gpt-4.1-mini`, unscored, with the same $0.50 guard.

| Measure | Result |
|:--|:--|
| Claims decided | 10 of 10, and `is_authorized()` accepts all ten |
| Officer pauses | A1, A2, A3 and A4 sign-offs, one question and one rejection with its revision |
| Model calls | 87 |
| Cost | $0.056, calculated from reported usage and list prices |
| Duration | 99 seconds |
| Payments and letters | None |

- Two things were staged. No flight in the data arrived exactly 180 minutes late, so `CLM-26-10622` was given that delay. The officer rejected the first proposal for `CLM-26-10508`.
- The model quoted the claimant only for the claim that really mentions a lawyer, and reported no conflict between the law and the handbook.

## LangChain detail to watch

`starter/approval.py` imports `_EDITED_TOOL_CALLS_KEY`, a private name in LangChain 1.7.1. The installed middleware keeps an officer's edit there and leaves no mark on an approved call. If an upgrade renames it, the import fails at startup, so no claim runs without its gate.

## Incident: a test listed `eval/`

On 26 December 2026, at about 18:03 UTC, tests written during Epic 3 listed the `eval/` folder. This broke the rule in `CLAUDE.md` never to open, list or search it.

- **What happened:** the isolation tests were run once before the block existed, to see them fail. With nothing to stop them, their test processes listed `eval/`, and one started the old batch runner with `eval/` as its inbox, which listed it too. They also tried to open made-up file names that don't exist there.
- **What was exposed:** no file in `eval/` was read, and no file name was printed or shown to the developer or Claude. The batch runner started no claim: its checkpoint file was empty. Nothing in the code or the rules comes from `eval/`.
- **Fix:** `starter/isolation.py` now blocks the folder before the runner lists its inbox. The tests switch the block on first, so they no longer reach the folder.
- **Lesson:** a test of a block must use a stand-in folder until the block works.
