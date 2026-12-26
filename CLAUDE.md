# DelayDesk

## Commands
List only commands that have run successfully in this repository. Add lint and type-check commands only if the project adopts those tools.

- Install dependencies: `uv pip install --python .venv/Scripts/python.exe -r requirements.txt`
- Check dependencies: `uv pip check --python .venv/Scripts/python.exe`
- List claims waiting for an officer: `python -m starter.officer_console`

`DELAYDESK_RUN` selects the run folder. The console needs `OPENAI_API_KEY` set, even to list claims.

## Sources
- `data/docs/company/claims_handbook_v5.md` is the authority for business decisions.
- `BACKLOG.md` holds the approved scope and design decisions. It overrides the architecture documents.
- `architecture/index.html` shows the current architecture and links the historical files. Its diagrams come from `architecture/ToolInventory.drawio.html`. Once `submission/ARCHITECTURE.md` exists, it is the authority.
- `C:\p2-delaydesk` is the upstream baseline. Copy from it; never modify it.
- If sources conflict in any other way, or the handbook is silent, stop and ask. Don't invent a rule.

## Repository structure
- Organize files by responsibility, never by epic. Keep the mentor's existing paths.
- Keep every architecture diagram we maintain directly in `architecture/`, reachable from `index.html`. `submission/ARCHITECTURE.md` reuses those diagrams.
- Edit diagrams in `ToolInventory.drawio.html`, then check in a browser that `index.html` shows every page. Don't add copies, other navigation pages or edits to historical files.

## Workflow
1. Present one short plan per epic and wait for approval before editing.
2. Work on the epic's feature branch, one `BACKLOG.md` story and one commit at a time. Change only what the story needs. Check the active branch before each commit; never commit to `main`.
3. After each story, report the result with a Jira-ready status update and continue. Don't wait for a story-level review.
4. Pause only when the user has to write code, for a genuine blocker, before spending money, for an "Ask first" item the approved plan doesn't cover, or for approval to merge the epic.

The user writes the core tool logic. Guide them with explanations, hints and questions; don't write it for them unless asked. Claude handles reviews, tests, debugging and integration.

## Verification
- Check each "Done when" item in `BACKLOG.md` and show the evidence.
- Run the story's tests and any affected tests. Show the actual output.
- Say plainly what failed, was skipped or wasn't verified.

## Guardrails
- Never open, list or search `eval/`; exclude it from repo-wide searches.
- These instructions don't enforce `eval/` isolation. The agent's block must be implemented in code and proven by a test.
- Scorer output reveals expected answers. Use it only to find general, handbook-based fixes, never claim-specific ones.
- Never print, log or commit API keys or `.env`.
- Don't rename `starter/`. Mentors run `python -m starter.run_batch`.

## Ask first
- Committing, pushing or creating tickets
- Adding or changing dependencies
- Editing `BACKLOG.md`, the architecture documents, `corvia/` or `harness/`
- Running a full batch or anything else with significant API cost
