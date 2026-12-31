"""All settings. They come from .env, and the workspace can change most of them (see setup.py)."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    database_url: str = "postgresql://agent:agent@localhost:5432/agent"

    # Empty means "not set yet". The Set up page asks for it.
    agent_email: str = ""
    # One of these: a Gmail app password, or a Composio key.
    agent_password: str = ""
    composio_api_key: str = ""
    # Needed only if Composio has more than one Gmail account connected.
    composio_account_id: str = ""
    composio_user_id: str = ""
    # Plays all the customers.
    customer_inbox: str = ""

    # Any service that speaks the OpenAI format works, such as OpenRouter.
    llm_api_key: str = ""
    llm_base_url: str = ""
    llm_model: str = "openai/gpt-4.1-mini"

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    mail_security: Literal["ssl", "none"] = "ssl"

    # At one hour, all the first emails leave on the same business day, even one at a time.
    seconds_per_day: int = Field(3600, gt=0)
    # The sample replies use dates close to this one. Empty means now.
    business_start: datetime | None = datetime.fromisoformat("2026-12-21T09:00:00+05:30")
    wait_after_last_step_days: int = Field(3, ge=0)

    poll_seconds: int = Field(5, gt=0)
    # Composio counts every look at the inbox, so look less often there.
    composio_check_seconds: int = Field(60, ge=0)
    # Real seconds, give or take a quarter. Many emails at once look like spam to Gmail.
    # 0 is only for tests.
    seconds_between_emails: int = Field(60, ge=0)
    # The app sets this one. No email leaves before it.
    send_after: datetime | None = None
    max_reply_chars: int = Field(8000, gt=0)
    # Only email the test inbox. Turn off to email real customers.
    test_inbox_only: bool = True

    @field_validator("business_start", mode="before")
    @classmethod
    def _empty_means_now(cls, value):
        return value or None

    @field_validator("business_start")
    @classmethod
    def _needs_zone(cls, value):
        if value and value.tzinfo is None:
            raise ValueError("BUSINESS_START needs a time zone, such as +05:30")
        return value

    @field_validator("agent_email", "customer_inbox")
    @classmethod
    def _looks_like_email(cls, value):
        value = value.strip().lower()
        if value and (value.count("@") != 1 or value.startswith("@") or value.endswith("@")):
            raise ValueError("must be an email address")
        return value

    @field_validator("agent_password")
    @classmethod
    def _password(cls, value):
        # Gmail shows app passwords in groups of four with spaces.
        return value.replace(" ", "").strip()

    @property
    def ai_is_set(self) -> bool:
        return bool(self.llm_api_key)

    @property
    def mail_is_set(self) -> bool:
        return bool(self.agent_email and (self.agent_password or self.composio_api_key))


@lru_cache
def get_settings() -> Settings:
    return Settings()
