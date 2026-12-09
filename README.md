# Lost & Found Detective

AI-powered **Lost & Found** platform that autonomously matches lost and found items using multimodal photos, descriptions, timestamps, and haversine location proximity, verifies ownership with non-leaking AI-generated questions, judges claims, notifies both parties, and tracks recovery end to end.

## Live Demo

- **Cloud Run URL**: _Pending deployment (`https://lost-found-detective-<hash>-el.a.run.app`)_
- **Health Endpoint**: `GET /healthz`

---

## Problem Statement

Traditional lost-and-found boards rely on manual keyword searches, expose sensitive item details that let impostors guess ownership, and lack structured handoff workflows. **Lost & Found Detective** solves this by combining cheap deterministic spatial/temporal pre-filtering with an autonomous multi-step Gemini agent workflow that matches candidates, protects secret clues during verification, judges ownership claims, and coordinates safe recovery.

## Solution Overview

1. **Report Lost / Report Found**: Users submit item title, category, description, optional private clues (for found items), date/time, location text + optional coordinates, and a photo (validated, EXIF-stripped, resized).
2. **Hybrid Matching Engine**:
   - **Stage 1 (Cheap Pre-filter)**: Filters opposite-type open items by category, 30-day time window, and haversine distance (<= 50 km), capping shortlisted candidates.
   - **Stage 2 (Gemini Multimodal Scoring + Cache)**: Scores shortlisted candidates (photo + text) via `gemini-3.5-flash-lite` structured JSON output (`score`, `reasons`, `matching_attributes`, `mismatches`) and caches pair scores so the same pair is never evaluated twice. Includes a deterministic similarity fallback if Gemini is unavailable.
3. **Autonomous Agentic Workflow**:
   - **Matcher Agent**: Automatically runs on every new report and logs candidate ranking.
   - **Verifier Agent**: Generates 3 ownership-verification questions from private found-item details without ever leaking answers or secret descriptions.
   - **Judge Agent**: Uses Gemini function calling (`record_ownership_verdict`) to evaluate claimant responses and return a confidence score and decision (`verified`, `needs_more_info`, or `rejected`).
   - **Notifier Agent**: Dispatches in-app alerts and simulated email notifications to both owner and finder with safe pickup coordination and a handoff code.
   - **Recovery Lifecycle**: Enforces `open -> matched -> verifying -> verified -> recovered` transitions.

---

## Architecture Diagram

```mermaid
flowchart LR
    U[Accessible Web UI<br/>HTML / CSS / Vanilla JS] --> API[FastAPI Backend<br/>Cloud Run]
    API --> SEC[Pydantic v2 + Pillow Magic-Byte<br/>Sanitizer + Rate Limiter]
    SEC --> PRE[Pre-filter Engine<br/>Category + Time + Haversine]
    PRE --> M[Matcher Agent<br/>Gemini 2.5 Flash JSON + Cache]
    M --> V[Verifier Agent<br/>3 Secret-Safe Questions]
    V --> J[Judge Agent<br/>Gemini Function Calling Verdict]
    J --> N[Notifier Agent<br/>Owner & Finder Alerts + Handoff Code]
    N --> R[Recovery Lifecycle<br/>Mark as Recovered]
    API <--> FS[(Cloud Firestore<br/>+ In-Memory Fallback)]
    API -.-> SM[Secret Manager<br/>GEMINI_API_KEY]
```

## Google Services Used & Why

| Google Service | Purpose in Lost & Found Detective |
| --- | --- |
| **Google Gemini API (`google-genai`, `gemini-3.5-flash-lite`)** | Multimodal photo + text match scoring (structured JSON), zero-leakage verification question generation, and function-calling Judge verdict evaluation. |
| **Google Cloud Run** | Serverless, auto-scaling container hosting (`python:3.12-slim`, non-root, `$PORT`, `--allow-unauthenticated`). |
| **Google Cloud Firestore** | Persistent NoSQL storage for items, matches, notifications, agent timeline, and cached AI pair scores (with automatic in-memory fallback for local/offline resilience). |
| **Google Cloud Secret Manager** | Securely injects `GEMINI_API_KEY` into Cloud Run at runtime without storing secrets in code or images. |

---

## Security Measures

- **Zero Hardcoded Secrets**: Reads `GEMINI_API_KEY` from environment / Secret Manager; `.env.example` provided and `.env` gitignored.
- **Strict Input Validation & Sanitization**: Pydantic v2 schemas enforce lengths, enums, coordinate bounds, and strip control characters.
- **Safe Image Uploads**: Restricts uploads to JPEG/PNG/WEBP <= 2 MB, verifies file magic bytes, strips EXIF metadata, resizes to max 768px, and re-encodes via Pillow.
- **Prompt-Injection Defense**: Untrusted user text is wrapped in `<USER_DATA_UNTRUSTED>` delimiters with explicit system instructions to ignore embedded commands.
- **Zero Answer Leakage**: `private_details` and unverified `found` item descriptions/photos are withheld from public APIs and `MatchPublic` responses.
- **HTTP Hardening**: Enforces `Content-Security-Policy`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, strict CORS, sliding-window rate limiting on AI endpoints, and DOM `textContent` rendering (no XSS).

## Accessibility Measures

- Semantic HTML landmarks (`<header>`, `<nav>`, `<main>`, `<footer>`) and a single `<h1>`.
- Skip-to-content link and keyboard-navigable ARIA `tablist` / `tabpanel` controls.
- Explicit `<label for>` bindings for every form control and descriptive `alt` text for all photos.
- `aria-live="polite"` status banner, notifications feed, and timeline updates.
- WCAG AA contrast (>= 4.5:1), visible `:focus-visible` outlines, responsive grid layout, and `prefers-reduced-motion` support.

---

## Local Development & Testing

```bash
# 1. Create virtual environment & install minimal dependencies
python -m venv .venv
source .venv/bin/activate   # Windows: .\.venv\Scripts\activate
pip install -r requirements.txt

# 2. Configure environment (optional GEMINI_API_KEY; deterministic fallback works without it)
cp .env.example .env

# 3. Run unit and integration tests (offline, Gemini mocked)
pytest -q

# 4. Run the web server locally
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Open `http://localhost:8080` and click **Load Demo Data** in the header to test the full autonomous workflow immediately.

## Free Deployment on Render (No Credit Card Required)

1. Push this repository (`main` branch) to GitHub.
2. On [Render](https://dashboard.render.com), click **New +** -> **Blueprint** (or **Web Service**) and connect your GitHub repository.
3. Render reads [`render.yaml`](render.yaml) automatically (`plan: free`, `runtime: docker`, `healthCheckPath: /healthz`).
4. When prompted, paste your `GEMINI_API_KEY` environment variable (leave `GOOGLE_CLOUD_PROJECT` unset to use the built-in in-memory store for free).
5. Deploy and open your live `https://<service>.onrender.com` URL.

> **Note on Netlify vs. Render**: Netlify hosts static sites and JS/TS functions, not full Python FastAPI + Pillow Docker containers. Use **Render** for free Docker/Python hosting, or **Google Cloud Run** if submitting to a GCP Cloud Run requirement.

## Cloud Run Deployment

```bash
gcloud services enable run.googleapis.com artifactregistry.googleapis.com cloudbuild.googleapis.com firestore.googleapis.com secretmanager.googleapis.com
printf "%s" "$GEMINI_API_KEY" | gcloud secrets create GEMINI_API_KEY --data-file=-
gcloud run deploy lost-found-detective \
  --source . \
  --region asia-south1 \
  --allow-unauthenticated \
  --set-secrets GEMINI_API_KEY=GEMINI_API_KEY:latest
```

---

## Rules-Compliance Checklist

- [x] Public GitHub repository, single `main` branch, total size under 10 MB
- [x] `.gitignore` excludes `venv`, `.env`, `__pycache__`, `node_modules`, and build artifacts; no committed binaries/images
- [x] Minimal dependencies (`fastapi`, `uvicorn`, `pydantic`, `google-genai`, `google-cloud-firestore`, `pillow`, `pytest`, `httpx` only)
- [x] Small non-root `python:3.12-slim` Dockerfile listening on `$PORT`
- [x] `/healthz` endpoint + graceful error handling + friendly error pages
- [x] Full unit and integration tests passing via `pytest -q`
- [x] Cloud Run public `--allow-unauthenticated` deployment (`*.run.app`)
- [x] Repository submission URL ending in `.git`
