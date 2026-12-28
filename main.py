import hashlib
import os
import re
import sys
import time
from datetime import datetime, timedelta
from typing import List, Optional

import feedparser
import requests
from google import genai
from google.auth.transport.requests import Request
from google.genai import types
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from pydantic import BaseModel, Field
from supabase import Client, create_client

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

# Enforce UTF-8 console output on Windows
if sys.platform == "win32":
    sys.stdout.reconfigure(encoding="utf-8")

# ========================================================
# Configuration & Environment Variables
# ========================================================
SUPABASE_URL = os.environ.get("SUPABASE_URL", "").strip()
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "").strip()
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash").strip()

TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
MAIN_CHANNEL_ID = os.environ.get("MAIN_CHANNEL_ID", "").strip()
GTA_CHANNEL_ID = os.environ.get("GTA_CHANNEL_ID", "").strip()

TIMEZONE = os.environ.get("TIMEZONE", "Africa/Cairo").strip()
MAX_NEWS_PER_RUN = int(os.environ.get("MAX_NEWS_PER_RUN", "5"))

SCOPES = ["https://www.googleapis.com/auth/calendar.events"]

RSS_FEEDS = {
    # Gaming News Sources
    "IGN": "https://feeds.feedburner.com/ign/news",
    "GameSpot": "https://www.gamespot.com/feeds/news/",
    "Polygon": "https://www.polygon.com/rss/index.xml",
    "Eurogamer": "https://www.eurogamer.net/feed/news",
    "PC Gamer": "https://www.pcgamer.com/rss/",
    # Tech & Showcase Sources
    "The Verge": "https://www.theverge.com/rss/index.xml",
    "TechCrunch": "https://techcrunch.com/feed/",
    "Engadget": "https://www.engadget.com/rss.xml",
}


# ========================================================
# Structured Output Schemas (Pydantic)
# ========================================================
class AnalyzedNewsItem(BaseModel):
    title: str = Field(description="Exact title of the news item provided in the input.")
    reliability: str = Field(description="Reliability classification: 'high', 'medium', or 'rumor'.")
    is_gta_related: bool = Field(
        description="True if the news is about GTA 6, GTA Online, or Rockstar Games; otherwise False."
    )
    is_future_event: bool = Field(
        description="True if the news announces a future event, conference, showcase, or launch date; otherwise False."
    )
    event_type: Optional[str] = Field(
        default=None,
        description="If it is a future event, classify strictly as: 'Game Launch', 'Tech Event', 'Conference', 'Livestream', or 'Other'. Otherwise leave empty.",
    )
    start_time_str: Optional[str] = Field(
        default=None,
        description="Extracted start date/time mentioned in the news. If unspecified, write 'Not specified in source'.",
    )
    end_time_str: Optional[str] = Field(
        default=None,
        description="Extracted or estimated end date/time. If unspecified, write 'Not specified'.",
    )
    summary: str = Field(
        description="Concise, engaging English summary suitable for a Telegram notification."
    )


class NewsAnalysisResponse(BaseModel):
    analyzed_news: List[AnalyzedNewsItem]


# ========================================================
# Google Calendar API Integration
# ========================================================
def get_calendar_service():
    """Authenticate and return a Google Calendar v3 API service instance."""
    creds = None
    if os.path.exists("token.json"):
        creds = Credentials.from_authorized_user_file("token.json", SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists("credentials.json"):
                print("[Calendar] credentials.json not found; skipping calendar scheduling.")
                return None
            flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
            creds = flow.run_local_server(port=0)

        with open("token.json", "w", encoding="utf-8") as token:
            token.write(creds.to_json())

    return build("calendar", "v3", credentials=creds)


def add_event_to_google_calendar(title: str, description: str):
    """Schedule a detected future event on the primary Google Calendar."""
    try:
        service = get_calendar_service()
        if not service:
            return

        start_time = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%dT%H:%M:%S")
        end_time = (datetime.now() + timedelta(days=1, hours=2)).strftime("%Y-%m-%dT%H:%M:%S")

        event = {
            "summary": title,
            "description": description,
            "start": {"dateTime": start_time, "timeZone": TIMEZONE},
            "end": {"dateTime": end_time, "timeZone": TIMEZONE},
            "reminders": {
                "useDefault": False,
                "overrides": [{"method": "popup", "minutes": 30}],
            },
        }

        event_result = service.events().insert(calendarId="primary", body=event).execute()
        print(f"[Calendar] Event created: {event_result.get('htmlLink')}")
    except Exception as e:
        print(f"[Calendar] Failed to schedule event: {e}")


# ========================================================
# Core Automation Helpers (Telegram, Supabase, Gemini)
# ========================================================
def send_telegram_message(channel_id: str, text: str, max_retries: int = 3) -> bool:
    """Send a Markdown alert to a Telegram channel with HTTP 429 rate-limit handling."""
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {"chat_id": channel_id, "text": text, "parse_mode": "Markdown"}

    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(url, json=payload, timeout=15)
            if response.status_code == 200:
                print(f"[Telegram] Published alert to {channel_id}")
                return True
            if response.status_code == 429:
                retry_after = response.json().get("parameters", {}).get("retry_after", 5)
                print(
                    f"[Telegram] Rate limited (429). Retrying in {retry_after + 1}s "
                    f"(attempt {attempt}/{max_retries})..."
                )
                time.sleep(retry_after + 1)
            else:
                print(f"[Telegram] Failed ({response.status_code}): {response.text}")
                return False
        except requests.RequestException as e:
            print(f"[Telegram] Request error on attempt {attempt}: {e}")
            time.sleep(3)

    return False


def generate_hash(text: str) -> str:
    return hashlib.sha256(text.strip().lower().encode("utf-8")).hexdigest()


def is_news_processed(supabase: Client, title_hash: str) -> bool:
    try:
        response = (
            supabase.table("processed_news")
            .select("id")
            .eq("title_hash", title_hash)
            .execute()
        )
        return len(response.data) > 0
    except Exception as e:
        print(f"[Supabase] Deduplication check failed: {e}")
        return False


def save_news(supabase: Client, title: str, link: str, title_hash: str):
    try:
        supabase.table("processed_news").insert({
            "title_hash": title_hash,
            "title": title,
            "link": link,
        }).execute()
        print("[Supabase] Saved news hash.")
    except Exception as e:
        print(f"[Supabase] Failed to save record: {e}")


def fetch_latest_news(supabase: Client) -> list:
    print("[RSS] Fetching latest articles from configured feeds...")
    new_stories = []
    for source_name, url in RSS_FEEDS.items():
        try:
            feed = feedparser.parse(url)
            for entry in feed.entries:
                title = entry.title
                link = entry.link
                title_hash = generate_hash(title)

                if not is_news_processed(supabase, title_hash):
                    new_stories.append({
                        "title": title,
                        "link": link,
                        "hash": title_hash,
                        "source": source_name,
                    })
        except Exception as e:
            print(f"[RSS] Error reading {source_name}: {e}")
    return new_stories


def analyze_news_with_gemini(
    ai_client: genai.Client,
    news_list: list,
    retries: int = 3,
    default_delay: int = 10,
) -> List[AnalyzedNewsItem]:
    if not news_list:
        return []

    print(f"[Gemini] Analyzing batch of {len(news_list)} articles with {GEMINI_MODEL}...")
    formatted_input = "\n".join([f"- {item['title']}" for item in news_list])

    prompt = f"""
    You are an expert gaming and tech journalist automation agent.
    Analyze the following list of news titles. For each item, determine:
    1. Reliability: 'high', 'medium', or 'rumor'.
    2. is_gta_related: whether it mentions GTA, Rockstar, Grand Theft Auto, or Vice City.
    3. is_future_event: whether it announces a specific event time, showcase, game launch, or release date.

    CRITICAL EXTRACTION FOR EVENTS:
    If is_future_event is True, extract:
    - event_type: Classify strictly as 'Game Launch', 'Tech Event', 'Conference', 'Livestream', or 'Other'.
    - start_time_str: Specific start date/time mentioned in the news.
    - end_time_str: Specific end date/time if mentioned or implied.

    4. Provide a concise, professional summary suitable for a Telegram notification.

    News Titles List:
    {formatted_input}
    """

    for attempt in range(1, retries + 1):
        try:
            response = ai_client.models.generate_content(
                model=GEMINI_MODEL,
                contents=prompt,
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    response_schema=NewsAnalysisResponse,
                    temperature=0.2,
                ),
            )
            return NewsAnalysisResponse.model_validate_json(response.text).analyzed_news
        except Exception as e:
            error_msg = str(e)
            wait_seconds = default_delay
            match = re.search(r"retry in (\d+\.\d+|\d+)s", error_msg)
            if match:
                wait_seconds = int(float(match.group(1))) + 2

            print(f"[Gemini] Attempt {attempt}/{retries} failed ({e}). Retrying in {wait_seconds}s...")
            time.sleep(wait_seconds)
            default_delay *= 2

    return []


# ========================================================
# Main Agent Pipeline
# ========================================================
def main():
    required_vars = {
        "SUPABASE_URL": SUPABASE_URL,
        "SUPABASE_KEY": SUPABASE_KEY,
        "GEMINI_API_KEY": GEMINI_API_KEY,
        "TELEGRAM_BOT_TOKEN": TELEGRAM_BOT_TOKEN,
        "MAIN_CHANNEL_ID": MAIN_CHANNEL_ID,
    }
    missing = [k for k, v in required_vars.items() if not v]
    if missing:
        raise EnvironmentError(f"Missing required environment variables: {', '.join(missing)}")

    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    ai_client = genai.Client(api_key=GEMINI_API_KEY)

    incoming_news = fetch_latest_news(supabase)
    print(f"[Pipeline] Found {len(incoming_news)} unprocessed articles.")

    if not incoming_news:
        print("[Pipeline] All feeds are up to date.")
        return

    news_to_process = incoming_news[:MAX_NEWS_PER_RUN]
    print(f"[Pipeline] Processing batch of {len(news_to_process)} articles...")

    analyzed_results = analyze_news_with_gemini(ai_client, news_to_process)

    for idx, analyzed_item in enumerate(analyzed_results):
        if idx >= len(news_to_process):
            break

        original_news = news_to_process[idx]

        telegram_text = (
            f"*New News Alert*\n\n"
            f"*Summary:* {analyzed_item.summary}\n\n"
            f"*Reliability:* {analyzed_item.reliability.upper()}\n"
        )

        if analyzed_item.is_future_event:
            print(f"[Events] Future event detected [{analyzed_item.event_type}]. Scheduling...")
            telegram_text += (
                f"*Event Type:* {analyzed_item.event_type}\n"
                f"*Start Time:* {analyzed_item.start_time_str}\n"
                f"*End Time:* {analyzed_item.end_time_str}\n\n"
                f"*Scheduled automatically in Google Calendar.*"
            )
            add_event_to_google_calendar(original_news["title"], analyzed_item.summary)

        telegram_text += f"\n*Source:* {original_news['link']}"

        channel = GTA_CHANNEL_ID if (analyzed_item.is_gta_related and GTA_CHANNEL_ID) else MAIN_CHANNEL_ID
        send_telegram_message(channel, telegram_text)
        save_news(supabase, original_news["title"], original_news["link"], original_news["hash"])
        time.sleep(2)

    print(f"[Pipeline] Finished processing {len(news_to_process)} articles successfully.")


if __name__ == "__main__":
    main()