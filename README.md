# Lost & Found Detective

## 1. Chosen Vertical ("The Lost & Found Detective") & Target Persona
**Vertical:** The Lost & Found Detective  
**Target Persona:** University students, staff, and campus security seeking a fast, secure, and accessible way to recover lost items or return found property on campus.

## 2. Approach & Agentic Logic
This platform uses a modular agentic pipeline:
- **IntakeAgent:** Extracts tags, analyzes images, sanitizes input.
- **MatcherAgent:** Scores Lost vs. Found items (Description/Tags 40%, Image 20%, Location 20%, Timestamp 20%).
- **VerifierAgent:** Generates targeted ownership questions (never leaks answers), evaluates responses, enforces 3-attempt lockout.
- **RecoveryAgent:** Issues unique handover code, notifies both parties, recommends safe campus handover point, masks contact info until verified.
- **Orchestrator:** Logs every agent step in a live "Agent Activity Trace" for transparency.

**Gemini + Deterministic Fallback:**
- If `GEMINI_API_KEY` is set, Google Gemini Vision is used for advanced image/attribute extraction.
- If not, a deterministic local engine (NLP similarity, color/hash, spatio-temporal scoring, rule-based Q&A) powers all features.
- Optional Gemini setup: copy `.env.example` to `.env` and set `GEMINI_API_KEY`; local mode needs no key.

```
 Gemini Vision (optional, configured key) ----+
                             v
 Local deterministic fallback -----------> IntakeAgent
                             |
                             v
                         MatcherAgent
                 Description/tags 40% | Image 20%
                 Location 20%       | Time 20%
                             |
                             v
                         VerifierAgent
                      Private-clue Q&A
                      3 attempt maximum
                             |
                             v
                         RecoveryAgent
                    One-time pickup code
```

## 3. How the Solution Works
### Setup & Run (4 commands)
```sh
python -m venv .venv
.venv/Scripts/activate  # (or source .venv/bin/activate on Mac/Linux)
pip install -r requirements.txt
python app.py
```

### Demo Walkthrough Script
1. Open [http://localhost:5000](http://localhost:5000) in your browser.
2. Explore pre-seeded Lost & Found items (with SVG image placeholders).
3. Report a new lost/found item; preview an image thumbnail and provide the private detail only for a found item.
4. Open Potential Matches and select a ranked lost/found pair to trigger ownership verification.
5. Answer the private-clue questions (3 attempts max). A verified owner receives a one-time handover code and safe pickup location.
6. Confirm the pickup with the code; the pair moves to RECOVERED. Follow the "Agent Activity Trace" as each agent acts.

### Run All Tests
```sh
pytest -v
```

The dashboard summary is available as JSON from `GET /api/stats` (`total_lost`, `total_found`, `active_matches`, `verified`, `recovered`, and `ai_mode`).

## 4. Assumptions Made & Future Scope
- Assumes campus zones are static and safe for handover.
- No user authentication (privacy by design: no contact info exposed until verified).
- Gemini API is optional; all features work locally.
- Future: Add SMS/email notifications, admin dashboard, multi-language support, and advanced ML matching.

## 5. Architecture & Evaluation Highlights
- **4-Agent Pipeline Mapping:**
  - `IntakeAgent` ([agents/intake_agent.py](agents/intake_agent.py)): Sanitizes inputs against XSS, extracts tags (with optional Gemini Vision), normalizes text tokens, and precomputes Pillow visual fingerprints (dominant color bucket, 64-bit average perceptual hash, and compact feature vector).
  - `MatcherAgent` ([agents/matcher_agent.py](agents/matcher_agent.py)): Scores Lost vs. Found items purely from stored features without reopening image files (40% description/tags, 20% visual similarity via RGB distance + Hamming perceptual hash, 20% campus zone proximity, 20% timestamp plausibility) and skips `RECOVERED` items.
  - `VerifierAgent` ([agents/verifier_agent.py](agents/verifier_agent.py)): Generates non-leaking private-clue questions, evaluates answers with token matching, and enforces 3-attempt lockout.
  - `RecoveryAgent` ([agents/recovery_agent.py](agents/recovery_agent.py)): Issues cryptographically random one-time handover codes (`LFD-XXXX`), selects supervised campus pickup points, and logs redacted notifications without exposing contact details.
  - `Orchestrator` ([agents/orchestrator.py](agents/orchestrator.py)): Coordinates agent execution and records bounded traces in `agent_logs` and `notifications`.
- **Database Indexing & Caching:**
  - [database.py](database.py): Request-scoped SQLite connection reuse via Flask `g` + `@app.teardown_appcontext`, `PRAGMA foreign_keys = ON`, `PRAGMA journal_mode = WAL` (file-backed DBs), composite indexes on `items(item_type, status)`, `items(created_at DESC)`, `matches(lost_item_id, found_item_id)`, `matches(status, score DESC)`, `agent_logs(created_at DESC)`, and `notifications(created_at DESC)`.
  - [app.py](app.py) & [static/js/app.js](static/js/app.js): SQL `JOIN` match queries, single-query SQL aggregate stats, `Cache-Control` / `SEND_FILE_MAX_AGE_DEFAULT` static caching, and consolidated `/api/dashboard` polling.
- **Security & Configuration:**
  - [config.py](config.py): Typed constants and Enums (`ItemType`, `ItemStatus`, `VerificationStatus`), Vercel `/tmp` read-only fallback (`VERCEL` env), no hardcoded secrets, parameterized SQL, strict Pillow upload verification, and hidden details/contact masking.
- **Accessibility & Testing:**
  - Semantic HTML5, ARIA tab/dialog/progressbar roles, visible focus, high contrast, and comprehensive `pytest` coverage across security, matching, visual fingerprinting, indexing/stats, and recovery workflows.
