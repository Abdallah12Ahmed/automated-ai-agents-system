<div align="center">

# Automated AI Agents System

**Autonomous News Monitoring, Structured LLM Classification & Event-Scheduling Pipeline**

![Python](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)
![Gemini API](https://img.shields.io/badge/Gemini%20API-2.0%20Flash-4285F4?style=for-the-badge&logo=google&logoColor=white)
![Pydantic](https://img.shields.io/badge/Pydantic-Structured%20Outputs-E92063?style=for-the-badge&logo=pydantic&logoColor=white)
![Supabase](https://img.shields.io/badge/Supabase-PostgreSQL-3ECF8E?style=for-the-badge&logo=supabase&logoColor=white)
![GitHub Actions](https://img.shields.io/badge/GitHub%20Actions-Serverless%20Cron-2088FF?style=for-the-badge&logo=githubactions&logoColor=white)

*Serverless Python agent that aggregates multi-source RSS feeds, classifies and summarizes articles with Gemini structured outputs, routes alerts to Telegram, and schedules detected events in Google Calendar.*

</div>

---

## Architecture Pipeline

```mermaid
flowchart LR
    A["8 RSS Feeds<br/>IGN, GameSpot, Verge..."] --> B["SHA-256 Hash Check<br/>Supabase PostgreSQL"]
    B -->|Unprocessed Batch| C["Gemini 2.0 Flash<br/>Pydantic JSON Schema"]
    C --> D{"Future Event?"}
    D -->|Yes| E["Google Calendar API<br/>Auto-Schedule + Reminder"]
    D -->|No| F["Smart Channel Router"]
    E --> F
    F --> G["Telegram Bot API<br/>Rate-Limited Delivery"]
    G --> H["Persist Hash<br/>Supabase DB"]
```

---

## Key Engineering Features

* **Deduplication Layer (`Supabase PostgreSQL`):** Hashes every incoming headline with `SHA-256` and queries `processed_news` to prevent duplicate alerts across scheduled runs.
* **Strict Structured Outputs (`Google GenAI SDK` + `Pydantic`):** Enforces a typed JSON schema (`NewsAnalysisResponse`) for reliability scoring (`high` / `medium` / `rumor`), topic routing, event metadata extraction, and concise summaries.
* **Resilient Quota & Rate-Limit Handling:**
  * Parses Gemini API retry windows via regex with **exponential backoff**.
  * Caps processing to `MAX_NEWS_PER_RUN=5` items per execution to protect API quotas.
  * Handles Telegram `HTTP 429` responses dynamically using `retry_after`.
* **Automated Event Scheduling (`Google Calendar API`):** Detects upcoming launches, showcases, and conferences and creates calendar events with 30-minute popup reminders via OAuth2.
* **Zero-Server Deployment (`GitHub Actions`):** Runs automatically on a cron schedule (`*/10 * * * *`) with manual `workflow_dispatch` support and encrypted repository secrets.

---

## Repository Structure

```text
automated-ai-agents-system/
├── .github/
│   └── workflows/
│       └── run_agent.yml    # Scheduled & manual GitHub Actions workflow
├── main.py                  # Core agent pipeline (RSS, Gemini, Supabase, Calendar, Telegram)
├── requirements.txt         # Python dependencies
├── .env.example             # Environment variables template
├── .gitignore               # Ignored secrets, OAuth tokens, and build artifacts
└── README.md
```

---

## Quick Start

### 1. Create the Supabase Table
```sql
CREATE TABLE IF NOT EXISTS processed_news (
    id BIGSERIAL PRIMARY KEY,
    title_hash TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    link TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
```

### 2. Local Setup
```bash
git clone [https://github.com/Abdallah12Ahmed/automated-ai-agents-system.git](https://github.com/Abdallah12Ahmed/automated-ai-agents-system.git)
cd automated-ai-agents-system
pip install -r requirements.txt
cp .env.example .env
# Populate your environment variables in .env, then run:
python main.py
```

### 3. Serverless Deployment (GitHub Actions)
Add the following secrets under **Settings -> Secrets and variables -> Actions**:
* `GEMINI_API_KEY`, `SUPABASE_URL`, `SUPABASE_KEY`
* `TELEGRAM_BOT_TOKEN`, `MAIN_CHANNEL_ID`, `GTA_CHANNEL_ID` *(optional)*
* `GOOGLE_CREDENTIALS_JSON`, `GOOGLE_TOKEN_JSON` *(optional, for Google Calendar)*
