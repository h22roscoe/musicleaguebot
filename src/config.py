from __future__ import annotations

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Settings:
    slack_bot_token: str
    slack_signing_secret: str
    slack_app_token: str | None
    database_url: str
    log_level: str
    giphy_api_key: str | None


def get_settings() -> Settings:
    load_dotenv()
    slack_bot_token = os.environ.get("SLACK_BOT_TOKEN", "").strip()
    slack_signing_secret = os.environ.get("SLACK_SIGNING_SECRET", "").strip()
    slack_app_token = os.environ.get("SLACK_APP_TOKEN", "").strip() or None
    database_url = os.environ.get("DATABASE_URL", "sqlite:///./music_league.db").strip()
    log_level = os.environ.get("LOG_LEVEL", "INFO").strip()
    giphy_api_key = os.environ.get("GIPHY_API_KEY", "").strip() or None

    if not slack_bot_token or not slack_signing_secret:
        raise RuntimeError(
            "Missing SLACK_BOT_TOKEN or SLACK_SIGNING_SECRET environment variables."
        )

    return Settings(
        slack_bot_token=slack_bot_token,
        slack_signing_secret=slack_signing_secret,
        slack_app_token=slack_app_token,
        database_url=database_url,
        log_level=log_level,
        giphy_api_key=giphy_api_key,
    )
