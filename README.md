# 🔎 FaktCheckr – Automated Vernacular Fact-Checker

> **Retrieval-first + AI-powered fact-checking system (v3).**
> Supports English, Hindi (Devanagari), and Hinglish (code-mixed) text.
> Verifies claims using FAISS vector search → HuggingFace NLI fallback → FactCheck.org.
> Sends Telegram and Email alerts.

---

## 🆕 What's New

| Version | Feature | Detail |
|---------|---------|--------|
| v2 | **AI fallback** | When FAISS retrieval has no confident match, AI verifies the claim |
| v2 | **FactCheck.org integration** | Parallel web search on FactCheck.org for additional evidence |
| v2 | **Smarter combination** | Both sources run in parallel; agreement boosts confidence |
| v2 | **New response fields** | `enhanced_sources`, `factcheck_url` in every verdict |
| v2 | **Upgraded Telegram alerts** | Now shows AI source attribution and FactCheck.org links |
| v2 | **Unit test suite** | `test_units.py` – 39 tests, no network/API keys needed |
| v2 | **Upgraded E2E test suite** | `test_e2e.py` – covers both retrieval and AI fallback paths |
| **v4** | **🆕 Groq/Llama 3.3 70B** | Replaced HuggingFace BART-MNLI (NLI-only) with full knowledge model |
| **v4** | **🆕 Auto-retry on 429** | Reads `retry-after` header on Groq 429, retries up to 3× automatically |
| **v4** | **🆕 31-claim database** | Knowledge base expanded to 31 verified claims (added WW2 history) |
| **v4** | **🆕 14,400 req/day** | Groq free tier: 14,400 req/day, 30 req/min — far more than Gemini (20/day) |

---

## 📋 Table of Contents

1. [Project Overview](#-project-overview)
2. [Architecture](#-architecture)
3. [Pipeline Flow](#-pipeline-flow)
4. [Quick Start](#-quick-start)
5. [Environment Setup](#-environment-setup)
6. [API Reference](#-api-reference)
7. [Example Requests & Outputs](#-example-requests--outputs)
8. [Telegram Bot Setup](#-telegram-bot-setup)
9. [Running Tests](#-running-tests)
10. [Project Structure](#-project-structure)
11. [Tier 3 Placeholders](#-tier-3-placeholders)
12. [Troubleshooting](#-troubleshooting)

---

## 🧠 Project Overview

**FaktCheckr** is an automated fact-checking system designed for vernacular and code-mixed text commonly found in Indian social media. It:

- **Extracts** factual claims from raw text (including Hindi + English mixed)
- **Normalizes** claims for consistent vector matching
- **Retrieves** similar verified claims from a FAISS-indexed knowledge base
- **Scores** a verdict: `TRUE` / `FALSE` / `MISLEADING` / `UNVERIFIED`
- **Notifies** via Telegram (and optionally Email)

### Key Design Decisions

| Decision | Rationale |
|----------|-----------|
| Retrieval-first (no LLM required) | Fast, deterministic, works offline |
| TF-IDF + FAISS | Lightweight, no GPU needed, upgradeable |
| HuggingFace NLI fallback | Zero-shot classification — no daily quota, auto-retry on rate limits |
| Microservices | Independent scaling, easy to swap components |
| No hardcoded secrets | All credentials in `/secrets/.env` |

---

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    API Gateway :8000                     │
│         (single public entry point + /metrics)           │
└──────────────┬──────────────────────────────────────────┘
               │
               ▼
┌──────────────────────────┐
│   Verification Service   │  :8003  (orchestrator)
│   • Calls Claim Service  │
│   • Calls Retrieval Svc  │
│   • Scores confidence    │
│   • Calls Notification   │
└──┬───────────────────┬───┘
   │                   │
   ▼                   ▼
┌──────────────┐  ┌──────────────────┐
│ Claim Service│  │ Retrieval Service │
│   :8001      │  │      :8002        │
│              │  │                   │
│ • Extract    │  │ • FAISS index     │
│ • Normalize  │  │ • TF-IDF embed    │
│ • Cache      │  │ • Similarity srch │
│   (Redis)    │  │ • sample_claims   │
└──────────────┘  └──────────────────┘
                           ▲
                    ┌──────┘
                    │  data/sample_claims.json
                    │  (15 pre-verified claims)

┌──────────────────────────┐
│  Notification Service    │  :8004
│  • Telegram Bot          │
│  • Email (SMTP)          │
└──────────────────────────┘

┌──────────────┐
│    Redis     │  :6379  (optional claim cache)
└──────────────┘
```

---

## 🔄 Pipeline Flow

```
User Input (text/social post)
        │
        ▼
[1] POST /verify  →  API Gateway (:8000)
        │
        ▼
[2] Claim Extraction  (claim-service:8001)
    • Split into sentences
    • Score each sentence for "claim-ness"
    • Detect language (EN / HI / auto)
        │
        ▼
[3] Normalization  (claim-service:8001)
    • Lowercase, remove stopwords
    • Expand contractions
    • Strip URLs and special chars
        │
        ▼
[4] Vector Retrieval  (retrieval-service:8002)
    • TF-IDF encode normalized claim
    • FAISS nearest-neighbour search
    • Return top-3 matching known claims
        │
        ▼
[5] Confidence Scoring  (verification-service:8003)
    • High sim (≥0.65) → adopt DB verdict  ──────────────────────► [8]
    • Medium   (0.40–0.64) → reduced confidence ─────────────────► [8]
    • Low / UNVERIFIED (< 0.35) ─────────────────────────────────► [6]
        │
        ▼  (fallback only – runs in parallel)
[6] AI + FactCheck.org Fallback
    ├── Groq Llama 3.3 70B  →  VERDICT / CONFIDENCE / EXPLANATION
    └── FactCheck.org  →  title / summary / verdict signals
        │
        ▼
[7] Combination Logic
    • Both sources agree  → high confidence (avg + 0.10, max 0.95)
    • Only AI resolves    → medium confidence (score × 0.85)
    • Only FC resolves    → medium confidence (score × 0.85)
    • Neither resolves    → UNVERIFIED / 0.0
        │
        ▼
[8] Verdict: TRUE / FALSE / MISLEADING / UNVERIFIED
    + enhanced_sources: ["Groq (llama-3.3-70b-versatile)", "FactCheck.org"]
    + factcheck_url: "https://www.factcheck.org/..."
        │
        ▼
[9] Telegram / Email Notification  (notification-service:8004)
    • Verdict, confidence, explanation
    • AI source attribution
    • FactCheck.org article link (if found)
        │
        ▼
[10] JSON Response to caller
```

---

## 🚀 Quick Start

### Prerequisites

- Docker + Docker Compose installed
- (Optional) Telegram Bot token for notifications

### Step 1 – Clone / download the project

```bash
git clone https://github.com/yourname/faktcheckr.git
cd faktcheckr
```

### Step 2 – Configure secrets

```bash
cp secrets/.env.example secrets/.env
```

Edit `secrets/.env`. Minimum viable config:

```env
# Telegram alerts (optional but recommended)
TELEGRAM_BOT_TOKEN=1234567890:ABCdefGHIjklMNOpqrSTUvwxYZ
TELEGRAM_CHAT_ID=-1001234567890
ENABLE_TELEGRAM=true

# AI fallback – get free key at https://console.groq.com
GROQ_API_KEY=gsk_your_key_here
```

> **Without `GROQ_API_KEY`:** The system still works fully using FAISS retrieval.
> Claims not in the local database will return `UNVERIFIED` instead of using Groq.

### Step 3 – Build and run

```bash
docker-compose up --build
```

Wait for all services to be healthy (~30–60 seconds). You'll see:

```
faktcheckr-gateway       | INFO: Application startup complete.
faktcheckr-verification  | INFO: Application startup complete.
faktcheckr-retrieval     | INFO: TF-IDF fitted on 15 docs, vocab size=...
faktcheckr-claim         | INFO: ClaimExtractor initialized (rule-based mode)
```

### Step 4 – Test it!

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "COVID-19 vaccine causes autism in children"}'
```

Or open the interactive docs: **http://localhost:8000/docs**

---

## 🔐 Environment Setup

All secrets live in `/secrets/.env`. **Never commit this file.**

```
faktcheckr/
  secrets/
    .env          ← your actual secrets (gitignored)
    .env.example  ← template (safe to commit)
```

### Required for Telegram

| Variable | Description |
|----------|-------------|
| `TELEGRAM_BOT_TOKEN` | From @BotFather on Telegram |
| `TELEGRAM_CHAT_ID` | Your chat/group/channel ID |
| `ENABLE_TELEGRAM` | Set to `true` to activate |

### Required for AI Fallback (v2)

| Variable | Description |
|----------|-------------|
| `GROQ_API_KEY` | Groq API key — [get it free here](https://console.groq.com) (no credit card needed) |

> Without this key the system falls back gracefully: FAISS retrieval still works,
> unknown claims return `UNVERIFIED` instead of being escalated to Groq.

### Optional – Email

| Variable | Description |
|----------|-------------|
| `EMAIL_USERNAME` | SMTP username (e.g. Gmail address) |
| `EMAIL_PASSWORD` | App password (not your main password) |
| `EMAIL_TO` | Recipient address |
| `ENABLE_EMAIL` | Set to `true` to activate |

### Optional – Redis Cache

| Variable | Default |
|----------|---------|
| `REDIS_HOST` | `redis` (Docker service name) |
| `REDIS_PORT` | `6379` |
| `ENABLE_REDIS_CACHE` | `false` |

---

## 📡 API Reference

All endpoints are accessible via the **API Gateway on port 8000**.

### `POST /verify` – Main endpoint

Verify claims in any text.

**Request:**
```json
{
  "text": "Your text containing claims to verify",
  "language": "auto",
  "notify": true
}
```

**Response:**
```json
{
  "request_id": "abc123...",
  "input_text": "Your text...",
  "verdicts": [
    {
      "claim_id": "uuid",
      "raw_claim": "COVID-19 vaccine causes autism",
      "normalized_claim": "covid vaccine causes autism",
      "verdict": "FALSE",
      "confidence": 0.891,
      "explanation": "Extensive scientific research has found no link...",
      "source": "WHO, CDC, Lancet Medical Journal",
      "matched_claim": "COVID-19 vaccine causes autism in children",
      "similarity_score": 0.9112,
      "language_detected": "en",
      "enhanced_sources": ["Groq (llama-3.3-70b-versatile)", "FactCheck.org"],
      "factcheck_url": "https://www.factcheck.org/2021/08/..."
    }
  ],
  "overall_verdict": "FALSE",
  "overall_confidence": 0.891,
  "processing_time_ms": 45.3,
  "notified": true
}
```

> `enhanced_sources` is populated only when the AI fallback path fires.
> `factcheck_url` is populated only when FactCheck.org finds a matching article.

### `GET /health` – Health check

Returns status of all services.

### `GET /metrics` – Aggregated metrics

Returns request counts, latency stats, verdict distribution from all services.

### `GET /index/stats` – Knowledge base info

Returns number of indexed claims and list of all claims.

---

## 📝 Example Requests & Outputs

### Example 1 – False health claim

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "5G towers spread coronavirus"}'
```

```json
{
  "overall_verdict": "FALSE",
  "overall_confidence": 0.934,
  "verdicts": [{
    "verdict": "FALSE",
    "confidence": 0.934,
    "explanation": "Viruses cannot travel on radio waves...",
    "source": "WHO, ICNIRP"
  }]
}
```

### Example 2 – True fact

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "India achieved independence on 15 August 1947"}'
```

```json
{
  "overall_verdict": "TRUE",
  "overall_confidence": 0.98,
  "verdicts": [{
    "verdict": "TRUE",
    "confidence": 0.98,
    "explanation": "India formally gained independence from British rule on 15 August 1947...",
    "source": "Indian Independence Act 1947, British Parliament"
  }]
}
```

### Example 3 – Hinglish (code-mixed)

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "5G towers se coronavirus failta hai aur log beemar ho rahe hain"}'
```

```json
{
  "overall_verdict": "FALSE",
  "verdicts": [{
    "language_detected": "hi",
    "verdict": "FALSE",
    "explanation": "Viruses cannot travel on radio waves..."
  }]
}
```

### Example 4 – Multi-claim text

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "COVID vaccine causes autism. Moon landing was faked by NASA."}'
```

Returns **two separate verdicts**, one per claim.

### Example 5 – AI fallback (claim not in local database)

```bash
curl -X POST http://localhost:8000/verify \
  -H "Content-Type: application/json" \
  -d '{"text": "Drinking hot water with lemon cures diabetes permanently"}'
```

```json
{
  "overall_verdict": "FALSE",
  "overall_confidence": 0.722,
  "verdicts": [{
    "verdict": "FALSE",
    "confidence": 0.722,
    "explanation": "[AI only] Groq Llama 3.3: No scientific evidence supports lemon water curing diabetes.",
    "source": "Groq (llama-3.3-70b-versatile)",
    "similarity_score": 0.0,
    "enhanced_sources": ["Groq (llama-3.3-70b-versatile)"],
    "factcheck_url": null
  }]
}
```

> ℹ️ `similarity_score: 0.0` means FAISS had no match → Groq Llama 3.3 was used as fallback.

---

## 🤖 Telegram Bot Setup

1. Open Telegram, search for **@BotFather**
2. Send `/newbot`, follow prompts, copy the **bot token**
3. Start a chat with your bot (or add to a group)
4. Get your **Chat ID**:
   - For personal chat: message `https://api.telegram.org/bot<TOKEN>/getUpdates`
   - Look for `"chat": {"id": ...}` in the response
5. Set in `secrets/.env`:
   ```
   TELEGRAM_BOT_TOKEN=your_token_here
   TELEGRAM_CHAT_ID=your_chat_id_here
   ENABLE_TELEGRAM=true
   ```
6. Test: `curl -X POST http://localhost:8004/test/telegram`

### Sample Telegram Alert (v2 – with AI fallback)

```
🔎 FaktCheckr – Fact-Check Report
📋 Request ID: abc12345...
📊 Claims analysed: 1
──────────────────────────────────────────────

Claim 1:
📝 Drinking hot water with lemon cures diabetes
❌ Verdict: FALSE (72% confidence)
💡 [AI only] No scientific evidence supports lemon water curing diabetes.
🤖 Verified by: Groq (llama-3.3-70b-versatile)

──────────────────────────────────────────────
Claim 2:
📝 COVID-19 vaccine causes autism in children
❌ Verdict: FALSE (89% confidence)
💡 Extensive scientific research has found no link between any vaccine and autism.
📚 Source: WHO, CDC, Lancet Medical Journal
🤖 Verified by: Groq (llama-3.3-70b-versatile), FactCheck.org
🌐 FactCheck.org article: https://www.factcheck.org/2021/...

──────────────────────────────────────────────
Powered by FaktCheckr | Automated Fact-Checking
```

---

## 🧪 Running Tests

### Unit tests — no Docker, no API keys needed

```bash
# From project root
python test_units.py
# or with pytest
pip install pytest && pytest test_units.py -v
```

Runs 31 tests covering:
- HuggingFace NLI response parser (9 cases)
- FactCheck.org verdict inference (6 cases)
- AI+FactCheck combination logic (8 cases)
- Disabled-state safety (3 cases)
- Text utilities (3 cases)

### End-to-end tests (requires `docker-compose up --build`)

```bash
pip install httpx

# Run all 13 test cases
python test_e2e.py

# List all test cases with [DB]/[AI] tags
python test_e2e.py --list

# Run a single test by number
python test_e2e.py --test 6

# Show full JSON response for each test
python test_e2e.py --verbose

# Run with Telegram notifications
python test_e2e.py --notify

# Custom gateway URL
python test_e2e.py --url http://your-server:8000
```

### Individual service health

```bash
curl http://localhost:8000/health   # Gateway + all services (shows gemini/factcheck status)
curl http://localhost:8001/health   # Claim service
curl http://localhost:8002/health   # Retrieval service
curl http://localhost:8003/health   # Verification service (shows gemini_enabled, factcheck_enabled)
curl http://localhost:8004/health   # Notification service
```

### Metrics dashboard

```bash
curl http://localhost:8000/metrics | python -m json.tool
# Shows: retrieval_hits, ai_fallbacks, factcheck_hits per session
```

---

## 📁 Project Structure

```
faktcheckr/
├── docker-compose.yaml              # Run everything
├── test_e2e.py                      # E2E test suite (v2 – 13 cases)
├── test_units.py                    # Unit tests (31 cases, no Docker needed)
├── README.md
├── .gitignore
│
├── secrets/
│   ├── .env                         # 🔐 Your secrets (gitignored)
│   └── .env.example                 # Template (includes GROQ_API_KEY)
│
├── data/
│   └── sample_claims.json           # 15 pre-verified claims
│
├── config/
│   └── settings.py                  # Shared config loader
│
├── services/
│   ├── api_gateway/                 # :8000 – public entry point
│   │   ├── main.py
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   │
│   ├── claim_service/               # :8001 – extraction + normalization
│   │   ├── main.py
│   │   ├── extractor.py             # Rule-based claim extractor
│   │   ├── normalizer.py            # Text normalization pipeline
│   │   ├── cache.py                 # Redis/in-memory cache
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   │
│   ├── retrieval_service/           # :8002 – FAISS vector search
│   │   ├── main.py
│   │   ├── vector_store.py          # TF-IDF + FAISS index
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   │
│   ├── verification_service/        # :8003 – pipeline orchestrator
│   │   ├── main.py                  # ← v2: AI fallback logic + updated health
│   │   ├── scorer.py                # Confidence scoring (retrieval path)
│   │   ├── ai_verifier.py           # ← v4: Groq Llama 3.3 70B verifier
│   │   ├── factcheck_scraper.py     # ← NEW v2: FactCheck.org scraper
│   │   ├── requirements.txt         # ← v4: requests, bs4 (no google-genai, no huggingface_hub)
│   │   └── Dockerfile
│   │
│   ├── notification_service/        # :8004 – Telegram + Email
│   │   ├── main.py                  # ← v2: shows AI sources + FC links
│   │   ├── telegram_notifier.py
│   │   ├── email_notifier.py
│   │   ├── requirements.txt
│   │   └── Dockerfile
│   │
│   ├── knowledge_graph/             # ⚪ Tier 3 placeholder
│   │   └── graph.py
│   ├── bias_detection/              # ⚪ Tier 3 placeholder
│   │   └── detector.py
│   ├── multimodal/                  # ⚪ Tier 3 placeholder
│   │   └── verifier.py
│   └── whatsapp_integration/        # ⚪ Tier 3 placeholder
│       └── whatsapp.py
│
└── k8s/
    └── manifests.yaml               # ⚪ Kubernetes starter templates
```

---

## ⚪ Tier 3 Placeholders

These modules have clean interfaces and TODO comments but are **not yet implemented**. They exist as architectural placeholders:

| Module | Location | What it will do |
|--------|----------|-----------------|
| Knowledge Graph | `services/knowledge_graph/` | Neo4j entity-relationship verification |
| Bias Detection | `services/bias_detection/` | Political lean + source credibility scoring |
| Hallucination Detection | `services/bias_detection/` | LLM output grounding check |
| Multimodal | `services/multimodal/` | Image/video/audio verification |
| WhatsApp | `services/whatsapp_integration/` | WhatsApp Bot integration |
| Kubernetes | `k8s/` | Production cluster deployment |

---

## ⚠️ Known Limitations

### Current Events Claims
Claims about **recent or ongoing events** (e.g., "us iran war is over", "X won the election")
will return `UNVERIFIED`. This is expected and correct behaviour — not a bug.

**Why:** FactCheck.org works from a fixed knowledge snapshot, and Groq's knowledge
has a cutoff date. They cannot verify real-time news. Major professional fact-checkers (Snopes,
PolitiFact, FactCheck.org) also do not fact-check breaking news — they fact-check
specific viral claims after investigation.

**What to do for current events:**
- Add confirmed facts to `data/sample_claims.json` once verified
- Use a web-search-enabled model (e.g. Perplexity API) for live news — this is a
  planned future upgrade

### TF-IDF Retrieval Gaps
The FAISS retrieval uses TF-IDF which matches keywords, not meaning. "WWII" and
"world war two" are treated as completely different tokens. Claims not phrased
similarly to entries in `data/sample_claims.json` will miss retrieval and go to
the HuggingFace fallback. The planned fix is replacing TF-IDF with
`sentence-transformers/all-MiniLM-L6-v2`.

### HuggingFace Rate Limits
The free HuggingFace tier allows roughly **300–500 requests per hour** with no daily
hard cap. If the limit is hit, the system automatically waits (reads the `Retry-After`
header) and retries up to 3 times. If all retries fail, the claim returns `UNVERIFIED`
with a clear message. Normal usage will rarely hit this limit.

### FactCheck.org Scraping
FactCheck.org covers US-focused political and health misinformation. It may not have
articles for Indian-specific claims, non-English claims, or very recent events.
When it returns no results the HuggingFace verdict is used alone (at 0.85× confidence).

---

## 🔧 Troubleshooting

### Services not starting

```bash
# Check logs
docker-compose logs claim-service
docker-compose logs retrieval-service

# Rebuild from scratch
docker-compose down -v
docker-compose up --build
```

### Groq AI not triggering

1. Check key is set: `grep GROQ_API_KEY secrets/.env`
2. Verify it's not the placeholder value `REPLACE_WITH_YOUR_GROQ_API_KEY`
3. Test directly: `curl -X POST http://localhost:8003/health` — look for `"groq_enabled": true`
4. Check logs: `docker-compose logs verification-service | grep Groq`
5. Get a free key at: https://console.groq.com (no credit card, takes 2 minutes)

### Groq returning 429 (rate limited)

The system handles this automatically — reads `retry-after` header, waits, retries up to 3 times.
Groq free tier: 30 req/min and 14,400 req/day. If limit hit, wait 60 seconds.

### Groq returning 5xx errors

Groq's servers are generally highly available. If you get 5xx errors, check https://status.groq.com and retry in a few minutes.

### FactCheck.org scraping fails

FactCheck.org may block requests or change their HTML structure.
- Check: `docker-compose logs verification-service | grep FactCheck`
- The system degrades gracefully — HuggingFace NLI alone still provides a verdict
- FactCheck.org only adds value when it finds a matching article

### Retrieval returns no results

The FAISS/TF-IDF retrieval works best when your query text is similar to claims in `data/sample_claims.json`. Claims not in the database automatically trigger the AI fallback if `GROQ_API_KEY` is set.

### Telegram not sending

1. Check `ENABLE_TELEGRAM=true` in `secrets/.env`
2. Verify token: `curl https://api.telegram.org/bot<TOKEN>/getMe`
3. Check bot has permission to send to the chat
4. Send a test: `curl -X POST http://localhost:8004/test/telegram`

### Port already in use

```bash
# Change ports in docker-compose.yaml
# e.g. "8001:8001" → "9001:8001"
```

### Out of memory

The `faiss-cpu` package requires ~500MB RAM for the retrieval service. If constrained, it will fall back to pure-Python cosine similarity automatically.

---

## 📈 Upgrading the Knowledge Base

Add more claims to `data/sample_claims.json` following this schema:

```json
{
  "id": "claim_016",
  "claim": "Your claim text here",
  "normalized": "your claim text here",
  "label": "TRUE",
  "confidence": 0.95,
  "source": "Source name",
  "explanation": "Why this verdict is correct",
  "tags": ["topic", "category"]
}
```

Then restart the retrieval service:
```bash
docker-compose restart retrieval-service
```

---

## 🛠️ Tech Stack

| Component | Technology |
|-----------|-----------|
| API Framework | FastAPI + Uvicorn |
| Vector Search | FAISS (CPU) + TF-IDF |
| AI Fallback | Groq `llama-3.3-70b-versatile` — 14,400 req/day free tier |
| External Fact-Check | FactCheck.org scraping via `requests` + `BeautifulSoup4` |
| Caching | Redis (optional) / in-memory |
| Notifications | Telegram Bot API, SMTP |
| Containerization | Docker + Docker Compose |
| Language | Python 3.11 |

---

## 📜 License

MIT License – see LICENSE file.

---

*Built with ❤️ for combating misinformation in vernacular Indian languages.*
