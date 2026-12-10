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

## 5. Evaluation Highlights
- **Security:** No API keys or secrets in repo; `.env` ignored; XSS-sanitized; hidden details/contact never exposed; strict file validation; parameterized SQL.
- **Efficiency:** Minimal dependencies; SQLite; <1MB repo; instant demo with seeded data; no heavy folders.
- **Accessibility:** Semantic HTML5, ARIA, visible focus, keyboard navigation, high contrast, WCAG 2.1 AA.
- **Testing:** 18 pytest checks cover the eight-item seed profile, matcher scoring, impossible timestamps, question privacy, attempt lockout, invalid and oversized images, malformed payloads, public data privacy, and full recovery.
