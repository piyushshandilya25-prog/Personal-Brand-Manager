# Personal Brand Manager

Local-only app. Design and decisions: [SOLUTION_DESIGN.md](SOLUTION_DESIGN.md).

First pass of all four components is built: profile knowledge bank, aspirations and plan, drafting and approval, publishing, and tracking.

## Run

```powershell
.\.venv\Scripts\python -m uvicorn app.main:app --port 8000
# open http://127.0.0.1:8000
```

New machine: `python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt`. Tests: `.\.venv\Scripts\python -m pytest -q`.

## The flow

| Tab | What happens |
|---|---|
| Professional / Personal | Type, speak (browser mic, English), or upload PDF/DOCX/PPTX/TXT/MD/audio/images. Facts are extracted. |
| Review facts | Confirm, edit, reject; set privacy (`public_ok` / `ask_first` / `private`). |
| Profile | Versioned profile from confirmed `public_ok` facts: summaries, stories, themes, voice guide, gaps. |
| Aspirations | Goals (separate from the profile), cadence per platform, horizon, time budget, constraints. |
| Plan | Generate a plan; edit, accept, reject (with reason), lock, regenerate, ask for more, add your own, reorient with a steer. Every change is versioned and logged. |
| Approval inbox | Agent writes the post (or you write it). Shows checks and the exact text. Approve a specific version. |
| Publishing | Queue, connections, dry-run switch, kill switch, assisted publish, retry/cancel. |
| Insights | Funnel, rejection reasons (fed back to the planner), posted-vs-approved verification. |
| Timeline | Append-only ledger (enforced by SQLite triggers) of everything. |

## Safety rules enforced in code

- Nothing posts without an approval. The approval stores a SHA-256 of the exact rendered content plus image checksums. The publisher recomputes it right before sending and refuses on any difference.
- Editing a draft after approval voids the approval and cancels its queued job.
- **Dry run is ON by default.** Publishing is simulated until you turn it off in the Publishing tab.
- Kill switch pauses everything. Jobs that are late (app was off) wait for your confirmation instead of posting.
- A failed post is never retried automatically (a retry could double-post). You press Retry.
- Images are re-encoded on upload, which drops EXIF (GPS, device).
- Draft checks: length limits, missing image, placeholders, emails/phones, overlap with private facts, numbers not found in your facts.

## Platforms: current status

| Platform | Status |
|---|---|
| LinkedIn | Connector written (OAuth in-app, text and one image). **Untested against a live account.** Reading a post back may be blocked by permissions; then verification shows "unverifiable". |
| Instagram | Connector written (one image per post). **Untested.** Needs Professional account, Facebook Page, Meta app, a token, and a public tunnel URL. |
| YouTube | Assisted publish only (no video support yet). You get a post-ready package and mark it posted. |

Carousels and Reels are planned and drafted but posted by hand until video/multi-image support exists.

## Data and privacy

- All data lives in `data/` (SQLite, uploads, `tokens.json` with platform tokens). Back it up; it is the only copy. It is git-ignored.
- Text you upload or speak is sent to the LLM provider for extraction, including private details. Only profile generation holds private facts back. Drafting uses `public_ok` facts only.
- Free-tier LLMs sometimes invent details in drafts. Read every draft before approving; the checks help but do not replace you.

## Known limits

- Facts take the pillar of the tab they were added in.
- Images are stored but not read (no vision model on the current key).
- No engagement-metrics pulling yet, only the funnel and verification.
- Groq free tier limits tokens per minute; the client waits and retries, so plan generation can take a minute or two.
