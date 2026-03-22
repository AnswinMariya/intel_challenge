# FaktCheckr — Automated Vernacular Fact-Checker

An automated fact-checking system built for English, Hindi (Devanagari), and Hinglish (code-mixed) text. It extracts factual claims from raw input, verifies them using a retrieval database and Groq AI fallback, and sends verdict alerts via Telegram.

---

## Table of Contents

1. [Project Overview](#project-overview)
2. [Pipeline](#pipeline)
3. [Quick Start](#quick-start)
4. [Environment Setup](#environment-setup)
5. [Web Interface](#web-interface)
6. [Running Tests](#running-tests)
7. [Project Structure](#project-structure)
8. [Known Limitations](#known-limitations)
9. [Troubleshooting](#troubleshooting)
10. [Upgrading the Knowledge Base](#upgrading-the-knowledge-base)
11. [Tech Stack](#tech-stack)

---

## Project Overview

FaktCheckr is a microservices-based fact-checking system designed for vernacular and code-mixed text commonly found in Indian social media. It accepts any free-form text, extracts verifiable claims from it, and returns a verdict of `TRUE`, `FALSE`, `MISLEADING`, or `UNVERIFIED` for each claim along with a confidence score and explanation.

The system is built retrieval-first — a local FAISS vector database is checked before any external API is called. This keeps it fast, cost-free, and offline-capable for known claims. When retrieval has no confident match, the system falls back to Groq's Llama 3.3 70B model, which has genuine world knowledge and can reason about history, science, health, and current events up to its knowledge cutoff.

### Design decisions

| Decision | Rationale |
|----------|-----------|
| Retrieval-first | Fast and deterministic for known claims; no API call needed |
| TF-IDF + FAISS | Lightweight, runs on CPU, no GPU required |
| Groq / Llama 3.3 70B fallback | Full world knowledge model; 14,400 free requests/day with no daily hard cap issues |
| Microservices | Each component is independently scalable and replaceable |
| Secrets via environment variables | No credentials hardcoded anywhere in the codebase |

---

## Pipeline

Input text passes through the following stages:

```
Input text
    │
    ▼
[1] Claim Extraction        Extract individual factual claims, detect language
    │
    ▼
[2] Normalization           Lowercase, remove stopwords, strip URLs
    │
    ▼
[3] FAISS Retrieval         TF-IDF vector search against 31 verified claims
    │
    ├── High similarity (≥0.65)  →  Use database verdict directly
    ├── Medium similarity         →  Use database verdict at reduced confidence
    └── Low / no match            →  Groq + FactCheck.org fallback (parallel)
                                          │
                                          ├── Both agree     → high confidence
                                          ├── Only Groq      → medium confidence
                                          └── Neither        → UNVERIFIED
    │
    ▼
[4] Verdict output          TRUE / FALSE / MISLEADING / UNVERIFIED
    │
    ▼
[5] Notification            Telegram alert with verdict, confidence, and source
```

---

## Quick Start

**Requirements:** Docker and Docker Compose.

**Step 1 — Configure secrets**

```bash
cp secrets/.env.example secrets/.env
```

Edit `secrets/.env` with your values:

```env
GROQ_API_KEY=gsk_your_key_here
TELEGRAM_BOT_TOKEN=your_token_here
TELEGRAM_CHAT_ID=your_chat_id_here
ENABLE_TELEGRAM=true
```

Get a free Groq API key at https://console.groq.com — no credit card required.

> Without `GROQ_API_KEY` the system still works using FAISS retrieval only. Claims not in the local database will return `UNVERIFIED`.

**Step 2 — Build and run**

```bash
docker-compose up --build
```

All five services start automatically. Wait until you see `Application startup complete` from each service (~30–60 seconds).

**Step 3 — Verify a claim**

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "COVID-19 vaccine causes autism in children"}'
```

Or open the web interface at **http://localhost:8000/ui**

---

## Environment Setup

All secrets are stored in `secrets/.env`. This file is gitignored and should never be committed.

### Groq AI (required for AI fallback)

| Variable | Description |
|----------|-------------|
| `GROQ_API_KEY` | Get a free key at https://console.groq.com |

### Telegram notifications (optional)

| Variable | Description |
|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | From @BotFather on Telegram |
| `TELEGRAM_CHAT_ID` | Your chat or group ID |
| `ENABLE_TELEGRAM` | Set to `true` to activate |

To get a bot token: open Telegram, message @BotFather, send `/newbot`, follow the prompts. To get your chat ID, send a message to your bot then visit `https://api.telegram.org/bot<TOKEN>/getUpdates` and look for `"chat": {"id": ...}`.

### Email notifications (optional)

| Variable | Description |
|----------|-------------|
| `EMAIL_USERNAME` | SMTP username |
| `EMAIL_PASSWORD` | App password (not your main account password) |
| `EMAIL_TO` | Recipient address |
| `ENABLE_EMAIL` | Set to `true` to activate |

### Redis cache (optional)

Redis is included in the Docker Compose setup and provides claim deduplication. It runs automatically. Set `ENABLE_REDIS_CACHE=true` in `secrets/.env` to activate it.

---

## Web Interface

A browser-based UI is available at **http://localhost:8000/ui** once the services are running.

It supports typing or pasting any claim or news headline, displays the verdict with a confidence bar and per-claim breakdown, shows whether the result came from the local database or Groq AI, and keeps a history of recent checks in the browser.

To make the UI available, ensure the `frontend/` folder is mounted in `docker-compose.yaml` under the `api-gateway` service:

```yaml
volumes:
  - ./frontend:/frontend:ro
```

---

## Running Tests

### Unit tests (no Docker required)

```bash
python test_units.py
```

Runs 41 tests covering the Groq response parser, FactCheck.org verdict inference, combination logic, disabled-state handling, and model config assertions. No network access or API keys needed.

### End-to-end tests (requires running services)

```bash
pip install httpx
python test_e2e.py
```

Flags:

```bash
python test_e2e.py --list          # show all 13 test cases
python test_e2e.py --test 6        # run a single test by number
python test_e2e.py --verbose       # print full JSON responses
python test_e2e.py --notify        # enable Telegram alerts during tests
```

### Service health checks

```bash
curl http://localhost:8000/health   # all services
curl http://localhost:8003/health   # verification service (shows groq_enabled)
```

### Metrics

```bash
curl http://localhost:8000/metrics | python -m json.tool
```

Shows per-session counts for retrieval hits, AI fallbacks, FactCheck.org hits, verdict distribution, and average latency per service.

---

## Project Structure

```
faktcheckr/
├── docker-compose.yaml
├── test_e2e.py                      # End-to-end tests (13 cases)
├── test_units.py                    # Unit tests (41 cases, no Docker needed)
├── README.md
│
├── frontend/
│   └── index.html                   # Web UI (served at /ui)
│
├── secrets/
│   ├── .env                         # Your secrets — never commit this
│   └── .env.example                 # Template
│
├── data/
│   └── sample_claims.json           # 31 pre-verified claims (knowledge base)
│
├── services/
│   ├── api_gateway/                 # Port 8000 — public entry point
│   ├── claim_service/               # Port 8001 — extraction and normalization
│   ├── retrieval_service/           # Port 8002 — FAISS vector search
│   ├── verification_service/        # Port 8003 — pipeline orchestrator
│   │   ├── ai_verifier.py           # Groq Llama 3.3 70B integration
│   │   ├── factcheck_scraper.py     # FactCheck.org scraper
│   │   └── scorer.py                # Confidence scoring logic
│   ├── notification_service/        # Port 8004 — Telegram and Email
│   ├── knowledge_graph/             # Placeholder — Neo4j integration
│   ├── bias_detection/              # Placeholder — political lean scoring
│   ├── multimodal/                  # Placeholder — image/video/audio
│   └── whatsapp_integration/        # Placeholder — WhatsApp bot
│
├── n8n/
│   └── faktcheckr_workflow.json     # Optional n8n automation workflow
│
└── k8s/
    └── manifests.yaml               # Kubernetes starter templates
```

---

## Known Limitations

**Current events.** Groq's knowledge has a cutoff date (early 2024). Claims about recent or breaking news will return `UNVERIFIED`. This is correct behaviour — the system is designed for fact-checking viral misinformation, not live news. Add verified facts to `data/sample_claims.json` once they are confirmed.

**TF-IDF keyword matching.** The FAISS retrieval uses TF-IDF, which counts word overlap rather than understanding meaning. "WWII" and "world war two" are treated as completely different tokens. Claims phrased differently from entries in the database will miss retrieval and be escalated to Groq. The long-term fix is replacing TF-IDF with a semantic embedding model such as `sentence-transformers/all-MiniLM-L6-v2`.

**FactCheck.org coverage.** FactCheck.org focuses on US political and health misinformation. It will return no results for most Indian-specific claims, non-English claims, or recent events. When this happens, the Groq verdict is used alone at 0.85× confidence.

---

## Troubleshooting

**Services fail to start**

```bash
docker-compose down -v
docker-compose up --build
docker-compose logs verification-service
```

**Groq AI not working**

Check the key is set and valid:
```bash
grep GROQ_API_KEY secrets/.env
curl http://localhost:8003/health
# Look for "groq_enabled": true
docker-compose logs verification-service | grep Groq
```
Get a free key at https://console.groq.com if you do not have one.

**Groq rate limit (429)**

The system handles this automatically. It reads the `retry-after` header and waits before retrying, up to 3 times. If all retries fail the claim returns `UNVERIFIED`. The free tier allows 30 requests/minute and 14,400/day.

**Telegram not sending**

```bash
curl https://api.telegram.org/bot<TOKEN>/getMe    # verify token
curl -X POST http://localhost:8004/test/telegram  # send test message
```

**Port conflict**

Change the host port in `docker-compose.yaml`. For example, change `"8000:8000"` to `"9000:8000"` to expose the gateway on port 9000.

**Out of memory**

The retrieval service requires approximately 500 MB RAM for the FAISS index. If memory is constrained, it falls back to pure-Python cosine similarity automatically.

---

## Upgrading the Knowledge Base

Add entries to `data/sample_claims.json` using this format:

```json
{
  "id": "claim_032",
  "claim": "Your claim text here",
  "normalized": "your claim text here",
  "label": "TRUE",
  "confidence": 0.95,
  "source": "Source name or URL",
  "explanation": "One sentence explaining why this verdict is correct.",
  "tags": ["topic", "category"]
}
```

Then restart the retrieval service to reload the index:

```bash
docker-compose restart retrieval-service
```

No rebuild is required.

---

## Tech Stack

| Component | Technology |
|-----------|------------|
| API framework | FastAPI + Uvicorn |
| Vector search | FAISS (CPU) + TF-IDF |
| AI fallback | Groq — Llama 3.3 70B Versatile |
| External fact-check | FactCheck.org via requests + BeautifulSoup4 |
| Caching | Redis (optional) / in-memory fallback |
| Notifications | Telegram Bot API, SMTP |
| Containerization | Docker + Docker Compose |
| Language | Python 3.11 |

---

## License

MIT License. See LICENSE file for details.
