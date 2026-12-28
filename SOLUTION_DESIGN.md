# Personal Brand Manager: Agentic Solution Design

> Build status: first pass of all four components is implemented (see README.md). LinkedIn and Instagram connectors are written but untested until accounts exist; YouTube is assisted-publish only.
> Status: Draft v0.4 (2026-12-28). Decided: local-only hosting, Groq as the LLM, no video or links in v1, no posting without approval. See section 12.
> Owner: Piyush
> Purpose: Define a holistic, human-in-the-loop agentic system that builds a knowledge bank of me, turns it into a social engagement plan, and posts content to LinkedIn, Instagram and YouTube, while tracking everything.

---

## 1. Vision

A personal "brand chief of staff" that:

1. **Knows me** deeply, both professionally and personally (Profile Knowledge Bank).
2. **Plans** a social engagement strategy from who I am and where I want to go (Plan Studio).
3. **Prepares and posts** exact, platform-ready content, only after I approve it (Publisher).
4. **Remembers everything** I planned, rejected, edited, posted and how it performed (Ledger and Insights).

**Guiding principle: I stay in control.** The agent proposes, I dispose. Nothing is ever published without an explicit approval of the exact final payload.

---

## 2. Two Brand Pillars

| Pillar | What it covers | Primary channels |
|---|---|---|
| **Professional** | Career journey, projects, accomplishments, skills, thought leadership, network growth | LinkedIn (and YouTube for talks or explainers, optional) |
| **Personal** | Singing, music, biking, travel, hobbies, likes and dislikes, life beyond work | Instagram, YouTube |

Every piece of data, plan item and post is tagged with a pillar (`professional`, `personal`, or `both`). A "both" item is for cross-over moments, such as a ride that taught a leadership lesson.

---

## 3. System Overview

```
                    ┌───────────────────────────────────────────┐
                    │                    UI                      │
                    │ Profile Intake │ Plan Studio │ Approval    │
                    │ Inbox │ Ledger & Insights                  │
                    └───────────────┬───────────────────────────┘
                                    │
                    ┌───────────────▼───────────────────────────┐
                    │        Orchestrator (Supervisor Agent)     │
                    └─┬─────────┬──────────┬──────────┬─────────┘
                      │         │          │          │
              ┌───────▼──┐ ┌────▼─────┐ ┌──▼───────┐ ┌▼──────────┐
              │ Profile  │ │ Strategy │ │ Content  │ │ Publisher │
              │ Agent(s) │ │ & Plan   │ │ Studio   │ │ Agent     │
              │          │ │ Agent    │ │ Agent    │ │           │
              └───────┬──┘ └────┬─────┘ └──┬───────┘ └┬──────────┘
                      │         │          │          │
              ┌───────▼─────────▼──────────▼──────────▼──────────┐
              │ Data layer: Postgres + vector store + object store │
              │ + Event Ledger (append-only audit log)             │
              └────────────────────────────────────────────────────┘
                                    │
                  ┌─────────────────┼──────────────────┐
              LinkedIn API     Instagram Graph API   YouTube Data API
```

---

## 4. Components

### Component 1: Profile Intake and Knowledge Bank

**Goal:** Capture everything about me, in any format, and consolidate it into a living knowledge bank.

#### 4.1 Intake channels (open-ended)

| Channel | Details |
|---|---|
| **Document upload** | CV/resume (PDF, DOCX), project write-ups, decks (PPTX), performance reviews, certifications, LinkedIn export, blog posts, notes (MD, TXT) |
| **Media upload** | v1: images (ride photos, travel pictures). *Video deferred (D6): singing videos, reels, with transcript and metadata extraction, come later.* |
| **Voice input** | A mic button in the UI. I talk freely; speech-to-text produces a transcript, then the agent extracts structured facts. |
| **Guided interview mode** | The agent asks me questions, one at a time, and follows up on gaps (STAR-style for projects, story-style for hobbies). |
| **Links** | *Deferred (D6).* Later: existing profile URLs, GitHub, portfolio, articles (public pages only). |
| **Free text** | Quick notes or "remember this" entries. |

#### 4.2 Two intake workspaces

**A. Professional workspace**
- Career timeline (roles, companies, durations, scope)
- Projects (problem, my role, actions, outcome, metrics, tech or tools, team size)
- Accomplishments and awards
- Skills (hard and soft, depth level, evidence)
- Domain expertise and opinions (what I believe about my field)
- Certifications, education, publications, talks
- Professional goals and the audience I want to reach

**B. Personal workspace ("About me")**
- Passions: singing and music (genres, favourite artists, performances), biking (bikes, rides, routes, gear, riding philosophy), travel (places visited, bucket list, travel style)
- Likes, dislikes, values, humour and personality traits
- Stories and memorable moments
- Comfort levels: what I will and will not share publicly (privacy boundaries)
- Existing personal content (videos already posted)

#### 4.3 Processing pipeline

```
Raw input → Parse/Transcribe → Chunk + Classify (pillar, topic, type)
         → Extract entities & facts (with source + confidence)
         → Detect gaps / contradictions → Ask follow-up questions
         → Update Knowledge Bank → Regenerate Profile Views
```

Key behaviours:
- **Provenance:** every fact links back to its source (document, page or audio timestamp).
- **Confidence and confirmation:** extracted facts are shown as "proposed" and I can confirm, edit or delete them. Inferred facts are marked as inferred.
- **Conflict detection:** if the CV says "led a team of 8" and a voice note says "team of 12", the agent flags it for me.
- **Gap detection:** "You mentioned a migration project but no outcome. What was the result?"
- **Privacy tags:** each fact can be `public-ok`, `private`, or `ask-first`. The Content Agent respects these.

#### 4.4 Output: the Profile (Knowledge Bank)

A structured, editable, versioned profile. It contains:

1. **Professional Profile:** summary, timeline, projects, skills matrix, proof points, signature stories.
2. **Personal Profile:** passions, stories, personality, boundaries.
3. **Brand Voice Guide** (generated, editable): tone, vocabulary, do and don't, sample phrases, in my own words. Learned from my writing and speech.
4. **Content Pillars/Themes:** 4 to 6 recurring themes per platform, derived from the profile.
5. **Story Bank:** reusable stories with a hook, lesson, and which platforms they fit.
6. **Searchable memory (RAG):** the retrieval layer all other agents query.

Versioning: every change creates a new profile version, so the plan can reference "profile v7".

---

### Component 2: Aspirations and Social Engagement Plan (Plan Studio)

**Goal:** From the Profile *and* my Aspirations (kept as separate inputs), generate an editable engagement plan.

#### 4.5 Aspirations (separate from the Profile)

The profile is **who I am**. Aspirations are **where I want to go**. They are captured separately and change more often.

| Field | Examples |
|---|---|
| Professional aspirations | Be seen as a go-to voice in AI and agentic systems; move into a leadership role; get speaking invitations; grow my network in a target industry |
| Personal aspirations | Grow a singing audience; build a biking and travel channel; collaborate with other musicians or riders |
| Target audience per platform | Recruiters, peers, clients (LinkedIn); music lovers, riders (Instagram, YouTube) |
| Time budget | Hours per week I can realistically spend |
| Goals and metrics | Followers, engagement, inbound opportunities, upload consistency |
| Constraints | Things I won't post, employer or social-media policy, days I am unavailable |
| Time horizon | 30, 60 or 90 days, or 6 months |

#### 4.6 Plan generation

The Strategy Agent produces, per platform:

| Platform | Pillar | Typical content |
|---|---|---|
| **LinkedIn** | Professional | Insight posts, project case studies, lessons learned, commentary, carousels or documents, polls, comment-and-engage routines, network outreach suggestions |
| **Instagram** | Personal | Singing reels, ride and travel photos or carousels, stories, behind-the-scenes content |
| **YouTube** | Personal (optionally professional) | Singing covers, ride vlogs, travel vlogs, Shorts cut from longer videos |

The plan has this hierarchy:

```
Plan (version) → Campaign/Theme → Plan Item
```

Each **Plan Item** contains: platform, pillar, theme, format (text, image, carousel, reel, short, video, poll, article), working title, angle or hook, the profile facts it draws on (traceable), objective, suggested date and time, effort estimate, and status.

Also generated:
- **Engagement actions** (not just posts): comment on N posts a week, reply to every comment within 24h, connect with N people, collaborate-on-reel ideas.
- **Cross-posting map:** a ride video becomes a YouTube vlog, an Instagram reel, and (optionally) a LinkedIn "leadership lessons from the road" post.
- **Rationale:** a short "why this item" note on every item.

#### 4.7 Plan editing (the conversational and direct-manipulation loop)

I can:

| Action | Behaviour |
|---|---|
| **Edit** an item | Change any field directly in the UI, or by chat ("make this more story-driven"). |
| **Reject** an item | Rejected with an optional reason. The reason feeds back as a preference ("I don't want politics-related posts"). |
| **Accept** an item | Moves to scheduled or ready-to-draft. |
| **Add** items | "Give me 5 more ideas about my travel to Ladakh." |
| **Regenerate** an item | New angle, same slot. |
| **Reorient** the entire plan | "Shift the focus to getting speaking gigs" regenerates the plan against a changed aspiration. The old version is preserved. |
| **Lock** an item | Locked items survive a regeneration. |
| **Bring my own content** | I paste or upload finished content ("here's my post"); the agent slots it into the plan, and can suggest improvements without overriding it. |

Every change creates a versioned **Plan Revision** with a diff view.

#### 4.8 Scheduling and cadence

- Frequency rules per platform ("LinkedIn 3x a week, Instagram 2 reels a week, YouTube 1 video every 2 weeks").
- Preferred days and times, with agent suggestions based on past performance.
- A calendar view (drag and drop).
- Capacity check: warns if the plan exceeds my stated weekly time budget.
- Content-gap alerts: "No Instagram content planned for next week."
- Backlog and "evergreen" bank for filling gaps.

---

### Component 3: Content Preparation, Approval and Publishing

**Goal:** Turn approved plan items into the exact payload for each platform, show it to me for review, and post only after approval.

#### 4.9 Content Studio (drafting)

For each plan item the Content Agent:
1. Pulls the relevant facts and stories from the Knowledge Bank.
2. Applies the Brand Voice Guide and platform conventions.
3. Produces the **exact platform payload**:

| Platform | Payload |
|---|---|
| LinkedIn | Post text, hashtags, mentions, media or document or poll, visibility, first-comment text (optional) |
| Instagram | Caption, hashtags, media (image, carousel, reel), cover frame, alt text, location tag, collaborator tags |
| YouTube | Video file, title, description (with chapters and links), tags, category, thumbnail, playlist, visibility, "made for kids" flag, Short vs. long-form |

4. Offers variants (for example 2 or 3 hook options) and a **"what this will look like"** preview that mimics each platform.
5. **Content-provided mode:** if I supply the content, the agent only formats, checks and suggests; it never silently rewrites my words.

#### 4.10 Approval inbox (human in the loop)

An **Approval Inbox** is the only gateway to publishing.

Each item shows:
- The exact final payload (text, media, metadata), rendered as a platform preview
- Scheduled time and account that will be used
- Checks: length limits, media specs, hashtag count, broken links, sensitive-info scan, privacy-tag violations, duplicate or near-duplicate check, tone check against the voice guide
- Source facts used (for fact-checking my own claims)

Actions: **Approve**, **Edit and approve**, **Request changes** (chat), **Reject**, **Reschedule**, **Post now**.

**Safety rules (non-negotiable):**
- A post is published only if its approved payload hash equals the hash of what is sent. If anything is edited after approval, it needs re-approval.
- Approval is required for every item. There is no auto-approve mode (D12).
- After posting, the Publisher fetches the live post and compares text and media with the approved payload. Any mismatch is flagged and logged (D13).
- Kill switch: pause all publishing at once.
- Dry-run mode for testing connectors.
- No agent can post outside the approval workflow, even by tool misuse (the publish tool requires an approval token).

#### 4.11 Publisher Agent and platform connectors

| Platform | API | Notes and constraints to verify during build |
|---|---|---|
| **LinkedIn** | LinkedIn Posts API (OAuth 2.0, `w_member_social`) | Personal-profile posting needs the "Share on LinkedIn" product on a developer app. Org pages need more approvals. Rate limits apply. Verify current access tiers. |
| **Instagram** | Instagram Graph API (Content Publishing) | Requires an **Instagram Professional (Business or Creator) account**, linked to a Facebook Page, plus a Meta app (and App Review for production). Images, carousels and Reels are supported. Media must be at a public URL or uploaded via the resumable upload flow. Daily publishing limits apply. Stories support is more limited. Verify current rules. |
| **YouTube** | YouTube Data API v3 (`videos.insert`, OAuth 2.0) | Uploads cost quota (high unit cost per upload against a default daily quota). Videos uploaded from **unaudited API projects may be forced to private** until the project passes an API compliance audit. Plan for this early. Thumbnails and metadata updates are supported. |

> Platform policies change often. In **Phase 0** we verify each API's current access requirements, because they decide the build order (and may require a fallback).

**Fallback modes** (if an API gate blocks automation):
- **Assisted publish:** the system prepares a ready-to-post package (caption, media, checklist) and sends a reminder with a one-click copy. I post manually and mark it done.
- **Draft push:** where supported, push to the platform as a draft or scheduled post.

**Publisher responsibilities:**
- Token management with secure storage and refresh, and a re-auth flow
- Scheduled jobs via a queue, with retry and exponential backoff, and idempotency keys (no double posts)
- Post-publish verification: fetch the live post and store its URL and ID
- Failure handling: notify me, never silently drop, mark as `failed` with the reason
- Media preprocessing: resize, aspect ratio, transcoding, thumbnail generation

---

### Component 4: Tracking, Ledger and Insights

**Goal:** A complete, trustworthy history of everything, plus learning from it.

#### 4.12 Event Ledger (append-only)

Every meaningful action writes an immutable event:

| Event category | Examples |
|---|---|
| Profile | `document_uploaded`, `voice_note_added`, `fact_confirmed`, `fact_rejected`, `profile_version_created` |
| Aspirations | `aspiration_updated` |
| Plan | `plan_generated`, `item_added`, `item_edited`, `item_rejected` (with reason), `item_accepted`, `item_locked`, `plan_reoriented`, `cadence_changed` |
| Content | `draft_created`, `draft_edited`, `variant_selected`, `user_content_supplied` |
| Approval | `approval_requested`, `approved`, `changes_requested`, `rejected` |
| Publishing | `scheduled`, `published` (with platform URL), `publish_failed`, `rescheduled`, `cancelled` |
| Performance | `metrics_snapshot` (impressions, likes, comments, shares, views, watch time, follower delta) |

Each event stores: timestamp, actor (me or which agent), entity ID, before and after state (diff), reason or comment, and the profile and plan version in force.

#### 4.13 Views

- **Timeline:** a chronological activity feed with filters (platform, pillar, status, action).
- **Plan history:** versions, diffs, what was added, rejected or changed and why.
- **Posted content archive:** the final text and media as published, with links.
- **Funnel:** ideas → accepted → drafted → approved → posted (and where things are dropping off).
- **Rejection insights:** what I keep rejecting (feeds back to the Strategy Agent as learned preferences).
- **Exports:** CSV or JSON, and a weekly or monthly summary.

#### 4.14 Performance and learning loop (suggested addition)

- Pull metrics from each platform on a schedule (24h, 7d, 30d after posting).
- Dashboard per pillar and platform against my goals.
- **Weekly review agent:** "What worked, what didn't, what to change", with suggestions I can accept into the plan in one click.
- Learned preferences (rejections, top performers, best posting times) become inputs for future plan generation.

---

## 5. Suggested Additional Components

The four requested components stay the core. These additions make the solution more complete. Prioritised in section 10.

| # | Addition | Why |
|---|---|---|
| A | **Brand Voice Guide** (in Component 1) | Keeps all content sounding like me, not generic AI. |
| B | **Content Studio** (in Component 3) | Separates "what to post" (plan) from "how it reads" (draft). |
| C | **Engagement Assistant** | Drafts replies to comments and DMs, and suggests who to comment on. Always approval-gated. |
| D | **Insights and Learning Loop** (in Component 4) | Makes the system improve over time. |
| E | **Media Assist** | Auto-captions, transcript, thumbnail and cover suggestions, clip highlights (long ride video into Shorts). |
| F | **Trend and Idea Radar** | Optional: timely topics in my field or hobbies matching my profile. |
| G | **Profile health checks** | Prompts to update the profile after a milestone ("new project? new ride?"). |
| H | **Brand safety review** | Flags confidential employer or client info, personal data (location, home), and policy risks before approval. Important given the employer context. |

---

## 6. Agent Design

| Agent | Responsibility | Key tools |
|---|---|---|
| **Orchestrator** | Routes intent, manages workflow state, enforces guardrails | All agents; ledger |
| **Intake Agent** | Parse documents, transcribe audio, route to the right workspace | Document parser, speech-to-text, vision |
| **Profile Agent** | Extract facts, detect gaps and conflicts, run interviews, build profile views and voice guide | Knowledge bank read/write, RAG |
| **Strategy/Plan Agent** | Generate and revise plan from profile + aspirations + learned preferences | Profile retrieval, plan CRUD, performance data |
| **Content Agent** | Draft platform-ready payloads in my voice, variants, repurposing | Profile retrieval, voice guide, media tools |
| **Review/Safety Agent** | Pre-approval checks (policy, privacy, length, duplicates, tone) | Rule engine, classifiers |
| **Publisher Agent** | Schedule and post approved items, verify, retry | Platform connectors (approval-token gated) |
| **Analytics Agent** | Pull metrics, produce weekly review and learned preferences | Platform insights APIs, ledger |

Design notes:
- A single supervisor with specialised sub-agents (clear tool boundaries, easier to test).
- **The Publisher Agent has no free-form generation.** It only executes an approved, hashed payload.
- The LLM calls are structured (JSON schemas) for plan items, payloads and facts.
- Every agent action writes to the ledger.

---

## 7. Data Model (core entities)

```
User(id, name, timezone, settings)
Source(id, type[doc|audio|video|link|text], uri, uploaded_at, pillar, status)
Fact(id, pillar, category, content, source_id, locator, confidence, status[proposed|confirmed|rejected],
     privacy[public_ok|private|ask_first], embedding)
Story(id, title, hook, body, lesson, facts[], platforms_fit[])
ProfileVersion(id, number, created_at, summary_json, voice_guide_json, themes_json)
Aspiration(id, pillar, platform, goal, metric, target, horizon, priority, constraints, status)
CadenceRule(id, platform, pillar, frequency, preferred_slots)
Plan(id, version, parent_version, profile_version, aspirations_snapshot, created_at, reason)
PlanItem(id, plan_id, platform, pillar, theme, format, title, angle, rationale, fact_ids[],
         scheduled_at, status[proposed|accepted|rejected|drafted|approved|scheduled|posted|failed|cancelled],
         locked, rejection_reason, origin[agent|user])
Draft(id, plan_item_id, version, payload_json, media_ids[], author[agent|user], checks_json)
Approval(id, draft_id, payload_hash, decision, decided_at, notes)
PublishJob(id, approval_id, platform, scheduled_at, status, attempts, external_id, external_url, error)
MetricSnapshot(id, publish_job_id, captured_at, metrics_json)
Event(id, ts, actor, type, entity_type, entity_id, diff_json, reason, profile_version, plan_version)  -- append-only
ConnectedAccount(id, platform, account_ref, token_ref, scopes, status)
```

---

## 8. Technical Architecture (proposed, open to change)

| Layer | Suggestion | Notes |
|---|---|---|
| **Frontend** | Next.js/React + TypeScript, Tailwind | Voice recording via the MediaRecorder API; calendar via a library such as FullCalendar |
| **Backend/API** | Python (FastAPI) or Node (NestJS) | Python helps with the document and AI ecosystem |
| **LLM** | **Groq (free tier) behind a provider-agnostic interface (decided)** | OpenAI-compatible client with configurable base URL, model and key via `.env`. JSON-schema validation and retry on every structured call. Swappable later. |
| **Speech-to-text** | Local Whisper (free) or browser speech recognition, English | Keep the raw audio and the transcript |
| **Document parsing** | PDF/DOCX/PPTX parsers + OCR fallback | Vision-capable model for images and scanned docs |
| **Video/audio analysis** | ffmpeg for frames and audio extraction; transcript + sampled frames to the model | For singing videos: caption, mood, setlist metadata |
| **Database** | PostgreSQL + pgvector | One store for relational data, events and embeddings |
| **Object storage** | S3-compatible (or local disk in MVP) | Uploads, media, final published assets |
| **Job queue/scheduler** | Celery/RQ/BullMQ + a scheduler | Scheduled posts, metric pulls, retries |
| **Auth/secrets** | OAuth for each platform; tokens encrypted at rest, a secrets manager for keys | Single-user to start, multi-user ready |
| **Observability** | Structured logs, agent traces, cost tracking | |
| **Hosting** | **Local only (decided)** | A single user, so low scale |

**Local-first (decided):** the app runs entirely on my machine (SQLite or Postgres, local files), with only LLM and platform API calls leaving it. See the local-hosting implications in section 12.

---

## 9. Security, Privacy and Responsible Use

- **Personal data:** CVs and voice notes are sensitive. Encrypt at rest, restrict access, and offer "delete my data" for the entire store.
- **Employer and client confidentiality:** a Brand Safety check flags client names, internal metrics and confidential project details before anything reaches approval. Given I work at a consulting firm, this check should be strict by default, and my employer's social media policy should be entered as a constraint.
- **Platform terms:** use only official APIs and respect rate limits. No scraping, no fake engagement, no automation of likes or follows or mass DMs (these risk account bans).
- **Authenticity:** AI-assisted does not mean AI-fabricated. The agent may only claim facts that exist in my confirmed Knowledge Bank, and every claim in a draft is traceable. Consider disclosing AI assistance where platform rules or ethics call for it.
- **Prompt-injection safety:** uploaded documents and web pages are data, not instructions. The ingestion pipeline treats them as untrusted, and the Publisher is gated by approval tokens.
- **Location and safety:** biking and travel content can reveal real-time location. Default to "post after the trip" and strip location metadata (EXIF) from media.
- **Music copyright:** singing covers may trigger copyright claims on YouTube and Instagram. The content check warns about this, and the plan can prefer original or licensed material.

---

## 10. Phased Roadmap

| Phase | Scope | Outcome |
|---|---|---|
| **0. Discovery (1 week)** | Verify API access for LinkedIn, Instagram and YouTube (account type, app review, quotas, audit rules). Decide the stack. Define the profile schema. **My tasks:** convert Instagram to Professional and create a linked Facebook Page; create a Meta developer app; create a LinkedIn Page and developer app with "Share on LinkedIn"; confirm the YouTube API project. Decide how Instagram media gets a public URL from a local-only setup. | Go/no-go per platform and fallback decisions |
| **1. Knowledge Bank MVP** | Upload and parse docs, voice input, professional and personal workspaces, fact extraction with confirm/edit, profile view, event ledger foundation | A usable "me" profile |
| **2. Plan Studio MVP** | Aspirations input, plan generation for 3 platforms, edit/reject/add/reorient, cadence rules, calendar view, plan versioning | An editable plan |
| **3. Content and Approval** | Content Agent drafts, platform previews, Approval Inbox, safety checks, user-supplied content mode, **assisted publish** | Reviewed, ready-to-post content (manual posting) |
| **4. Auto-publish** | Connectors (start with the easiest approved platform, probably LinkedIn), scheduler, retries, verification, kill switch | Hands-free posting after approval |
| **5. Tracking and Insights** | Ledger UI, funnel, metrics pulls, weekly review agent, learned preferences | The system learns and improves |
| **6. Extras** | Engagement Assistant, Media Assist, trend radar, more platforms | |

The ledger is built from Phase 1 onward, so that no history is lost.

---

## 11. MVP Definition (suggested)

A first milestone that is small but delivers the loop end to end:

1. Upload a CV plus one voice note into each workspace and get a confirmed profile.
2. Enter 3 aspirations and a cadence, and get a 4-week plan for LinkedIn and Instagram.
3. Edit/reject/add items in the plan.
4. Draft one LinkedIn post and one Instagram reel caption, review them in the Approval Inbox, and publish (or assisted-publish).
5. See every step in the timeline.

---

## 12. Decisions and Open Questions

### Decided (2026-12-28)

| # | Topic | Decision | Impact |
|---|---|---|---|
| D1 | Instagram | No Business/Creator account or Facebook Page yet. I will create both (convert Instagram to Professional, link to a new Facebook Page). | Prerequisite for the Instagram connector. Also needs a Meta developer app. Phase 0 task for me. |
| D2 | YouTube | Existing setup is fine. | Still plan for the API audit rule: unaudited API projects may have uploads forced to private. |
| D3 | LinkedIn | Unsure about the developer app. Will set it up if needed. | Yes, it is needed for API posting: create a LinkedIn developer app and request the "Share on LinkedIn" product. Needs a LinkedIn Page to associate the app with. Phase 0 task. |
| D4 | Hosting | **Local only.** | Everything runs on my machine (SQLite or local Postgres, local files). Approval is via the local web UI only, so no mobile approvals in v1. See note below on OAuth callbacks. |
| D5 | Employer policy | No restrictions to worry about (using an enterprise Claude plan). | Brand-safety check for employer and client confidentiality becomes a lightweight, optional warning instead of a strict default. Privacy tags and location checks stay. |

| D6 | Intake formats (v1) | Text, documents (PDF, DOCX, PPTX, MD, TXT), images, and voice. **No video and no links in v1.** To be revisited later. | Video and URL ingestion are deferred (marked in 4.1). Video publishing to YouTube/Instagram is deferred with them, since it needs the video file. v1 posting covers text and images (LinkedIn, Instagram image/carousel). |
| D7 | Language | English only. | Speech-to-text is configured for English. |
| D8 | Uptime | Machine will be on at posting times. | Scheduler can run in-process. Catch-up on startup stays as a safety net. |
| D9 | LLM provider | **Groq (groq.com) free tier**, via its OpenAI-compatible API. (Earlier drafts said "Grok"; the supplied key is a Groq key.) Not using paid Claude. Default model `openai/gpt-oss-120b`, chosen because `llama-3.3-70b-versatile` is not on this key. Speech-to-text is available on the same key (`whisper-large-v3-turbo`). No vision model is available on this key. | LLM access goes behind a provider-agnostic interface with a configurable slot (`LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL` in a git-ignored `.env`). Swapping models later is a config change. See notes below. |
| D10 | Platforms | LinkedIn, Instagram, YouTube only. | No other platforms in scope. |
| D11 | Budget | No spend concern. | Still track token usage per call in the ledger, in case free-tier limits are hit. |
| D12 | Approval | **No posting without approval, ever.** No auto-approve mode. | The auto-approve option in 4.10 is removed. The publish tool refuses any job without a valid approval token. |
| D13 | Success metric (now) | (1) Content is posted successfully. (2) What is posted is exactly what was approved. | Phase 4 acceptance criteria: post-publish verification compares the live post's text and media with the approved payload and flags any mismatch. Engagement metrics are secondary and stay in Phase 5. |
| D14 | Video (later) | Support both: upload a file into the tool, or point to a local file path. | Media model stores either a copied file or a path reference (with a checksum, so a changed or missing file blocks publishing). |

**LLM provider notes (Groq):**
- Groq's API is OpenAI-compatible, so one thin client with a configurable base URL covers it. The slot also works for xAI Grok or others.
- **To verify in Phase 0:** current free-tier availability, rate limits and model names (these change), whether the chosen model supports structured JSON output and tool calling, and whether it accepts images. If it can't read images, image intake falls back to a separate vision step or user-written descriptions.
- Smaller or free models are weaker at long, structured tasks. Mitigation: keep prompts narrow (one task per call), validate every output against a JSON schema with retry, and make plan items and drafts small.
- Speech-to-text: Groq hosts Whisper (`whisper-large-v3-turbo`) on the same key, used for audio file uploads. The mic button uses the browser's built-in English speech recognition.
- Data note: free tiers may allow the provider to use prompts for training. My CV and personal details would go to Groq, so check the data terms before uploading anything sensitive. The privacy tags (`private` facts are never sent to the model unless I allow it) become more important.
- Keep the API key out of the repo (`.env` in `.gitignore`).

**Local-hosting implications:**
- OAuth redirect URIs use `http://localhost:<port>/callback`. LinkedIn and Google accept this. Meta's app review and Instagram publishing may need an HTTPS redirect URI, so a local tunnel (for example, a Cloudflare tunnel or ngrok) may be needed just for the auth step.
- Instagram's Graph API publishing fetches media from a **public URL**. A local-only setup needs either a temporary tunnel, or a small public upload step (for example, a short-lived signed URL on object storage) at publish time. Decide in Phase 0.
- Scheduled posts only fire while the machine is on and the app is running. The scheduler should catch up on missed jobs at startup and warn instead of posting late without asking.
- Back up the local data store (profile, ledger, media). It is the only copy.

### Still open

None blocking. Items for later: video ingestion and publishing (D14), and which engagement metrics to track once D13 is reliably met.

---

## 13. Next Steps

1. Review and mark up this document (what to cut, what to add).
2. Answer the open questions in section 12 (even partially).
3. Run Phase 0: confirm API feasibility per platform.
4. Finalise the stack and scaffold the repo (backend, frontend, DB schema, ledger).
5. Build Phase 1.
