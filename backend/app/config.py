"""All settings. Each one comes from the environment."""

from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings

ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    database_url: str = "postgresql://agent:agent@localhost:5432/agent"

    agent_email: str
    agent_password: str
    customer_inbox: str

    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    mail_security: Literal["ssl", "none"] = "ssl"

    seconds_per_day: int = Field(60, gt=0)
    business_start: datetime | None = None
    wait_after_last_step_days: int = Field(3, ge=0)

    poll_seconds: int = Field(5, gt=0)
    max_emails_per_round: int = Field(10, gt=0)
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
        if value.count("@") != 1 or value.startswith("@") or value.endswith("@"):
            raise ValueError("must be an email address")
        return value

    @field_validator("agent_password")
    @classmethod
    def _password(cls, value):
        # Gmail shows app passwords in groups of four with spaces.
        value = value.replace(" ", "").strip()
        if not value:
            raise ValueError("must not be empty")
        return value


@lru_cache
def get_settings() -> Settings:
    return Settings()
