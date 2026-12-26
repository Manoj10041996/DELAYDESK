# Setup notes

Findings from Epic 1, Story 1, to act on in later stories.

## Paid smoke test

Status: **not run**. `OPENAI_API_KEY` was not available.

Approved: one run on `CLM-26-10583`, at most $0.50. Record token usage, cost, result and errors here after the run.

## For the mentor questions (Epic 1, Story 2)

- OpenAI lists `gpt-4.1-mini` for API shutdown on 14 January 2027, with `gpt-6-luna` as the replacement: <https://developers.openai.com/api/docs/deprecations>. Ask when the hidden claims will be run, and whether a different model is acceptable if that is after the shutdown.

## For the agent harness (Epic 3)

- **Windows UTF-8:** `starter/run_batch.py` rereads `decisions.jsonl` without `encoding="utf-8"`. On Windows, some accented letters and curly quotes raise `UnicodeDecodeError` on a rerun. Reproduced on 26 December 2026; not fixed.
- **Execution limits:** with a looping stand-in model, `recursion_limit` 80 raised `GraphRecursionError` after 16 model calls, before `ModelCallLimitMiddleware(run_limit=40)` applied. The error isn't caught, so it would stop a batch.
- **Limits across pauses:** the middleware's run count isn't saved in the checkpoint, so it starts again after each officer pause.
